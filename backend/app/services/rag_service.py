"""Hybrid RAG Service for PCCC Legal Knowledge Base & Deterministic Rules Engine."""
import hashlib
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.appraisal_basis import (
    build_appraisal_basis,
    fmt_number,
    get_appraisal_threshold_summary,
    to_number,
)
from app.db_models import ChatSession, Document
from app.rules_engine import evaluate_appraisal
from app.utils_file import (
    _extract_rich_context,
    _extract_snippet,
    normalize_canonical_doc_code,
    strip_vietnamese_accents,
)

logger = logging.getLogger("pccc.service.rag")

_NO_HIGH_RACK_RE = re.compile(
    r"(?:khong|chua)\s+(?:co\s+|xep\s+|dung\s+|su\s+dung\s+|bo\s+tri\s+|lap\s+)?(?:gia\s+do|ke\s+cao|gia\s+ke|ke\s+hang\s+cao)",
    re.IGNORECASE,
)

_EXPLICIT_STD_RE = re.compile(
    r"(?i)\b(?:QCVN|TCVN)\s*[:\-_/.]?\s*0*[0-9]+(?:\s*[-]\s*0*[0-9]+)?(?:\s*[:\-_/.]\s*[0-9]{4})?"
    r"|\b(?:NĐ|ND)\s*0*[0-9]+\s*[/:\-_]\s*[0-9]{4}\b"
    r"|\b0*(?:105|347|147)\s*[/:\-_]\s*(?:2025|2026|2020)\b"
)

_QUERY_BUILDING_SCENARIO_RE = re.compile(
    r"(?:nha\s+kho|kho\s+chua|kho\s+hang|kho\s+lanh|\bkho\b|"
    r"nha\s+xuong|nha\s+may|xuong\s+san\s+xuat|xi\s+nghiep|"
    r"karaoke|vu\s+truong|quan\s+bar|"
    r"shophouse|nha\s+o\s+rieng\s+le|nha\s+o\s+ket\s+hop|ket\s+hop\s+kinh\s+doanh|nha\s+hon\s+hop|chung\s+cu|nha\s+tro|ky\s+tuc\s+xa|"
    r"khach\s+san|van\s+phong|nha\s+nghi|tru\s+so|cong\s+so|"
    r"trung\s+tam\s+thuong\s+mai|sieu\s+thi|cho\s+truyen\s+thong|cho\s+dau\s+moi|nha\s+hang|cua\s+hang|"
    r"gara|bai\s+do\s+xe|nha\s+de\s+xe|"
    r"truong\s+hoc|mam\s+non|nha\s+tre|benh\s+vien|phong\s+kham|"
    r"rap\s+hat|hoi\s+truong|rap\s+chieu\s+phim|xang\s+dau|khi\s+dot|\blpg\b|"
    r"\b\d+\s*(?:tang|m2|m3)\b)",
    re.IGNORECASE,
)


def _extract_explicit_standard_codes(text: str) -> List[str]:
    """Trích xuất danh sách mã hiệu chuẩn hóa của các QCVN/TCVN/NĐ/TT được nêu đích danh trong câu hỏi."""
    if not text:
        return []
    found: List[str] = []
    for m in _EXPLICIT_STD_RE.finditer(text):
        canon = normalize_canonical_doc_code(m.group(0))
        if canon and canon not in found:
            found.append(canon)
    return found


def _has_building_scenario_in_query(text: str) -> bool:
    """Kiểm tra câu hỏi có mô tả loại hình công trình hoặc quy mô dự án cụ thể hay không."""
    if not text:
        return False
    low = text.lower()
    if re.search(r"(?<![a-zà-ỹ])chợ(?![a-zà-ỹ])", low):
        return True
    stripped = strip_vietnamese_accents(low).replace("m²", "m2").replace("m³", "m3")
    return bool(_QUERY_BUILDING_SCENARIO_RE.search(stripped))


def _extract_inline_scenario(message_text: str) -> Optional[Dict[str, Any]]:
    """Trích xuất thông số kịch bản công trình được mô tả trực tiếp trong tin nhắn chat (Bug 1)."""
    if not message_text:
        return None
    low = message_text.lower()
    stripped = strip_vietnamese_accents(low).replace("m²", "m2").replace("m³", "m3")

    has_no_high_rack = bool(_NO_HIGH_RACK_RE.search(stripped))

    # 1. Xác định loại công trình từ nội dung câu hỏi
    ptype = ""
    if any(k in stripped for k in ("karaoke", "vu truong")):
        ptype = "Cơ sở kinh doanh Karaoke, Vũ trường"
    elif any(k in stripped for k in ("nha kho", "kho chua", "kho hang", "kho lanh")) or re.search(r"\bkho\b", stripped):
        has_high_rack_affirm = (
            not has_no_high_rack
            and bool(re.search(r"(?:gia\s+do|ke\s+cao|tren\s+5[.,]5\s*m|>\s*5[.,]5\s*m)", stripped))
        )
        ptype = "Nhà kho xếp giá đỡ kệ cao" if has_high_rack_affirm else "Nhà kho"
    elif any(k in stripped for k in ("nha xuong", "nha may", "xuong san xuat", "xi nghiep")):
        ptype = "Nhà máy, nhà xưởng sản xuất"
    elif any(k in stripped for k in ("ket hop kinh doanh", "shophouse", "nha o ket hop")):
        ptype = "Nhà ở riêng lẻ kết hợp kinh doanh"
    elif any(k in stripped for k in ("nha hon hop", "cong trinh hon hop")):
        ptype = "Nhà hỗn hợp"
    elif any(k in stripped for k in ("chung cu", "nha tap the")):
        ptype = "Nhà chung cư"
    elif any(k in stripped for k in ("khach san", "van phong", "tru so", "cong so")):
        ptype = "Văn phòng, khách sạn công cộng"
    elif (
        any(k in stripped for k in ("trung tam thuong mai", "sieu thi", "cho truyen thong", "cho dau moi"))
        or bool(re.search(r"(?<![a-zà-ỹ])chợ(?![a-zà-ỹ])", low))
    ):
        ptype = "Chợ, Trung tâm thương mại"
    elif any(k in stripped for k in ("gara", "nha de xe", "bai do xe")):
        ptype = "Nhà để xe ô tô dạng kín" if "kin" in stripped else "Gara ô tô"
    elif any(k in stripped for k in ("nha o rieng le", "nha dan", "biet thu")):
        ptype = "Nhà ở riêng lẻ"

    if not ptype:
        return None

    scenario: Dict[str, Any] = {"type": ptype}

    # 2. Trích xuất các đại lượng hình học & quy mô
    m_floors = re.search(r"\b0*(\d{1,3})\s*tang(?:\s+noi)?\b(?!\s*ham)", stripped)
    if m_floors:
        scenario["floors"] = int(m_floors.group(1))

    m_base = re.search(r"\b0*(\d{1,2})\s*tang\s*ham\b", stripped)
    if m_base:
        scenario["basements"] = int(m_base.group(1))
    elif re.search(r"khong\s+(?:co\s+)?(?:tang\s+)?ham", stripped):
        scenario["basements"] = 0

    m_area = re.search(
        r"(?:tong\s+)?dien\s+tich(?:\s+(?:san|xay\s+dung)){0,2}\s*(?:khoang|la|:)?\s*(\d[\d.,]*)\s*m2\b",
        stripped,
    )
    if m_area:
        area_val = to_number(m_area.group(1))
        if area_val > 0:
            scenario["totalFloorArea"] = area_val
            fl = int(scenario.get("floors") or 1)
            scenario["floorArea"] = round(area_val / fl, 2) if fl > 0 else area_val

    m_vol = re.search(r"khoi\s+tich\s*(?:khoang|la|:)?\s*(\d[\d.,]*)\s*m3\b", stripped)
    if m_vol:
        vol_val = to_number(m_vol.group(1))
        if vol_val > 0:
            scenario["volume"] = vol_val

    m_pccc_h = re.search(r"chieu\s+cao\s+pccc\s*(?:khoang|la|:)?\s*(\d[\d.,]*)\s*m\b", stripped)
    if m_pccc_h:
        scenario["pcccHeight"] = to_number(m_pccc_h.group(1))

    m_roof_h = re.search(
        r"(?:cao\s+den\s+dinh\s+mai|chieu\s+cao\s+(?:cong\s+trinh|dinh\s+mai|mai)|cao)\s*(?:khoang|la|:)?\s*(\d[\d.,]*)\s*m\b",
        stripped,
    )
    if m_roof_h:
        h_val = to_number(m_roof_h.group(1))
        if h_val > 0:
            scenario["height"] = h_val
            if "pcccHeight" not in scenario:
                if int(scenario.get("floors") or 0) == 1 and int(scenario.get("basements") or 0) == 0:
                    scenario["pcccHeight"] = 0.0
                else:
                    scenario["pcccHeight"] = h_val

    # 3. Hạng nguy hiểm cháy nổ (A, B, C, D, E)
    m_hazard = re.search(
        r"hang\s*(?:nguy\s*hiem\s*chay(?:\s*(?:va\s*)?no)?)?\s*[:\-]?\s*([abcde])\b",
        stripped,
    )
    if m_hazard:
        scenario["hazardClass"] = m_hazard.group(1).upper()

    # 4. Đặc thù nhà kho: loại hàng hóa & chiều cao xếp kệ
    if ptype in ("Nhà kho", "Nhà kho xếp giá đỡ kệ cao"):
        if any(k in stripped for k in ("lua gao", "nong san", "thoc", "gao", "ngo", "hat", "dau tuong", "ca phe", "tieu")):
            scenario["warehouseGoodsType"] = "grain_agri"
        elif any(k in stripped for k in ("khong chay", "sat thep", "xi mang", "gach", "da")):
            scenario["warehouseGoodsType"] = "non_combustible"
        else:
            scenario["warehouseGoodsType"] = "combustible"

        if has_no_high_rack:
            scenario["storageRackHeight"] = 0.0
        else:
            m_rack = re.search(r"(?:chieu\s+cao\s+(?:xep\s+hang|ke|gia\s+do)|ke\s+cao)\s*(?:den|toi|la|:)?\s*(\d[\d.,]*)\s*m\b", stripped)
            if m_rack:
                scenario["storageRackHeight"] = to_number(m_rack.group(1))
            elif ptype == "Nhà kho xếp giá đỡ kệ cao":
                scenario["storageRackHeight"] = 6.0

    # 5. Đặc thù nhà xưởng / nhà ở kết hợp kinh doanh
    if ptype == "Nhà máy, nhà xưởng sản xuất":
        scenario["industrialSubtype"] = "other"

    m_ratio = re.search(r"(\d[\d.,]*)\s*%\s*(?:dien\s+tich\s*)?(?:kinh\s+doanh|thuong\s+mai)", stripped)
    if m_ratio:
        ratio_val = to_number(m_ratio.group(1))
        if 0 <= ratio_val <= 100:
            scenario["commercialAreaRatio"] = ratio_val

    # Yêu cầu có ít nhất 1 thông số quy mô mới coi là kịch bản thẩm định nội tuyến
    has_scale = any(
        to_number(scenario.get(k)) > 0
        for k in ("floors", "totalFloorArea", "volume", "height", "pcccHeight")
    )
    if not has_scale:
        return None
    return scenario


def _format_inline_scenario_assessment(scenario: Dict[str, Any]) -> List[str]:
    """Chạy Rules Engine tất định cho kịch bản mô tả trực tiếp trong chat và định dạng kết luận đầy đủ."""
    eval_res = evaluate_appraisal(scenario)
    basis: Dict[str, Any] = eval_res.get("appraisalBasis") or build_appraisal_basis(scenario)
    checklist: List[Dict[str, Any]] = eval_res.get("checklist") or []
    by_stt: Dict[int, Dict[str, Any]] = {int(item["stt"]): item for item in checklist if "stt" in item}
    obligations: Dict[str, Dict[str, Any]] = basis.get("statutoryObligations") or {}

    category = str(basis.get("category") or "")
    label = str(basis.get("categoryLabel") or scenario.get("type") or "Công trình")
    rack_h = to_number(scenario.get("storageRackHeight"))
    is_non_high_rack_warehouse = category == "warehouse" and rack_h <= 5.5

    scale_bits: List[str] = []
    if to_number(scenario.get("floors")) > 0:
        scale_bits.append(f"{int(to_number(scenario.get('floors')))} tầng nổi")
    if to_number(scenario.get("totalFloorArea")) > 0:
        scale_bits.append(f"diện tích sàn {fmt_number(to_number(scenario.get('totalFloorArea')))} m²")
    if to_number(scenario.get("height")) > 0:
        scale_bits.append(f"chiều cao đến đỉnh mái {fmt_number(to_number(scenario.get('height')))} m")
    if to_number(scenario.get("volume")) > 0:
        scale_bits.append(f"khối tích {fmt_number(to_number(scenario.get('volume')))} m³")
    if scenario.get("hazardClass"):
        scale_bits.append(f"hạng nguy hiểm cháy {scenario['hazardClass']}")
    if is_non_high_rack_warehouse:
        scale_bits.append("không xếp giá đỡ kệ cao (≤ 5,5 m)")

    lines: List[str] = [
        f"📋 **Phân tích trực tiếp thông số công trình ({label}):**",
        f"- **Quy mô đối chiếu:** {', '.join(scale_bits)}.",
    ]

    # 1. Thẩm định thiết kế PCCC — Phụ lục III NĐ 347/2026/NĐ-CP
    status = str(basis.get("status") or "")
    if status == "not_required":
        verdict_head = "KHÔNG thuộc diện thẩm định thiết kế về PCCC (chưa đạt ngưỡng danh mục)"
    elif status == "required":
        verdict_head = "THUỘC DIỆN thẩm định thiết kế về PCCC"
    else:
        verdict_head = "Chưa đủ thông số để kết luận thẩm định thiết kế PCCC"

    summary_text = str(basis.get("summary") or "")
    if "không tìm thấy quy định phù hợp" in summary_text.lower():
        summary_text = (
            f"Cần bổ sung đầy đủ thông số đặc thù của nhóm {label} (diện tích sàn, khối tích, "
            "hạng nguy hiểm cháy hoặc tỷ lệ diện tích kinh doanh) để đối chiếu chính xác ngưỡng Phụ lục III."
        )

    lines.append(
        f"- **1. Thẩm định thiết kế PCCC ([347/2026/NĐ-CP], Phụ lục III):** **{verdict_head}.** "
        f"{summary_text} {basis.get('legalText', '')}"
    )

    # 2. Nghĩa vụ pháp lý theo NĐ 105/2025/NĐ-CP (Phụ lục I, II, VII)
    if obligations:
        lines.append("- **2. Nghĩa vụ pháp lý theo [NĐ105/2025/NĐ-CP] (Phụ lục I, Phụ lục II, Phụ lục VII):**")
        for key in ("fireManagement", "fireHazardFacility", "compulsoryInsurance"):
            entry = obligations.get(key)
            if isinstance(entry, dict):
                st = entry.get("status")
                st_vn = "Thuộc diện bắt buộc" if st == "required" else ("Không thuộc diện" if st == "not_required" else "Cần xác minh")
                ent_summary = str(entry.get("summary") or "")
                if "không tìm thấy quy định phù hợp" in ent_summary.lower():
                    ent_summary = "Cần bổ sung thêm thông số quy mô để đối chiếu phụ lục tương ứng."
                lines.append(f"  + **{entry.get('label', key)} ({entry.get('appendix', '')}):** {st_vn} — {ent_summary}")
    else:
        lines.append(
            "- **2. Nghĩa vụ pháp lý theo [NĐ105/2025/NĐ-CP]:** Cần đối chiếu Phụ lục I (diện quản lý PCCC), "
            "Phụ lục II (cơ sở có nguy hiểm về cháy, nổ) và Phụ lục VII (bảo hiểm cháy, nổ bắt buộc)."
        )

    # 3. Hệ thống PCCC cần bố trí theo QCVN 10:2025/BCA & QCVN 06:2022/BXD (chỉ in các mục đã đủ thông số để đối chiếu)
    system_lines: List[str] = []
    for stt in (9, 11, 12, 13, 10, 8, 14, 15, 16):
        item = by_stt.get(stt)
        if item and "không tìm thấy quy định phù hợp" not in str(item.get("note") or "").lower():
            system_lines.append(f"  + **{item['criteria']}** [{item['result']}]: {item['note']}")

    if system_lines:
        lines.append("- **3. Yêu cầu bố trí hệ thống PCCC ([QCVN 10:2025/BCA], [QCVN 06:2022/BXD (Sửa đổi 01-2023)]):**")
        lines.extend(system_lines)

    if is_non_high_rack_warehouse:
        lines.append(
            "  + **Lưu ý phạm vi tiêu chuẩn kho:** Công trình không xếp giá đỡ kệ cao (> 5,5 m) nên "
            "**không áp dụng** TCVN 14496:2025 (chỉ áp dụng cho nhà kho xếp hàng trên giá đỡ cao từ trên 5,5 m đến 25 m)."
        )

    return lines


class SimpleTTLCache:
    """Bộ nhớ đệm TTL trong bộ nhớ với mã hóa SHA-256 và cơ chế tự động dọn rác (BM-01)."""

    def __init__(self, maxsize: int = 1000, ttl_seconds: int = 86400):
        self.maxsize = maxsize
        self.ttl_seconds = ttl_seconds
        self._cache: Dict[str, Tuple[Any, float]] = {}

    def _normalize_key(self, query: str) -> str:
        clean = re.sub(r"\s+", " ", (query or "").strip().lower())
        return hashlib.sha256(clean.encode("utf-8")).hexdigest()

    def get(self, query: str) -> Optional[Any]:
        key = self._normalize_key(query)
        entry = self._cache.get(key)
        if entry is None:
            return None
        data, ts = entry
        if time.time() - ts > self.ttl_seconds:
            self._cache.pop(key, None)
            return None
        if isinstance(data, dict):
            return {
                "reply": data.get("reply", ""),
                "citations": list(data.get("citations") or []),
            }
        return data

    def set(self, query: str, data: Any) -> None:
        key = self._normalize_key(query)
        if len(self._cache) >= self.maxsize and key not in self._cache:
            oldest_keys = sorted(self._cache.keys(), key=lambda k: self._cache[k][1])[:200]
            for old_k in oldest_keys:
                self._cache.pop(old_k, None)
        self._cache[key] = (data, time.time())

    def clear(self) -> None:
        self._cache.clear()

    def __len__(self) -> int:
        return len(self._cache)


rag_query_cache = SimpleTTLCache(maxsize=1000, ttl_seconds=86400)


async def search_citations_for_project_and_query(
    db: AsyncSession,
    message_text: str,
    project_info: Dict[str, Any],
    basis: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Tra cứu các văn bản luật liên quan trực tiếp đến câu hỏi và hồ sơ công trình (Hybrid RAG)."""
    q_lower = message_text.lower()
    norm_q = re.sub(r"[\s_\-:/]+", " ", q_lower).strip()
    stripped_q = strip_vietnamese_accents(q_lower)
    stripped_norm_q = re.sub(r"[\s_\-:/]+", " ", stripped_q).strip()

    explicit_std_canons = _extract_explicit_standard_codes(message_text)
    query_has_building = _has_building_scenario_in_query(message_text)
    inline_scenario_probe = _extract_inline_scenario(message_text)
    is_standalone_std = bool(explicit_std_canons) and (
        not query_has_building
        or (len(explicit_std_canons) >= 2 and inline_scenario_probe is None)
    )
    has_no_high_rack = bool(_NO_HIGH_RACK_RE.search(stripped_q))

    # Nếu câu hỏi tự nêu loại công trình hoặc là câu hỏi quy chuẩn đích danh -> KHÔNG trộn p_type của hồ sơ đang mở
    p_type = "" if (is_standalone_std or query_has_building) else str(project_info.get("type") or "").lower()

    # Xác định các mã văn bản ưu tiên theo ngữ cảnh
    target_codes: List[str] = []

    if not is_standalone_std:
        # 1. Văn bản thẩm duyệt & an toàn cháy chung (chỉ nạp cho câu hỏi tư vấn công trình / tổng hợp)
        target_codes.append("NĐ105/2025/NĐ-CP")
        target_codes.append("QCVN 06:2022/BXD (Sửa đổi 01-2023)")

        # 2. Đặc thù công năng (bao phủ toàn bộ 14 nhóm loại hình công trình theo NĐ 105/2025 & QCVN 06:2022)
        combined_ctx = f"{p_type} {q_lower}".strip()
        combined_stripped = f"{strip_vietnamese_accents(p_type)} {stripped_q}".strip()

        if any(k in combined_ctx or k in combined_stripped for k in ["karaoke", "vu truong", "vũ trường", "bar", "club"]):
            target_codes.append("147/2020/TT-BCA")
            target_codes.append("QCVN 10:2025/BCA")
        if any(k in combined_ctx or k in combined_stripped for k in ["xang dau", "xăng dầu", "khi dot", "khí đốt", "lpg", "tram bien ap", "trạm biến áp"]):
            target_codes.append("QCVN 01:2020/BCT")
            target_codes.append("TCVN 9385:2012")
        if any(k in combined_ctx or k in combined_stripped for k in ["gara", "xe o to", "bai do xe", "nha de xe", "xe ô tô", "bãi đỗ xe", "nhà để xe"]):
            target_codes.append("QCVN 13:2018/BXD")
            target_codes.append("TCVN 5687:2024")
            target_codes.append("TCVN 7336:2021")
        if any(k in combined_ctx or k in combined_stripped for k in ["cho", "trung tam thuong mai", "sieu thi", "cua hang", "nha hang", "chợ", "trung tâm thương mại", "siêu thị", "cửa hàng", "nhà hàng"]):
            target_codes.append("TCVN 6161:1996")
            target_codes.append("QCVN 10:2025/BCA")
            target_codes.append("TCVN 7336:2021")
        if any(k in combined_ctx or k in combined_stripped for k in ["kho", "gia do", "ke cao", "giá đỡ", "kệ cao"]):
            # Chỉ nạp TCVN 14496:2025 khi thực sự có kệ cao > 5,5 m và KHÔNG có phủ định 'không xếp kệ cao'
            if not has_no_high_rack and any(k in combined_stripped for k in ["gia do", "ke cao", "5,5m", "5.5m"]):
                target_codes.append("TCVN 14496:2025")
            target_codes.append("QCVN 10:2025/BCA")
            target_codes.append("TCVN 7568-14:2025")
            target_codes.append("TCVN 7336:2021")
        if any(k in combined_ctx or k in combined_stripped for k in ["nha may", "nha xuong", "san xuat", "xi nghiep", "khu cong nghiep", "nhà máy", "nhà xưởng", "sản xuất"]):
            target_codes.append("QCVN 10:2025/BCA")
            target_codes.append("TCVN 2622:1995")
            target_codes.append("TCVN 7336:2021")
            target_codes.append("TCVN 9385:2012")
        if any(k in combined_ctx or k in combined_stripped for k in ["truong hoc", "giao duc", "mam non", "nha tre", "tieu hoc", "trung hoc", "dai hoc", "cao dang", "trường học", "giáo dục", "mầm non"]):
            target_codes.append("QCVN 10:2025/BCA")
            target_codes.append("TCVN 2622:1995")
            target_codes.append("TCVN 13456:2022")
        if any(k in combined_ctx or k in combined_stripped for k in ["benh vien", "y te", "phong kham", "dieu duong", "bệnh viện", "y tế", "phòng khám"]):
            target_codes.append("QCVN 10:2025/BCA")
            target_codes.append("TCVN 7336:2021")
            target_codes.append("TCVN 5687:2024")
        if any(k in combined_ctx or k in combined_stripped for k in ["rap hat", "hoi truong", "su kien", "rap chieu phim", "nha van hoa", "san van dong", "nha thi dau", "rạp hát", "hội trường", "sự kiện"]):
            target_codes.append("QCVN 10:2025/BCA")
            target_codes.append("TCVN 2622:1995")
            target_codes.append("TCVN 5687:2024")
            target_codes.append("TCVN 7336:2021")
        if any(k in combined_ctx or k in combined_stripped for k in ["nha hon hop", "hon hop", "chung cu", "khach san", "van phong", "nha nghi", "nha tro", "ky tuc xa", "tru so", "cong so", "nhà hỗn hợp", "chung cư", "khách sạn", "văn phòng"]):
            target_codes.append("QCVN 10:2025/BCA")
            target_codes.append("TCVN 7336:2021")
            target_codes.append("TCVN 7568-14:2025")
            target_codes.append("TCVN 5687:2024")
        if any(k in combined_ctx or k in combined_stripped for k in ["nha o rieng le", "ket hop kinh doanh", "shophouse", "nha pho", "biet thu", "nha dan", "nhà ở riêng lẻ", "kết hợp kinh doanh"]):
            target_codes.append("QCVN 10:2025/BCA")
            target_codes.append("TCVN 2622:1995")
            target_codes.append("TCVN 13456:2022")

    # 3. Đặc thù thiết bị & hệ thống kỹ thuật (chỉ kích hoạt nếu không phải câu hỏi quy chuẩn đích danh hoặc khớp thiết bị)
    if any(k in stripped_q for k in ["bom", "tram bom", "may bom"]):
        target_codes.append("QCVN 02:2020/BCA")
    if not is_standalone_std:
        if any(k in stripped_q for k in ["chua chay", "sprinkler", "nuoc", "bot"]):
            target_codes.append("TCVN 7336:2021")
        if any(k in stripped_q for k in ["bao chay", "dau bao", "trung tam bao"]):
            target_codes.append("TCVN 7568-14:2025")
        if any(k in stripped_q for k in ["binh chua chay", "binh bot", "binh co2"]):
            target_codes.append("TCVN 7435-1:2004 / TCVN 7435-2:2004")
        if any(k in stripped_q for k in ["khi", "hfc", "fm200", "aerosol"]):
            target_codes.append("TCVN 7161-9:2009")
        if any(k in stripped_q for k in ["hut khoi", "thong gio", "ap suat", "tang ap"]):
            target_codes.append("TCVN 5687:2024")
        if any(k in stripped_q for k in ["thoat nan", "chieu sang su co", "chi dan", "den", "exit"]):
            target_codes.append("TCVN 13456:2022")
        if any(k in stripped_q for k in ["set", "chong set"]):
            target_codes.append("TCVN 9385:2012")

        if any(k in stripped_q for k in ["thang", "buong thang", "cau thang", "loai thang"]):
            target_codes.append("QCVN 06:2022/BXD (Sửa đổi 01-2023)")
            target_codes.append("TCVN 2622:1995")
        if any(k in stripped_q for k in ["trang bi", "phuong tien", "bo tri", "qcvn 10", "tcvn 3890", "thiet bi"]):
            target_codes.append("QCVN 10:2025/BCA")
        if any(k in stripped_q for k in ["khoang cach", "khoang lui", "bac chiu lua", "tuong ngan"]):
            target_codes.append("TCVN 2622:1995")

    # Tải toàn bộ tài liệu từ cơ sở dữ liệu để tìm kiếm kết hợp Hybrid RAG
    stmt = select(Document)
    result = await db.execute(stmt)
    all_db_docs = result.scalars().all()

    query_numbers = re.findall(r"\b[0-9]{1,5}\b", q_lower)
    words = [w for w in re.split(r"[\s_\-:/.,?!()]+", q_lower) if w]
    stripped_words = [strip_vietnamese_accents(w) for w in words if len(w) >= 2]

    is_asking_about_uploads = any(
        k in stripped_q for k in [
            "tai lieu", "file", "vua tai", "vua up", "vua nap", "tui up",
            "da up", "tui da up", "da tai", "tui tai", "trich luc", "thu vien", "tai len"
        ]
    )

    explicit_std_set = set(explicit_std_canons)
    doc_scores: List[Tuple[int, bool, Document]] = []
    for doc in all_db_docs:
        d_code = (doc.code or "").lower()
        d_canon = normalize_canonical_doc_code(doc.code or "")

        # Loại bỏ TCVN 14496:2025 khi câu hỏi khẳng định rõ "không xếp kệ cao" và không hỏi trực tiếp 14496
        if has_no_high_rack and d_canon == "TCVN144962025" and "14496" not in q_lower:
            continue

        score = 0
        d_title = (doc.title or "").lower()
        d_content = (doc.content or "").lower()

        d_code_stripped = strip_vietnamese_accents(d_code)
        d_title_stripped = strip_vietnamese_accents(d_title)
        d_content_stripped = strip_vietnamese_accents(d_content)
        norm_code = re.sub(r"[\s_\-:/]+", " ", d_code).strip()
        norm_code_stripped = strip_vietnamese_accents(norm_code)

        # 1. Khớp mã văn bản trong câu hỏi (ưu tiên cao nhất khi khớp mã hiệu chuẩn hóa đích danh)
        code_matched = False
        explicit_hit = bool(d_canon and d_canon in explicit_std_set)
        if explicit_hit:
            score += 260
            code_matched = True
        elif d_code in q_lower or d_code_stripped in stripped_q:
            score += 160
            code_matched = True
        elif bool(norm_code_stripped) and (norm_code_stripped in stripped_norm_q or stripped_norm_q in norm_code_stripped):
            score += 150
            code_matched = True
        elif len(query_numbers) >= 1 and not is_standalone_std:
            matched_nums = sum(1 for num in query_numbers if len(num) >= 2 and re.search(r"(?<!\d)" + num + r"(?!\d)", d_code))
            if matched_nums > 0:
                score += matched_nums * 60
                code_matched = True

        # 2. Khớp cụm từ tiêu đề
        if stripped_q in d_title_stripped or (bool(stripped_norm_q) and stripped_norm_q in d_title_stripped):
            score += 90
        else:
            title_word_matches = sum(1 for w in stripped_words if w in d_title_stripped)
            score += title_word_matches * 15

        # 3. Khớp trong danh sách target_codes theo ngữ cảnh dự án
        if not code_matched and not is_asking_about_uploads:
            for tc in target_codes:
                tc_norm = re.sub(r"[\s_\-:/]+", " ", tc.lower()).strip()
                if tc.lower() in d_code or (bool(tc_norm) and tc_norm in norm_code):
                    score += 85
                    break

        # 4. Khớp nội dung văn bản
        content_word_matches = sum(1 for w in stripped_words if len(w) >= 3 and w in d_content_stripped)
        score += min(content_word_matches * 5, 40)

        # 5. Ưu tiên tuyệt đối tài liệu do người dùng tải lên (is_custom=True)
        if doc.is_custom:
            if is_asking_about_uploads:
                score += 250
            elif explicit_hit or code_matched or (not is_standalone_std and (content_word_matches > 0 or any(w in d_title_stripped for w in stripped_words))):
                score += 130

        # 6. Ưu tiên tài liệu có toàn văn thực thụ
        if len(doc.content or "") > 500 and "chưa có toàn văn" not in (doc.content or ""):
            score += 25

        if score > 0:
            doc_scores.append((score, explicit_hit, doc))

    doc_scores.sort(key=lambda x: (x[1], x[0]), reverse=True)

    # Nếu câu hỏi đích danh 1 quy chuẩn (vd: QCVN 02-2020) và đã tìm thấy đúng văn bản đó -> chỉ trả các văn bản đích danh (không pha tạp NĐ 105 / QCVN 06)
    if is_standalone_std and any(hit for _, hit, _ in doc_scores):
        doc_scores = [row for row in doc_scores if row[1]]

    citations: List[Dict[str, Any]] = []
    seen_ids = set()
    seen_core_codes = set()

    for _, _, doc in doc_scores:
        if doc.id in seen_ids:
            continue
        core_code = normalize_canonical_doc_code(doc.code or "")

        if core_code and core_code in seen_core_codes:
            continue

        seen_ids.add(doc.id)
        if core_code:
            seen_core_codes.add(core_code)

        snippet = _extract_snippet(doc.content or "", q_lower if len(q_lower) > 2 else "thẩm duyệt", max_chars=350)
        rich_context = _extract_rich_context(doc.content or "", q_lower if len(q_lower) > 2 else "thẩm duyệt", max_chars=2500, doc_code=doc.code or "")
        citations.append({
            "id": doc.id,
            "code": doc.code,
            "title": doc.title,
            "type": doc.type,
            "snippet": snippet,
            "full_context": rich_context,
        })
        if len(citations) >= 6:
            break

    # Dự phòng nếu chưa có đủ tài liệu (chỉ áp dụng khi KHÔNG phải câu hỏi quy chuẩn đích danh)
    if len(citations) < 2 and not is_standalone_std:
        for doc in all_db_docs:
            core_code = normalize_canonical_doc_code(doc.code or "")

            if doc.id not in seen_ids and (not core_code or core_code not in seen_core_codes) and any(tc[:8].lower() in (doc.code or "").lower() for tc in target_codes[:2]):
                seen_ids.add(doc.id)
                if core_code:
                    seen_core_codes.add(core_code)
                snippet = _extract_snippet(doc.content or "", "thẩm duyệt", max_chars=350)
                rich_context = _extract_rich_context(doc.content or "", "thẩm duyệt", max_chars=2500, doc_code=doc.code or "")
                citations.append({
                    "id": doc.id,
                    "code": doc.code,
                    "title": doc.title,
                    "type": doc.type,
                    "snippet": snippet,
                    "full_context": rich_context,
                })
                if len(citations) >= 6:
                    break

    return citations[:6]


def is_project_verdict_query(text: str) -> bool:
    """Phân loại ý định: Người dùng đang hỏi về kết luận thẩm duyệt/cấp phép của CHÍNH DỰ ÁN NÀY (DEF-01).

    Chỉ khi hỏi về 'kết luận cấp phép/thẩm duyệt của dự án/công trình này' thì mới yêu cầu
    hồ sơ phải được kiểm duyệt trước. Nếu câu hỏi tự nêu kịch bản thông số độc lập (ví dụ Quick Prompt)
    mà không trỏ vào 'dự án này / hồ sơ này', sẽ coi là câu hỏi tư vấn tình huống.
    """
    if not text:
        return False
    t = text.lower().strip()
    stripped_t = strip_vietnamese_accents(t)

    for candidate in (t, stripped_t):
        # Đích danh hồ sơ/dự án/công trình này
        has_project_ref = bool(re.search(
            r"(?:du an|dự án|cong trinh|công trình|ho so|hồ sơ|ban ve|bản vẽ|toa nha|toà nhà|tòa nhà|ngoi nha|ngôi nhà|nha|nhà)\s+(?:nay|này|hien tai|hiện tại|dang nhap|đang nhập|dang xet|đang xét|cua toi|của tôi|cua em|của em|cua minh|của mình)",
            candidate,
        ))

        # Nếu câu hỏi mô tả một kịch bản có sẵn số tầng / diện tích / chiều cao độc lập mà không trỏ vào "dự án này"
        has_inline_scenario_scale = bool(re.search(
            r"\b\d+\s*(?:tang|tầng|m2|m²|m3|m³|met|mét)\b",
            candidate,
        ))
        if has_inline_scenario_scale and not has_project_ref:
            return False

        # 1. Các lệnh trực tiếp ngắn gọn yêu cầu hệ thống thẩm định/kết luận dự án hiện tại
        if re.search(
            r"^(?:hay\s+|hãy\s+)?(?:tham dinh|thẩm định|tham duyet|thẩm duyệt|kiem duyet|kiểm duyệt|ket luan|kết luận)(?:\s+(?:ngay|giup|giúp|toi|tôi|ho so|hồ sơ|du an|dự án|cong trinh|công trình|nay|này|hien tai|hiện tại|pccc))*[\s?.!]*$",
            candidate,
        ):
            return True

        # 2. Yêu cầu kết luận / cấp phép / đạt chuẩn cho dự án hiện tại
        has_verdict_intent = bool(re.search(
            r"(?:ket luan|kết luận|ket qua|kết quả|cap phep|cấp phép|duoc duyet|được duyệt|tham duyet|thẩm duyệt|tham dinh|thẩm định|nghiem thu|nghiệm thu|thuoc dien|thuộc diện|dat chuan|đạt chuẩn|co dat|có đạt|du dieu kien|đủ điều kiện|dat khong|đạt không|duoc khong|được không|phe duyet|phê duyệt)",
            candidate,
        ))

        if has_project_ref and has_verdict_intent:
            return True

        # 3. Các câu hỏi đặc thù kết luận cấp phép trực tiếp
        if re.search(r"(?:ket luan|kết luận|ket qua|kết quả)\s+(?:cap phep|cấp phép|tham duyet|thẩm duyệt|tham dinh|thẩm định)", candidate):
            return True
        if not has_inline_scenario_scale and re.search(
            r"(?:co|có|duoc|được)\s+(?:cap phep|cấp phép|nghiem thu|nghiệm thu|phe duyet|phê duyệt|tham duyet|thẩm duyệt)\s+(?:khong|không)",
            candidate,
        ):
            return True

    return False


def is_general_theory_query(text: str) -> bool:
    """Xác định xem câu hỏi có thuộc phạm vi lý thuyết, quy chuẩn, kỹ thuật PCCC hoặc các loại hình công trình hay không (DEF-01)."""
    if not text:
        return False
    t = text.lower().strip()
    stripped_t = strip_vietnamese_accents(t)

    # Chặn sớm các câu hỏi ngoài lề hoàn toàn (thời tiết, bóng đá, nấu ăn...)
    if re.search(r"(?:thoi tiet|thời tiết|bong da|bóng đá|gia vang|giá vàng|xo so|xổ số|chung khoan|chứng khoán)", stripped_t):
        return False

    for candidate in (t, stripped_t):
        if re.search(
            r"(?:pccc|phong chay|phòng cháy|chua chay|chữa cháy|cuu hoa|cứu hỏa|cuu nan|cứu nạn|cuu ho|cứu hộ|"
            r"luat|luật|quy chuan|quy chuẩn|tieu chuan|tiêu chuẩn|nghi dinh|nghị định|thong tu|thông tư|quy dinh|quy định|"
            r"huong dan|hướng dẫn|dieu khoan|điều khoản|trich dan|trích dẫn|trich luc|trích lục|tra cuu|tra cứu|van ban|văn bản|"
            r"ma hieu|mã hiệu|qcvn|tcvn|nd105|nđ105|147/2020|"
            r"loai thang|loại thang|buong thang|buồng thang|cau thang|cầu thang|thang bo|thang bộ|thang thoat|thang thoát|thang may|thang máy|"
            r"thoat hiem|thoát hiểm|thoat nan|thoát nạn|loi thoat|lối thoát|duong thoat|đường thoát|hanh lang|hành lang|cua thoat|cửa thoát|cua chong chay|cửa chống cháy|"
            r"vach ngan|vách ngăn|tuong ngan|tường ngăn|san ngan|sàn ngăn|ngan chay|ngăn cháy|chong chay|chống cháy|chay lan|cháy lan|"
            r"bao chay|báo cháy|dau bao|đầu báo|sprinkler|drencher|hong nuoc|họng nước|vach tuong|vách tường|tru nuoc|trụ nước|"
            r"tram bom|trạm bơm|may bom|máy bơm|be nuoc|bể nước|binh chua chay|bình chữa cháy|binh bot|bình bột|binh co2|bình co2|"
            r"khi|khí|hut khoi|hút khói|thong gio|thông gió|ap suat|áp suất|tang ap|tăng áp|khoang dem|khoang đệm|"
            r"chong set|chống sét|khoang cach|khoảng cách|khoang lui|khoảng lùi|duong giao thong|đường giao thông|xe chua chay|xe chữa cháy|"
            r"bac chiu lua|bậc chịu lửa|khoang chay|khoang cháy|chieu cao|chiều cao|dien tich|diện tích|khoi tich|khối tích|so tang|số tầng|tang ham|tầng hầm|"
            r"gioi han chiu lua|giới hạn chịu lửa|hang nguy hiem|hạng nguy hiểm|\bei\b|\brei\b|"
            r"karaoke|vu truong|vũ trường|quan bar|quán bar|gara|bai do|bãi đỗ|nha de xe|nhà để xe|xang dau|xăng dầu|khi dot|khí đốt|\blpg\b|tram bien ap|trạm biến áp|"
            r"nha cao|nhà cao|nha hon hop|nhà hỗn hợp|hon hop|hỗn hợp|da nang|đa năng|ket hop kinh doanh|kết hợp kinh doanh|nha o rieng le|nhà ở riêng lẻ|nha dan|nhà dân|biet thu|biệt thự|nha pho|nhà phố|shophouse|"
            r"chung cu|chung cư|ky tuc xa|ký túc xá|nha tro|nhà trọ|phong tro|phòng trọ|nha tap the|nhà tập thể|"
            r"van phong|văn phòng|cong so|công sở|tru so|trụ sở|khach san|khách sạn|nha nghi|nhà nghỉ|nha khach|nhà khách|resort|"
            r"cho|chợ|sieu thi|siêu thị|trung tam thuong mai|trung tâm thương mại|cua hang|cửa hàng|nha hang|nhà hàng|quan an|quán ăn|"
            r"nha xuong|nhà xưởng|nha may|nhà máy|xuong san xuat|xưởng sản xuất|co so san xuat|cơ sở sản xuất|xi nghiep|xí nghiệp|khu cong nghiep|khu công nghiệp|"
            r"nha kho|nhà kho|kho hang|kho hàng|gia do|giá đỡ|ke cao|kệ cao|"
            r"truong hoc|trường học|co so giao duc|cơ sở giáo dục|mam non|mầm non|nha tre|nhà trẻ|tieu hoc|tiểu học|trung hoc|trung học|dai hoc|đại học|cao dang|cao đẳng|"
            r"benh vien|bệnh viện|co so y te|cơ sở y tế|phong kham|phòng khám|tram y te|trạm y tế|dieu duong|điều dưỡng|"
            r"rap hat|rạp hát|hoi truong|hội trường|su kien|sự kiện|rap chieu phim|rạp chiếu phim|nha van hoa|nhà văn hóa|trung tam hoi nghi|trung tâm hội nghị|san van dong|sân vận động|nha thi dau|nhà thi đấu|"
            r"tham duyet|thẩm duyệt|tham dinh|thẩm định|nghiem thu|nghiệm thu|cap phep|cấp phép|kiem dinh|kiểm định|kiem duyet|kiểm duyệt|"
            r"trang bi|trang bị|phuong tien|phương tiện|quy mo|quy mô|thuoc dien|thuộc diện|nguong|ngưỡng|"
            r"tai lieu|tài liệu|file|tai len|tải lên|vua tai|vừa tải|vua up|vừa up|vua nap|vừa nạp|nap file|nạp file|tri thuc|tri thức|"
            r"da up|đã up|da nap|đã nạp|da tai|đã tải|tui up|tui tai|thu vien|thư viện|doc file|đọc file|noi dung|nội dung|tom tat|tóm tắt|"
            r"tim hieu|tìm hiểu|nghien cuu|nghiên cứu|he thong|hệ thống|ban ve|bản vẽ|chieu sang su co|chiếu sáng sự cố|den exit|đèn exit|"
            r"\b2622\b|\b13456\b|\b7336\b|\b5687\b|\b9385\b|\b7568\b|\b12110\b|\b13333\b|\b13657\b|\b14496\b|\b6161\b|\b3890\b)",
            candidate,
        ):
            return True
    return False


def _get_building_type_pccc_guidance(project_info: Dict[str, Any], message_text: str) -> List[str]:
    """Trả về hướng dẫn kỹ thuật PCCC chi tiết và căn cứ quy chuẩn cho từng loại hình công trình (14 nhóm công năng)."""
    # Câu hỏi quy chuẩn đích danh không có kịch bản công trình (vd: QCVN 02-2020 bơm dự phòng, hoặc trích 2+ TCVN/QCVN không kèm quy mô) -> không chèn hướng dẫn loại công trình
    explicit_codes = _extract_explicit_standard_codes(message_text)
    if explicit_codes and (
        not _has_building_scenario_in_query(message_text)
        or (len(explicit_codes) >= 2 and _extract_inline_scenario(message_text) is None)
    ):
        return []

    p_type = str(project_info.get("type") or "").lower()
    q_lower = (message_text or "").lower()
    # Nếu câu hỏi tự nêu loại công trình, ưu tiên đối chiếu theo câu hỏi thay vì để loại hình phiên đang mở lấn át
    target_text = q_lower if _has_building_scenario_in_query(message_text) else f"{p_type} {q_lower}"
    stripped = strip_vietnamese_accents(target_text)
    has_no_high_rack = bool(_NO_HIGH_RACK_RE.search(stripped))

    guidance: List[str] = []

    if any(k in stripped for k in ["karaoke", "vu truong", "quan bar", "dich vu vu truong"]):
        karaoke_thr = get_appraisal_threshold_summary("karaoke_entertainment")
        guidance.extend([
            "- **Loại hình công trình:** Cơ sở kinh doanh dịch vụ Karaoke, Vũ trường (Nhóm F2.1/F3.2).",
            f"- **Ngưỡng thẩm định thiết kế PCCC ([347/2026/NĐ-CP]):** {karaoke_thr}",
            "- **Yêu cầu kỹ thuật trọng tâm ([147/2020/TT-BCA], [QCVN 06:2022/BXD (Sửa đổi 01-2023)], [QCVN 10:2025/BCA]):**",
            "  + Bố trí tối thiểu **02 lối thoát nạn độc lập** cho mỗi tầng; chiều rộng lối đi, bản thang và cửa thoát nạn >= 1,0m–1,2m; vật liệu trang trí cách âm/tiêu âm phải là vật liệu khó cháy hoặc không cháy.",
            "  + Trang bị hệ thống báo cháy tự động [TCVN 7568-14:2025], hệ thống họng nước chữa cháy trong nhà, chữa cháy tự động Sprinkler [TCVN 7336:2021], đèn chỉ dẫn thoát nạn [TCVN 13456:2022] và mặt nạ phòng độc tại các phòng hát.",
        ])
    elif any(k in stripped for k in ["ket hop kinh doanh", "shophouse", "nha o ket hop"]):
        guidance.extend([
            "- **Loại hình công trình:** Nhà ở riêng lẻ kết hợp sản xuất, kinh doanh (Shophouse).",
            "- **Căn cứ áp dụng:** [QCVN 06:2022/BXD (Sửa đổi 01-2023)] (Mục A.4 Phụ lục A), [347/2026/NĐ-CP], [NĐ105/2025/NĐ-CP], [QCVN 10:2025/BCA].",
            "- **Yêu cầu kỹ thuật trọng tâm:**",
            "  + Khu vực kinh doanh, tồn chứa hàng hóa phải được **ngăn cháy lan** với phần để ở và cầu thang thoát nạn bằng tường/vách ngăn cháy (EI 45–60) và sàn ngăn cháy (REI 45–60).",
            "  + Đảm bảo lối thoát nạn từ phần ở không đi xuyên qua khu vực kinh doanh không được ngăn cháy; bố trí lối thoát khẩn cấp thứ 2 qua ban công, lô gia, sân thượng hoặc thang ngoài nhà.",
            "  + Không bố trí kinh doanh, bảo quản hàng hóa nguy hiểm cháy nổ hạng A, B trong nhà ở; trang bị thiết bị cảnh báo cháy (hoặc hệ thống báo cháy tự động tùy quy mô theo [QCVN 10:2025/BCA]), bình chữa cháy xách tay và đèn chiếu sáng sự cố [TCVN 13456:2022].",
        ])
    elif any(k in stripped for k in ["nha o rieng le", "nha dan", "biet thu", "nha pho"]):
        guidance.extend([
            "- **Loại hình công trình:** Nhà ở riêng lẻ (Nhóm F1.4).",
            "- **Căn cứ áp dụng:** [QCVN 06:2022/BXD (Sửa đổi 01-2023)], [TCVN 2622:1995], [NĐ105/2025/NĐ-CP].",
            "- **Yêu cầu kỹ thuật trọng tâm:**",
            "  + Nhà ở riêng lẻ từ **6 tầng trở xuống** không thuộc diện bắt buộc thẩm định thiết kế về PCCC (trừ khi chuyển đổi công năng kết hợp sản xuất, kinh doanh đạt ngưỡng Phụ lục III).",
            "  + Khuyến nghị bố trí tối thiểu **02 lối thoát hiểm** (cầu thang bộ trong nhà và lối thoát khẩn cấp qua ban công, sân thượng hoặc ô cửa mở trên lồng sắt), lắp đặt thiết bị cảnh báo khói độc lập và bình chữa cháy xách tay tại mỗi tầng.",
        ])
    elif any(k in stripped for k in ["nha hon hop", "hon hop", "da nang"]):
        mixed_thr = get_appraisal_threshold_summary("mixed_residential")
        guidance.extend([
            "- **Loại hình công trình:** Nhà hỗn hợp (thương mại, dịch vụ, văn phòng kết hợp căn hộ ở).",
            f"- **Ngưỡng thẩm định thiết kế PCCC ([347/2026/NĐ-CP]):** {mixed_thr}",
            "- **Yêu cầu kỹ thuật trọng tâm ([QCVN 06:2022/BXD (Sửa đổi 01-2023)], [QCVN 10:2025/BCA]):**",
            "  + Phân chia khoang cháy và ngăn cách phần công năng thương mại/công cộng với phần ở bằng tường và sàn ngăn cháy loại 1 (REI 150) hoặc loại 2 (REI 60); lối thoát nạn của khối ở phải tách biệt với khối thương mại.",
            "  + Khi chiều cao PCCC > 28m: bắt buộc bố trí buồng thang bộ không nhiễm khói (**N1**, hoặc **N2/N3** có tăng áp [TCVN 5687:2024]) và thang máy chữa cháy.",
            "  + Trang bị hệ thống báo cháy tự động [TCVN 7568-14:2025], chữa cháy tự động Sprinkler [TCVN 7336:2021], họng nước chữa cháy trong/ngoài nhà và hệ thống hút khói hành lang.",
        ])
    elif any(k in stripped for k in ["chung cu", "ky tuc xa", "nha tro", "phong tro", "nha tap the"]):
        guidance.extend([
            "- **Loại hình công trình:** Nhà chung cư, ký túc xá, nhà tập thể, nhà trọ (Nhóm F1.2, F1.3).",
            "- **Ngưỡng thẩm định thiết kế PCCC ([347/2026/NĐ-CP]):** Bắt buộc thẩm định khi cao từ **7 tầng** trở lên hoặc tổng diện tích sàn từ **3.000 m²** trở lên (Mục 1 Phụ lục III).",
            "- **Yêu cầu kỹ thuật trọng tâm ([QCVN 06:2022/BXD (Sửa đổi 01-2023)], [QCVN 10:2025/BCA]):**",
            "  + Mỗi tầng có diện tích >= 500 m² (hoặc theo quy mô người) phải có tối thiểu **02 lối thoát nạn độc lập**; nhà có chiều cao PCCC > 28m phải sử dụng buồng thang bộ không nhiễm khói N1/N2/N3.",
            "  + Trang bị hệ thống báo cháy tự động [TCVN 7568-14:2025], hệ thống chữa cháy tự động Sprinkler [TCVN 7336:2021] (khi cao >= 30m hoặc thuộc diện bắt buộc theo [QCVN 10:2025/BCA]), họng nước chữa cháy vách tường, hệ thống hút khói [TCVN 5687:2024] và đèn chỉ dẫn thoát nạn [TCVN 13456:2022].",
        ])
    elif any(k in stripped for k in ["khach san", "van phong", "nha nghi", "nha khach", "resort", "tru so", "cong so"]):
        office_thr = get_appraisal_threshold_summary("office_hotel")
        guidance.extend([
            "- **Loại hình công trình:** Trụ sở cơ quan, văn phòng làm việc, khách sạn, cơ sở lưu trú (Nhóm F1.2, F4.3).",
            f"- **Ngưỡng thẩm định thiết kế PCCC ([347/2026/NĐ-CP]):** {office_thr}",
            "- **Yêu cầu kỹ thuật trọng tâm ([QCVN 06:2022/BXD (Sửa đổi 01-2023)], [QCVN 10:2025/BCA]):**",
            "  + Đảm bảo bậc chịu lửa (Bậc I, II hoặc III theo chiều cao và diện tích khoang cháy); mỗi tầng bố trí tối thiểu **02 lối thoát nạn**, cửa buồng thang bộ ngăn cháy có cơ cấu tự đóng.",
            "  + Trang bị hệ thống báo cháy tự động [TCVN 7568-14:2025], họng nước chữa cháy trong nhà, chữa cháy tự động Sprinkler [TCVN 7336:2021], hút khói hành lang [TCVN 5687:2024] và chiếu sáng sự cố [TCVN 13456:2022].",
        ])
    elif (
        bool(re.search(r"(?<![a-zà-ỹ])chợ(?![a-zà-ỹ])", target_text))
        or any(k in stripped for k in ["cho truyen thong", "cho dau moi", "trung tam thuong mai", "sieu thi", "cua hang", "nha hang", "quan an"])
    ):
        market_thr = get_appraisal_threshold_summary("market_mall")
        guidance.extend([
            "- **Loại hình công trình:** Chợ, Trung tâm thương mại, Siêu thị, Cửa hàng dịch vụ ăn uống (Nhóm F3.1, F3.2).",
            f"- **Ngưỡng thẩm định thiết kế PCCC ([347/2026/NĐ-CP]):** {market_thr}",
            "- **Yêu cầu kỹ thuật trọng tâm ([TCVN 6161:1996], [QCVN 06:2022/BXD (Sửa đổi 01-2023)], [QCVN 10:2025/BCA]):**",
            "  + Phân chia khoang cháy, bố trí lối đi thoát nạn thông thoáng giữa các dãy quầy hàng (rộng >= 1,4m–2,0m) dẫn trực tiếp ra tối thiểu **02 lối thoát nạn độc lập**; cửa thoát nạn mở ra ngoài theo chiều thoát nạn.",
            "  + Trang bị hệ thống báo cháy tự động [TCVN 7568-14:2025], chữa cháy tự động Sprinkler [TCVN 7336:2021], họng nước chữa cháy trong/ngoài nhà, hệ thống hút khói [TCVN 5687:2024] và chiếu sáng sự cố [TCVN 13456:2022].",
        ])
    elif any(k in stripped for k in ["gara", "xe o to", "bai do", "nha de xe"]):
        garage_thr = get_appraisal_threshold_summary("garage")
        guidance.extend([
            "- **Loại hình công trình:** Nhà để xe ô tô, xe máy dạng kín / Gara tầng hầm (Nhóm F5.2).",
            f"- **Ngưỡng thẩm định thiết kế PCCC ([347/2026/NĐ-CP]):** {garage_thr}",
            "- **Yêu cầu kỹ thuật trọng tâm ([QCVN 13:2018/BXD], [QCVN 06:2022/BXD (Sửa đổi 01-2023)], [QCVN 10:2025/BCA]):**",
            "  + Ngăn cách gara với các khu vực công năng khác bằng tường ngăn cháy loại 1 (REI 150) và sàn ngăn cháy (REI 90–150); bố trí ram dốc cho xe và tối thiểu **02 lối thoát nạn cho người** qua khoang đệm ngăn cháy có tăng áp.",
            "  + Bắt buộc trang bị hệ thống báo cháy tự động [TCVN 7568-14:2025], hệ thống chữa cháy tự động Sprinkler/bọt [TCVN 7336:2021], họng nước vách tường và hệ thống hút khói cơ khí [TCVN 5687:2024].",
        ])
    elif any(k in stripped for k in ["nha kho", "kho hang", "gia do", "ke cao"]) or re.search(r"\bkho\b", stripped):
        wh_thr = get_appraisal_threshold_summary("warehouse")
        is_high_rack = (
            not has_no_high_rack
            and any(k in stripped for k in ["gia do", "ke cao", "5,5m", "5.5m"])
        )
        if is_high_rack:
            guidance.extend([
                "- **Loại hình công trình:** Nhà kho xếp giá đỡ kệ cao trên 5,5 m (Nhóm F5.2).",
                f"- **Ngưỡng thẩm định thiết kế PCCC ([347/2026/NĐ-CP]):** {wh_thr}",
                "- **Căn cứ áp dụng:** [TCVN 14496:2025], [QCVN 06:2022/BXD (Sửa đổi 01-2023)], [347/2026/NĐ-CP], [NĐ105/2025/NĐ-CP], [QCVN 10:2025/BCA].",
                "- **Yêu cầu kỹ thuật trọng tâm:**",
                "  + Xác định rõ **hạng nguy hiểm cháy và cháy nổ (A, B, C, D, E)** để xác định bậc chịu lửa và diện tích khoang cháy tối đa.",
                "  + Với kho xếp hàng trên giá đỡ cao trên 5,5 m, áp dụng [TCVN 14496:2025] và [TCVN 7336:2021] bố trí hệ thống chữa cháy tự động Sprinkler (đầu phun trần và đầu phun trong kệ hàng), hệ thống báo cháy tự động [TCVN 7568-14:2025], hút khói và đường cho xe chữa cháy tiếp cận.",
            ])
        else:
            guidance.extend([
                "- **Loại hình công trình:** Nhà kho, kho chứa hàng hóa thông thường (Nhóm F5.2, không xếp kệ cao > 5,5 m).",
                f"- **Ngưỡng thẩm định thiết kế PCCC ([347/2026/NĐ-CP]):** {wh_thr}",
                "- **Căn cứ áp dụng:** [347/2026/NĐ-CP], [NĐ105/2025/NĐ-CP], [QCVN 06:2022/BXD (Sửa đổi 01-2023)], [QCVN 10:2025/BCA].",
                "- **Yêu cầu kỹ thuật trọng tâm:**",
                "  + Đối chiếu đồng thời **Phụ lục III [347/2026/NĐ-CP]** (thẩm định thiết kế), **Phụ lục I, Phụ lục II và Phụ lục VII [NĐ105/2025/NĐ-CP]** (diện quản lý PCCC, cơ sở nguy hiểm cháy nổ và bảo hiểm cháy nổ bắt buộc).",
                "  + Trang bị hệ thống báo cháy tự động [TCVN 7568-14:2025], hệ thống họng nước chữa cháy trong nhà (theo Bảng B.1 [QCVN 10:2025/BCA]), cấp nước chữa cháy ngoài nhà, bình chữa cháy xách tay và đèn chiếu sáng sự cố [TCVN 13456:2022]; đối chiếu Bảng A.1 [QCVN 10:2025/BCA] cho Sprinkler (kho nông sản dạng hạt không xếp kệ cao chỉ bắt buộc Sprinkler khi diện tích sàn >= 3.000 m²).",
            ])
    elif any(k in stripped for k in ["nha may", "nha xuong", "san xuat", "xi nghiep", "khu cong nghiep"]):
        factory_thr = get_appraisal_threshold_summary("factory")
        guidance.extend([
            "- **Loại hình công trình:** Nhà máy, nhà xưởng sản xuất công nghiệp (Nhóm F5.1).",
            f"- **Ngưỡng thẩm định thiết kế PCCC ([347/2026/NĐ-CP]):** {factory_thr}",
            "- **Căn cứ áp dụng:** [QCVN 06:2022/BXD (Sửa đổi 01-2023)], [347/2026/NĐ-CP], [NĐ105/2025/NĐ-CP], [QCVN 10:2025/BCA], [TCVN 2622:1995].",
            "- **Yêu cầu kỹ thuật trọng tâm:**",
            "  + Phân loại **hạng nguy hiểm cháy nổ (A, B, C, D, E)** để đối chiếu Phụ lục III [347/2026/NĐ-CP], bậc chịu lửa và diện tích khoang cháy tối đa.",
            "  + Đảm bảo khoảng cách đến lối thoát nạn gần nhất, tối thiểu **02 lối thoát nạn độc lập** có chiều rộng >= 1,0m–1,2m, cửa mở ra ngoài theo chiều thoát nạn.",
            "  + Trang bị hệ thống báo cháy tự động [TCVN 7568-14:2025], chữa cháy tự động [TCVN 7336:2021] (theo Bảng A.1 [QCVN 10:2025/BCA]), cấp nước chữa cháy trong/ngoài nhà (Bảng B.1 [QCVN 10:2025/BCA]), thông gió hút khói [TCVN 5687:2024] và chống sét [TCVN 9385:2012].",
        ])
    elif any(k in stripped for k in ["truong hoc", "giao duc", "mam non", "nha tre", "tieu hoc", "trung hoc", "dai hoc", "cao dang"]):
        guidance.extend([
            "- **Loại hình công trình:** Cơ sở giáo dục, trường học, nhà trẻ, trường mầm non (Nhóm F1.1, F4.1, F4.2).",
            "- **Căn cứ áp dụng:** [QCVN 06:2022/BXD (Sửa đổi 01-2023)], [347/2026/NĐ-CP], [NĐ105/2025/NĐ-CP], [QCVN 10:2025/BCA], [TCVN 2622:1995].",
            "- **Yêu cầu kỹ thuật trọng tâm:**",
            "  + Đối chiếu ngưỡng thẩm định theo cấp học (số cháu/diện tích đối với mầm non; số tầng/tổng diện tích sàn hoặc khối tích đối với trường phổ thông, đại học theo Phụ lục III [347/2026/NĐ-CP]).",
            "  + Khối nhà trẻ, mầm non (F1.1) giới hạn chiều cao bố trí tầng và bắt buộc có tối thiểu **02 lối thoát nạn độc lập** mỗi tầng, hành lang rộng >= 1,4m–2,2m, tuyệt đối không dùng cầu thang xoắn hoặc bậc thang hình rẻ quạt.",
            "  + Trang bị hệ thống báo cháy tự động [TCVN 7568-14:2025], hệ thống loa thông báo hướng dẫn thoát nạn, họng nước chữa cháy trong nhà, bình chữa cháy và đèn chỉ dẫn thoát nạn [TCVN 13456:2022].",
        ])
    elif any(k in stripped for k in ["benh vien", "y te", "phong kham", "tram y te", "dieu duong"]):
        guidance.extend([
            "- **Loại hình công trình:** Bệnh viện, phòng khám, cơ sở y tế, nhà điều dưỡng (Nhóm F1.1, F3.4).",
            "- **Căn cứ áp dụng:** [QCVN 06:2022/BXD (Sửa đổi 01-2023)], [347/2026/NĐ-CP], [NĐ105/2025/NĐ-CP], [QCVN 10:2025/BCA].",
            "- **Yêu cầu kỹ thuật trọng tâm:**",
            "  + Đảm bảo bậc chịu lửa Bậc I/II; hành lang khu điều trị nội trú có chiều rộng thông thủy >= 2,4m để quay cáng bệnh nhân, cửa phòng bệnh và cửa thoát nạn rộng >= 1,2m; bố trí tối thiểu **02 lối thoát nạn** và vùng an toàn ngăn cháy.",
            "  + Trang bị thang máy chữa cháy/chở cáng bệnh nhân, hệ thống báo cháy tự động [TCVN 7568-14:2025], hệ thống chữa cháy tự động Sprinkler [TCVN 7336:2021], họng nước chữa cháy, hút khói [TCVN 5687:2024] và chiếu sáng sự cố [TCVN 13456:2022].",
        ])
    elif any(k in stripped for k in ["rap hat", "hoi truong", "su kien", "rap chieu phim", "nha van hoa", "trung tam hoi nghi", "san van dong", "nha thi dau"]):
        guidance.extend([
            "- **Loại hình công trình:** Rạp hát, rạp chiếu phim, hội trường, trung tâm tổ chức sự kiện, nhà văn hóa (Nhóm F2.1, F2.2).",
            "- **Căn cứ áp dụng:** [QCVN 06:2022/BXD (Sửa đổi 01-2023)], [347/2026/NĐ-CP], [NĐ105/2025/NĐ-CP], [QCVN 10:2025/BCA], [TCVN 2622:1995].",
            "- **Yêu cầu kỹ thuật trọng tâm:**",
            "  + Đối chiếu ngưỡng thẩm định theo sức chứa (số chỗ ngồi từ 300 chỗ trở lên) hoặc số tầng / tổng diện tích sàn theo Phụ lục III [347/2026/NĐ-CP].",
            "  + Gian khán giả đông người bắt buộc có tối thiểu **02–04 lối thoát nạn độc lập**, tổng chiều rộng cửa thoát nạn tính theo số người lớn nhất (cửa mở ra ngoài theo chiều thoát nạn, không làm bậc ngưỡng cửa); ghế ngồi khán phòng phải được cố định xuống sàn.",
            "  + Trang bị hệ thống báo cháy tự động [TCVN 7568-14:2025], chữa cháy tự động Sprinkler/Drencher màn nước sân khấu [TCVN 7336:2021], hệ thống hút khói [TCVN 5687:2024] và đèn chiếu sáng sự cố [TCVN 13456:2022].",
        ])
    elif any(k in stripped for k in ["xang dau", "khi dot", "lpg", "tram bien ap"]):
        guidance.extend([
            "- **Loại hình công trình:** Cửa hàng xăng dầu, trạm cấp khí đốt LPG, công trình năng lượng.",
            "- **Căn cứ áp dụng:** [QCVN 01:2020/BCT], [TCVN 9385:2012], [347/2026/NĐ-CP], [QCVN 10:2025/BCA].",
            "- **Yêu cầu kỹ thuật trọng tâm:**",
            "  + Đảm bảo khoảng cách an toàn PCCC từ bể chứa xăng dầu đặt ngầm, cột bơm và họng nhập kín đến ranh giới công trình lân cận theo [QCVN 01:2020/BCT].",
            "  + Hệ thống điện, chiếu sáng và máy bơm đạt chuẩn phòng nổ (Ex); trang bị hệ thống chống sét đánh thẳng và nối đất chống tĩnh điện [TCVN 9385:2012], hệ thống thu hồi hơi xăng dầu và đầy đủ bình chữa cháy bột/CO2.",
        ])

    return guidance


async def _ask_gemini_theory(
    query: str,
    citations: List[Dict[str, Any]],
    project_info: Optional[Dict[str, Any]] = None,
    building_guidance: Optional[List[str]] = None,
    scenario_assessment: Optional[List[str]] = None,
) -> Optional[str]:
    """Tối ưu tốc độ & token: Gọi Gemini với thinking_budget=0 và failover model để giải đáp lý thuyết nhanh."""
    import os
    from app import config as app_config

    api_key = (app_config.GEMINI_API_KEY or os.environ.get("GEMINI_API_KEY", "")).strip()
    if not api_key:
        return None

    try:
        from app.gemini_client import generate_content_with_retry
        from google.genai import types

        cit_parts = []
        for c in citations[:6]:
            body = c.get("full_context") or c.get("snippet") or ""
            if "chưa có toàn văn" in body.lower():
                cit_parts.append(f"- [{c['code']}] {c['title']}")
            else:
                cit_parts.append(f"- [{c['code']}] {c['title']}:\n{body}")

        cit_text = "\n\n".join(cit_parts)
        p_context = ""
        if scenario_assessment:
            p_context += (
                "\nKẾT LUẬN SÀNG LỌC TẤT ĐỊNH TỪ BỘ QUY TẮC HỆ THỐNG (bắt buộc tuân thủ, KHÔNG nói ngược lại):\n"
                + "\n".join(scenario_assessment)
            )
        elif project_info and project_info.get("type"):
            p_context = (
                f"\nLoại công trình đang chọn trên hồ sơ: {project_info.get('type')} "
                f"(Quy mô: {project_info.get('floors') or 0} tầng, diện tích: {project_info.get('totalFloorArea') or 0} m²)."
            )
        if building_guidance:
            p_context += "\nKhung quy định chuẩn cho loại công trình này:\n" + "\n".join(building_guidance)

        sys_prompt = (
            "Bạn là chuyên gia tư vấn quy chuẩn PCCC Việt Nam (QCVN 06:2022/BXD, QCVN 10:2025/BCA, QCVN 02:2020/BCA, TCVN, NĐ 105/2025/NĐ-CP, NĐ 347/2026/NĐ-CP và các tài liệu chuyên ngành do người dùng nạp vào). "
            "Trả lời ngắn gọn, chuẩn xác, đầy đủ và trực tiếp vào câu hỏi của người dùng dựa trên kết luận sàng lọc hệ thống (nếu có) và tài liệu tham khảo trong thư viện RAG dưới đây. "
            "Nếu người dùng hỏi về một quy chuẩn cụ thể (vd QCVN 02:2020/BCA), trả lời tập trung đúng điều khoản của quy chuẩn đó, KHÔNG lồng ghép thông tin loại công trình không liên quan. "
            "Luôn đính kèm trích dẫn mã quy chuẩn dạng [Mã văn bản] (KHÔNG bọc dấu ** quanh thẻ [Mã văn bản]) để người dùng bấm xem. "
            "Không tự nhận thẩm quyền nhà nước và không suy đoán số liệu chưa có."
        )
        user_content = f"Câu hỏi của người dùng: {query}{p_context}\n\nTài liệu tham khảo đối chiếu từ thư viện RAG:\n{cit_text}"
        config = types.GenerateContentConfig(
            system_instruction=sys_prompt,
            temperature=0.1,
            max_output_tokens=1200,
            thinking_config=types.ThinkingConfig(thinking_budget=0),
        )
        response = await generate_content_with_retry(
            contents=[{"role": "user", "parts": [{"text": user_content}]}],
            config=config,
        )
        text = getattr(response, "text", "") or ""
        return text.strip() if text.strip() else None
    except Exception as e:
        logger.warning("Gemini theory answering failed, falling back to deterministic RAG: %s", e)
        return None


async def generate_hybrid_rag_reply(
    db: AsyncSession,
    session: ChatSession,
    message_text: str,
    is_general_theory: bool = False,
) -> Dict[str, Any]:
    """Tạo câu trả lời kết hợp tra cứu điều khoản thật và bộ quy tắc thẩm định (Ngày 4 kế hoạch & DEF-01)."""
    pinfo = session.project_data.to_dict() if session.project_data else {}
    explicit_std_canons = _extract_explicit_standard_codes(message_text)
    query_has_building = _has_building_scenario_in_query(message_text)
    inline_scenario_probe = _extract_inline_scenario(message_text)
    is_standalone_std = bool(explicit_std_canons) and (
        not query_has_building
        or (len(explicit_std_canons) >= 2 and inline_scenario_probe is None)
    )

    cache_scope = (
        "standalone"
        if is_standalone_std
        else ("inline" if query_has_building else (str(pinfo.get("type") or "").strip().lower() or "general"))
    )
    cache_key = f"{cache_scope}||{message_text}"

    # BM-01: Kiểm tra cache tức thì theo khóa đã tách ngữ cảnh (ngăn cross-session cache poisoning)
    if is_general_theory:
        cached = rag_query_cache.get(cache_key)
        if cached is not None:
            return cached

    basis = (
        session.checklist[0].get("reviewedBasis")
        if session.checklist and isinstance(session.checklist[0], dict)
        else None
    )

    # 1. Tra cứu các văn bản luật phù hợp trong cơ sở dữ liệu
    citations = await search_citations_for_project_and_query(
        db,
        message_text,
        {} if is_standalone_std else pinfo,
        basis,
    )

    # Giải phóng giao dịch đọc DB trước khi gọi Gemini HTTP bên ngoài
    if hasattr(db, "in_transaction") and db.in_transaction():
        await db.rollback()

    inline_scenario = None if is_standalone_std else inline_scenario_probe
    scenario_assessment = _format_inline_scenario_assessment(inline_scenario) if inline_scenario else []
    building_guidance = [] if is_standalone_std else _get_building_type_pccc_guidance(pinfo, message_text)

    # 2. Xử lý trường hợp câu hỏi lý thuyết / quy chuẩn chung hoặc tư vấn kịch bản nội tuyến (DEF-01)
    if is_general_theory:
        ai_reply = await _ask_gemini_theory(
            message_text,
            citations,
            None if is_standalone_std else pinfo,
            building_guidance,
            scenario_assessment=scenario_assessment,
        )
        if ai_reply:
            reply = ai_reply
        elif scenario_assessment or citations or building_guidance:
            lines = [
                "Chào bạn! Dưới đây là giải đáp & căn cứ quy chuẩn PCCC cho câu hỏi của bạn:\n"
            ]
            if scenario_assessment:
                lines.extend(scenario_assessment)
                lines.append("")
            if building_guidance:
                lines.append("🏢 **Hướng dẫn kỹ thuật PCCC trọng tâm theo loại hình công trình:**")
                lines.extend(building_guidance)
                lines.append("")

            max_extract_len = 900 if is_standalone_std else 480
            for cit in citations:
                tag = f"[{cit['code']}]"
                lines.append(f"• Theo {tag} ({cit['title']}):")
                text_extract = cit.get("full_context") or cit.get("snippet") or ""
                cleaned_extract = re.sub(r"\s+", " ", text_extract).strip()
                if len(cleaned_extract) > max_extract_len:
                    cleaned_extract = cleaned_extract[: max_extract_len - 3] + "..."
                if cleaned_extract and "chưa có toàn văn" not in cleaned_extract.lower():
                    lines.append(f"  *Trích lục quy định:* \"{cleaned_extract}\"")
                elif cit.get("snippet"):
                    lines.append(f"  *Trích yếu:* \"{cit['snippet']}\"")
            lines.append("\n💡 *Bạn có thể bấm vào thẻ [Mã văn bản] để xem tài liệu gốc chi tiết.*")
            reply = "\n".join(lines)
        else:
            reply = (
                "Chào bạn! Dưới đây là thông tin tra cứu quy chuẩn PCCC cho câu hỏi của bạn:\n"
                "• Quy chuẩn áp dụng nền tảng: [QCVN 06:2022/BXD (Sửa đổi 01-2023)] và [NĐ105/2025/NĐ-CP].\n"
                "💡 *Bạn có thể bấm vào thẻ [Mã văn bản] để xem toàn văn quy chuẩn hoặc đặt câu hỏi kèm từ khóa kỹ thuật cụ thể.*"
            )

        rag_result = {
            "reply": reply,
            "citations": citations,
        }
        rag_query_cache.set(cache_key, rag_result)
        return rag_result

    # 3. Câu hỏi gắn liền với kết luận và hồ sơ công trình cụ thể
    p_name = pinfo.get("name") or "Công trình"
    p_type = pinfo.get("type") or "Chưa rõ công năng"
    floors = pinfo.get("floors") or 0
    area = pinfo.get("totalFloorArea") or pinfo.get("floorArea") or 0
    pccc_height = pinfo.get("pcccHeight") or pinfo.get("height") or 0

    reason = session.appraisal_reason or "Chưa có kết luận thẩm duyệt."
    warnings = session.warnings or []

    lines = []
    lines.append(f"Chào bạn! Dưới đây là thông tin tư vấn PCCC cho dự án **{p_name}** ({p_type}):\n")
    lines.append(f"• **Kết quả thẩm định:** {reason}")

    try:
        area_num = float(area)
        area_str = f"{area_num:,.1f}".rstrip("0").rstrip(".") if area_num % 1 else f"{int(area_num):,}"
    except (ValueError, TypeError):
        area_str = str(area)

    if pccc_height:
        lines.append(f"• **Thông số kỹ thuật:** Quy mô {floors} tầng, tổng diện tích {area_str} m², chiều cao PCCC {pccc_height} m.")
    else:
        lines.append(f"• **Thông số kỹ thuật:** Quy mô {floors} tầng, tổng diện tích {area_str} m².")

    if building_guidance:
        lines.append("\n🏢 **Yêu cầu kỹ thuật PCCC đặc thù theo công năng:**")
        lines.extend(building_guidance)

    if warnings:
        lines.append("\n⚠️ **Lưu ý & Khuyến nghị kỹ thuật:**")
        for w in warnings:
            lines.append(f"- {w}")

    # Danh sách căn cứ và trích dẫn điều khoản thật kèm thẻ bấm được
    lines.append("\n📚 **Căn cứ pháp lý & Nguồn trích dẫn điều khoản áp dụng:**")
    for cit in citations:
        tag = f"[{cit['code']}]"
        lines.append(f"- {tag} ({cit['type']}): {cit['title']}")
        if cit.get("snippet"):
            lines.append(f"  *Trích yếu:* \"{cit['snippet']}\"")

    lines.append("\n💡 *Bạn có thể bấm trực tiếp vào thẻ mã văn bản [Mã văn bản] ở trên để mở trực tiếp tài liệu PDF gốc.*")

    reply = "\n".join(lines)
    return {
        "reply": reply,
        "citations": citations,
    }

