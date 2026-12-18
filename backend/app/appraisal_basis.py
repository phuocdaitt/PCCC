"""Classification and scale screening. Unsupported groups require manual review."""
import math
import unicodedata
import re
from typing import Any, Dict, List, Optional, Tuple

# --------------------------------------------------------------------------
# 1. Tiện ích số liệu
# --------------------------------------------------------------------------


def to_number(value: Any) -> float:
    """Ép giá trị bất kỳ về số thực an toàn (>= 0).

    Dữ liệu có thể đến từ form (số), từ OCR/AI (chuỗi như "1.200", "12,5",
    "5 tầng", "500 m2") hoặc rỗng/None. Sai kiểu hoặc không đọc được -> 0
    (nghĩa là "chưa có dữ liệu"), KHÔNG ném lỗi làm hỏng cả bước thẩm định.
    """
    if value is None or isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) and value > 0 else 0.0
    if isinstance(value, str):
        if re.search(r"-\s*\d", value):
            return 0.0
        match = re.search(r"\d[\d.,]*", value)
        if not match:
            return 0.0
        raw = match.group(0).rstrip(".,")
        if re.fullmatch(r"\d{1,3}(\.\d{3})+", raw):  # 1.200 / 3.000.000 (dấu chấm ngăn nghìn)
            raw = raw.replace(".", "")
        elif re.fullmatch(r"\d{1,3}(,\d{3})+", raw):  # 1,200 kiểu quốc tế
            raw = raw.replace(",", "")
        else:
            raw = raw.replace(",", ".")
        try:
            number = float(raw)
        except ValueError:
            return 0.0
        return number if math.isfinite(number) and number > 0 else 0.0
    return 0.0


def fmt_number(value: float) -> str:
    """Định dạng số kiểu Việt Nam: 3000 -> '3.000', 12.5 -> '12,5'."""
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value)):,}".replace(",", ".")
    return f"{value:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def effective_height(project: Dict[str, Any]) -> float:
    """Chiều cao đại diện để xác định có dữ liệu chiều cao hay không (ưu tiên pcccHeight, sau đó height)."""
    pccc = to_number(project.get("pcccHeight"))
    return pccc if pccc > 0 else to_number(project.get("height"))


def building_height(project: Dict[str, Any]) -> float:
    """Chiều cao xây dựng / đỉnh mái (m): ưu tiên trường `height`, fallback `pcccHeight`."""
    h = to_number(project.get("height"))
    return h if h > 0 else to_number(project.get("pcccHeight"))


def pccc_height_value(project: Dict[str, Any]) -> float:
    """Chiều cao PCCC theo QCVN 06:2022/BXD (Mục 1.4.8).

    Nhà 1 tầng nổi không có tầng hầm không có tầng trên nên chiều cao PCCC = 0 m
    (không lấy chiều cao đỉnh mái `height` thay cho chiều cao PCCC).
    """
    floors = int(to_number(project.get("floors")))
    basements = int(to_number(project.get("basements")))
    if floors == 1 and basements == 0:
        return 0.0
    pccc = to_number(project.get("pcccHeight"))
    return pccc if pccc > 0 else to_number(project.get("height"))


# --------------------------------------------------------------------------
# 2. Danh mục nhóm công năng
# --------------------------------------------------------------------------

# Annex III items 3 and 6; applied only after classification.
GENERAL_THRESHOLDS = (("floors", ">=", 7), ("totalFloorArea", ">=", 3000))
CATEGORY_INFO = {
    "karaoke_entertainment": {"label": "Karaoke / vũ trường / quán bar"},
    "mixed_residential": {"label": "Nhà ở riêng lẻ kết hợp kinh doanh / nhà hỗn hợp"},
    "private_house": {"label": "Nhà ở riêng lẻ"},
    "warehouse": {"label": "Nhà kho / kho chứa hàng"},
    "market_mall": {"label": "Chợ / trung tâm thương mại / siêu thị"},
    "school": {"label": "Trường học / cơ sở giáo dục"},
    "hospital_medical": {"label": "Bệnh viện / cơ sở y tế"},
    "office_hotel": {"label": "Văn phòng / công sở / khách sạn"},
    "garage": {"label": "Gara ô tô / bãi đỗ xe"},
    "factory": {"label": "Nhà máy / nhà xưởng"},
    "assembly": {"label": "Rạp hát / hội trường / sự kiện"},
    "fuel_energy": {"label": "Cửa hàng xăng dầu / trạm khí đốt / năng lượng"},
    "unclassified": {"label": "Chưa xác định nhóm công năng"},
}

THRESHOLD_LABELS = {
    "floors": ("Số tầng nổi", "tầng"),
    "totalFloorArea": ("Tổng diện tích sàn", "m²"),
    "height": ("Chiều cao PCCC", "m"),
}

# Giá trị chuẩn của dropdown "Loại & công năng công trình" (Sidebar.tsx) — khớp
# TUYỆT ĐỐI (không quét từ khoá) để mọi lựa chọn có sẵn trên giao diện đều
# được phân loại có chủ đích, không rơi vào "chưa xác định".
_EXACT_TYPE_MAP = {
    "nhà ở riêng lẻ kết hợp kinh doanh": "mixed_residential",
    "nhà hỗn hợp": "mixed_residential",
    "nhà chung cư": "mixed_residential",
    "nhà chung cư, tập thể": "mixed_residential",
    "nhà ở riêng lẻ": "private_house",
    "cơ sở kinh doanh karaoke, vũ trường": "karaoke_entertainment",
    "quán karaoke": "karaoke_entertainment",
    "gara ô tô": "garage",
    "gara ô tô kín": "garage",
    "nhà để xe ô tô dạng kín": "garage",
    "văn phòng, khách sạn công cộng": "office_hotel",
    "văn phòng": "office_hotel",
    "khách sạn": "office_hotel",
    "nhà kho xếp giá đỡ kệ cao": "warehouse",
    "nhà kho": "warehouse",
    "chợ, trung tâm thương mại": "market_mall",
    "trung tâm thương mại": "market_mall",
    "siêu thị": "market_mall",
    "nhà máy, nhà xưởng sản xuất": "factory",
    "nhà máy / nhà xưởng": "factory",
    "cơ sở giáo dục, trường học": "school",
    "bệnh viện, cơ sở y tế": "hospital_medical",
    "rạp hát, hội trường, trung tâm tổ chức sự kiện": "assembly",
    "cửa hàng xăng dầu": "fuel_energy",
}

# Thứ tự có ý nghĩa: nhóm nguy cơ cao kiểm tra trước. Dùng regex (\b) để tránh
# khớp nhầm chuỗi con (vd "kho" trong "khoảng", "chợ" trong từ khác).
_KEYWORD_PATTERNS: List[Tuple[str, Tuple[str, ...]]] = [
    (
        "karaoke_entertainment",
        (
            r"karaoke",
            r"vũ trường",
            r"vu truong",
            r"quán bar",
            r"(?<!quầy )(?<!cafe )(?<!cà phê )(?<!coffee )(?<!mini )\bbar\b",
            r"\bpub\b",
            r"\bdisco(theque)?\b",
        ),
    ),
    ("fuel_energy", (r"xăng dầu", r"cây xăng", r"khí đốt", r"\blpg\b", r"\bcng\b", r"trạm biến áp", r"nhà máy điện")),
    ("hospital_medical", (r"bệnh viện", r"y tế", r"phòng khám", r"nhà hộ sinh", r"điều dưỡng", r"hospital", r"clinic")),
    ("school", (r"trường học", r"mầm non", r"tiểu học", r"trung học", r"\bschool\b", r"nhà trẻ", r"cơ sở giáo dục", r"đại học", r"cao đẳng")),
    ("assembly", (r"rạp hát", r"rạp chiếu", r"hội trường", r"sự kiện", r"nhà hát", r"cinema")),
    ("market_mall", (r"\bchợ\b", r"trung tâm thương mại", r"siêu thị", r"\bttmm\b", r"\bmarket\b", r"shopping", r"\bmall\b")),
    ("warehouse", (r"nhà kho", r"kho chứa", r"kho hàng", r"kho lạnh", r"giá kệ", r"kệ cao", r"warehouse", r"\bkho\b")),
    ("factory", (r"nhà máy", r"nhà xưởng", r"xưởng sản xuất", r"factory", r"xí nghiệp")),
    ("garage", (r"\bgara\b", r"\bga ra\b", r"garage", r"bãi đỗ xe", r"nhà để xe")),
    ("office_hotel", (r"văn phòng", r"công sở", r"khách sạn", r"nhà nghỉ", r"\bhotel\b", r"\bmotel\b", r"nhà khách")),
    ("mixed_residential", (r"nhà hỗn hợp", r"kết hợp kinh doanh", r"chung cư", r"nhà tập thể", r"nhà phố", r"shophouse")),
    ("private_house", (r"nhà ở riêng lẻ", r"nhà ở dân dụng", r"nhà dân", r"biệt thự", r"nhà ở")),
]

# Từ chỉ vị trí/phủ định: phần văn bản đứng SAU chúng KHÔNG mô tả công năng của
# chính công trình ("tạp hoá đối diện trường học", "gần chợ", "không có kho").
_PROXIMITY = re.compile(
    r"\b(gần|cạnh|đối diện|sát|kế bên|bên cạnh|lân cận|phía trước|phía sau|không phải|không có|không|chưa)\b"
)
_KARAOKE_REGEX = re.compile("|".join(dict(_KEYWORD_PATTERNS)["karaoke_entertainment"]))


def _strip_proximity(text: str) -> str:
    """Giữ phần mô tả công trình, bỏ phần mô tả vùng lân cận / phủ định trong từng mệnh đề."""
    kept: List[str] = []
    for clause in re.split(r"[;\n.]+", text.lower()):
        match = _PROXIMITY.search(clause)
        kept.append(clause[: match.start()] if match else clause)
    return " ; ".join(kept)


def _match_category(text: str) -> Optional[str]:
    for category, patterns in _KEYWORD_PATTERNS:
        if any(re.search(p, text) for p in patterns):
            return category
    return None


def classify_building(project: Dict[str, Any]) -> Tuple[str, str]:
    """Trả về (nhóm công năng, bằng chứng phân loại bằng tiếng Việt).

    Quy tắc (theo thứ tự ưu tiên):
      1. Nhóm karaoke/vũ trường là NÂNG CẤP AN TOÀN (fail-safe): chỉ cần xuất
         hiện ở loại công trình, ở "Chi tiết kinh doanh" HOẶC ở công năng của
         một tầng bất kỳ là xếp vào nhóm này. Thà yêu cầu thẩm duyệt dư còn
         hơn bỏ sót cơ sở nguy cơ cháy cao. Không áp dụng lọc "gần/đối diện"
         cho nhóm này, vì nhầm theo hướng bắt buộc an toàn hơn nhầm theo hướng bỏ sót.
      2. Giá trị chọn trong dropdown -> khớp tuyệt đối.
      3. Loại công trình nhập tự do (OCR/AI/chat) -> quét từ khoá.
      4. Nếu vẫn chưa xác định -> thử "Chi tiết kinh doanh" (đã lọc phần lân cận/phủ định).
      Chi tiết kinh doanh KHÔNG được dùng để đổi nhóm khi loại công trình đã xác
      định (nhà ở có "siêu thị mini" ở tầng trệt vẫn là nhà ở, không phải trung tâm thương mại).
    """
    ptype = unicodedata.normalize("NFC", str(project.get("type") or "")).strip()
    details = str(project.get("commercialDetails") or "").strip()
    floors = int(to_number(project.get("floors")))
    raw_floor_funcs = project.get("floorFunctions") or []
    floor_funcs = [str(x or "") for x in raw_floor_funcs if isinstance(x, (str, int, float))]
    considered = floor_funcs[:floors] if floors > 0 else floor_funcs

    # (1) nâng cấp an toàn cho karaoke
    if _KARAOKE_REGEX.search(_strip_proximity(ptype.lower())):
        return "karaoke_entertainment", f"Loại công trình đã khai báo: “{ptype}”."
    if details and _KARAOKE_REGEX.search(_strip_proximity(details.lower())):
        return "karaoke_entertainment", "Phát hiện công năng karaoke/vũ trường/bar trong mục “Chi tiết kinh doanh”."
    karaoke_floors = [i + 1 for i, fn in enumerate(considered) if _KARAOKE_REGEX.search(_strip_proximity(fn.lower()))]
    if karaoke_floors:
        listed = ", ".join(str(n) for n in karaoke_floors)
        return "karaoke_entertainment", f"Phát hiện công năng karaoke/bar tại tầng {listed} (mục “Công năng từng tầng”)."

    # (2) khớp tuyệt đối dropdown
    exact = _EXACT_TYPE_MAP.get(ptype.lower())
    if exact:
        return exact, f"Loại công trình đã chọn: “{ptype}”."

    # (3) quét từ khoá trên loại công trình nhập tự do
    if ptype:
        category = _match_category(_strip_proximity(ptype))
        if category:
            return category, f"Nhận diện từ loại công trình: “{ptype}”."

    # (4) chỉ khi loại công trình chưa xác định mới tham khảo chi tiết kinh doanh
    if details:
        category = _match_category(_strip_proximity(details))
        if category:
            return category, "Nhận diện từ mục “Chi tiết kinh doanh” (loại công trình chưa xác định)."

    if ptype:
        return "unclassified", f"Loại công trình “{ptype}” chưa khớp nhóm nào trong hệ thống."
    return "unclassified", "Chưa khai báo loại công trình."


# --------------------------------------------------------------------------
# 3. Căn cứ pháp lý có cấu trúc
# --------------------------------------------------------------------------

_MISSING_LABELS = {
    "floors": "số tầng nổi",
    "totalFloorArea": "tổng diện tích sàn",
    "height": "chiều cao PCCC",
    "type": "loại công trình / công năng",
}

STATUS_REQUIRED = "required"
STATUS_NOT_REQUIRED = "not_required"
STATUS_INSUFFICIENT = "insufficient_data"

def category_warning(category: str) -> Optional[str]:
    return None  # Current basis carries the manual-review explanation.


def _build_threshold_rows(info: Dict[str, Any], values: Dict[str, float]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for key, op, limit in info["thresholds"]:
        label, unit = THRESHOLD_LABELS[key]
        actual = values[key]
        if actual <= 0:
            state, actual_text, actual_val = "missing", "Chưa nhập", None
        else:
            met = actual >= limit
            state = "met" if met else "not_met"
            actual_text, actual_val = f"{fmt_number(actual)} {unit}", actual
        rows.append(
            {
                "key": key,
                "label": label,
                "operator": op,
                "limit": limit,
                "unit": unit,
                "limitText": f"≥ {fmt_number(limit)} {unit}",
                "actual": actual_val,
                "actualText": actual_text,
                "state": state,
            }
        )
    return rows


def _row_phrase(row: Dict[str, Any]) -> str:
    sign = "≥" if row["state"] == "met" else "<"
    name = row["label"].lower().replace("pccc", "PCCC")
    return f"{name} {row['actualText']} {sign} {fmt_number(row['limit'])} {row['unit']}"


RULES_VERSION = "v11.3-347-2026-annexIII"
SOURCE_URL = "https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/9/347_2026_nd-cp_08092026_11-signed.pdf"
THRESHOLD_LABELS["volume"] = ("Khối tích", "m³")
_MISSING_LABELS["volume"] = "khối tích"

_APPRAISAL_THRESHOLD_SUMMARIES: Dict[str, str] = {
    "karaoke_entertainment": (
        "Bắt buộc thẩm định thiết kế về PCCC khi cao từ 4 tầng nổi trở lên hoặc tổng diện tích sàn "
        "từ 1.000 m² trở lên (Mục 5, Phụ lục III Nghị định 347/2026/NĐ-CP thay thế Phụ lục III NĐ 105/2025/NĐ-CP)."
    ),
    "warehouse": (
        "Nhà kho chứa hàng hóa hạng nguy hiểm cháy, nổ A, B, C bắt buộc thẩm định thiết kế về PCCC khi "
        "khối tích từ 15.000 m³ trở lên hoặc tổng diện tích sàn từ 2.000 m² trở lên "
        "(Mục 10, Phụ lục III Nghị định 347/2026/NĐ-CP); kho hạng D, E cần rà soát phạm vi riêng."
    ),
    "factory": (
        "Công trình sản xuất công nghiệp khác bắt buộc thẩm định thiết kế về PCCC theo hạng nguy hiểm cháy: "
        "hạng A, B từ 7.000 m³ hoặc 1.000 m²; hạng C từ 15.000 m³ hoặc 2.000 m²; hạng D, E từ 30.000 m³ "
        "hoặc 10.000 m² (Mục 9 điểm d, Phụ lục III Nghị định 347/2026/NĐ-CP)."
    ),
    "mixed_residential": (
        "Nhà chung cư, nhà tập thể (Mục 1) hoặc nhà hỗn hợp (Mục 8) bắt buộc thẩm định thiết kế về PCCC khi "
        "cao từ 7 tầng nổi trở lên hoặc tổng diện tích sàn từ 3.000 m² trở lên (Phụ lục III Nghị định 347/2026/NĐ-CP); "
        "nhà ở riêng lẻ kết hợp sản xuất, kinh doanh cần xác định tỷ lệ phần diện tích sàn kinh doanh và công năng từng phần."
    ),
    "office_hotel": (
        "Trụ sở cơ quan, văn phòng làm việc, khách sạn, cơ sở lưu trú bắt buộc thẩm định thiết kế về PCCC khi "
        "cao từ 7 tầng nổi trở lên hoặc tổng diện tích sàn từ 3.000 m² trở lên (Mục 7, Phụ lục III Nghị định 347/2026/NĐ-CP)."
    ),
    "market_mall": (
        "Chợ, trung tâm thương mại, siêu thị bắt buộc thẩm định thiết kế về PCCC khi tổng diện tích sàn "
        "từ 2.000 m² trở lên (Mục 6, Phụ lục III Nghị định 347/2026/NĐ-CP)."
    ),
    "garage": (
        "Nhà để xe ô tô, xe máy dạng kín bắt buộc thẩm định thiết kế về PCCC khi tổng diện tích sàn "
        "từ 2.000 m² trở lên (Mục 12, Phụ lục III Nghị định 347/2026/NĐ-CP)."
    ),
    "private_house": (
        "Nhà ở riêng lẻ thuần túy không thuộc diện bắt buộc thẩm định thiết kế về PCCC "
        "(trừ trường hợp chuyển đổi công năng kết hợp sản xuất, kinh doanh đạt ngưỡng Phụ lục III Nghị định 347/2026/NĐ-CP)."
    ),
    "school": (
        "Cơ sở giáo dục, trường học đối chiếu ngưỡng thẩm định theo cấp học, số nhóm trẻ/học sinh hoặc khối tích "
        "khối nhà học (Mục 2, Phụ lục III Nghị định 347/2026/NĐ-CP)."
    ),
    "hospital_medical": (
        "Cơ sở khám bệnh, chữa bệnh đối chiếu ngưỡng thẩm định theo loại hình, quy mô giường nội trú hoặc diện tích/tầng "
        "(Mục 3, Phụ lục III Nghị định 347/2026/NĐ-CP)."
    ),
    "assembly": (
        "Nhà hát, rạp chiếu phim, hội trường, trung tâm tổ chức sự kiện đối chiếu ngưỡng theo sức chứa từ 300 chỗ ngồi "
        "hoặc số tầng, tổng diện tích sàn (Mục 4, Phụ lục III Nghị định 347/2026/NĐ-CP)."
    ),
    "fuel_energy": (
        "Cửa hàng xăng dầu, trạm cấp khí đốt LPG và công trình năng lượng đối chiếu theo cấp công trình, sức chứa "
        "hoặc công suất tại Phụ lục III Nghị định 347/2026/NĐ-CP."
    ),
}


def get_appraisal_threshold_summary(category: str) -> str:
    """Single Source of Truth cho ngưỡng thẩm định thiết kế PCCC theo Phụ lục III NĐ 347/2026/NĐ-CP."""
    return _APPRAISAL_THRESHOLD_SUMMARIES.get(
        category,
        "Cần xác định nhóm công năng cụ thể để đối chiếu Phụ lục III Nghị định 347/2026/NĐ-CP "
        "(thay thế Phụ lục III Nghị định 105/2025/NĐ-CP).",
    )


def _obligation_entry(
    status: str,
    label: str,
    appendix: str,
    legal_ref: str,
    summary: str,
) -> Dict[str, Any]:
    return {
        "status": status,
        "label": label,
        "appendix": appendix,
        "legalRef": legal_ref,
        "summary": summary,
    }


def build_statutory_obligations(
    project: Dict[str, Any],
    appraisal_basis: Optional[Dict[str, Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    """Đánh giá đồng bộ 4 nghĩa vụ pháp lý độc lập:
    - designAppraisal: Phụ lục III Nghị định 347/2026/NĐ-CP (thay thế PL III NĐ 105/2025)
    - fireManagement: Phụ lục I Nghị định 105/2025/NĐ-CP (diện quản lý về PCCC)
    - fireHazardFacility: Phụ lục II Nghị định 105/2025/NĐ-CP (cơ sở có nguy hiểm về cháy, nổ)
    - compulsoryInsurance: Phụ lục VII Nghị định 105/2025/NĐ-CP (bảo hiểm cháy, nổ bắt buộc)
    """
    basis = appraisal_basis if appraisal_basis is not None else build_appraisal_basis(project)
    category = str(basis.get("category") or "unclassified")
    design_status = str(basis.get("status") or STATUS_INSUFFICIENT)
    ptype = unicodedata.normalize("NFC", str(project.get("type") or "")).strip().lower()
    grade = str(project.get("hazardClass") or "").strip().upper()
    floors = int(to_number(project.get("floors")))
    floor_area = to_number(project.get("floorArea"))
    total_area = to_number(project.get("totalFloorArea"))
    area = total_area if total_area > 0 else (floor_area * floors if floor_area > 0 and floors > 0 else 0.0)
    volume = to_number(project.get("volume"))
    raw_ratio = project.get("commercialAreaRatio")
    ratio = to_number(raw_ratio) if raw_ratio is not None else 0.0
    comm_area = (area * ratio / 100.0) if (area > 0 and ratio > 0) else 0.0

    is_shophouse = category == "mixed_residential" and (
        "kết hợp" in ptype or "shophouse" in ptype or "nhà ở riêng lẻ" in ptype
    )
    has_scale = floors > 0 or area > 0 or volume > 0

    # 1. Phụ lục III NĐ 347/2026/NĐ-CP — Thẩm định thiết kế về PCCC
    design_entry = _obligation_entry(
        status=design_status,
        label="Thẩm định thiết kế về PCCC",
        appendix="Phụ lục III NĐ 347/2026/NĐ-CP",
        legal_ref="Phụ lục III Nghị định 347/2026/NĐ-CP (thay thế Phụ lục III NĐ 105/2025/NĐ-CP)",
        summary=str(basis.get("summary") or ""),
    )

    # 2. Phụ lục I NĐ 105/2025/NĐ-CP — Cơ sở thuộc diện quản lý về PCCC
    if category == "private_house":
        pl1_status = STATUS_NOT_REQUIRED
        pl1_summary = "Nhà ở riêng lẻ thuần túy không thuộc Danh mục cơ sở diện quản lý về PCCC theo Phụ lục I NĐ 105/2025/NĐ-CP."
    elif category == "warehouse":
        if grade in ("A", "B", "C") and (area >= 200 or volume >= 1000 or not has_scale):
            if has_scale:
                pl1_status = STATUS_REQUIRED
                pl1_summary = (
                    f"Nhà kho hạng {grade} (sàn {fmt_number(area)} m², khối tích "
                    f"{fmt_number(volume) + ' m³' if volume > 0 else 'chưa nhập'}) thuộc diện cơ sở quản lý về PCCC "
                    "theo Phụ lục I NĐ 105/2025/NĐ-CP — bắt buộc lập hồ sơ quản lý và khai báo CSDL PCCC."
                )
            else:
                pl1_status = STATUS_INSUFFICIENT
                pl1_summary = "Cần bổ sung diện tích sàn hoặc khối tích nhà kho để xác định thuộc Phụ lục I NĐ 105/2025/NĐ-CP."
        elif grade in ("D", "E"):
            if area >= 500 or volume >= 2500:
                pl1_status = STATUS_REQUIRED
                pl1_summary = (
                    f"Nhà kho hạng {grade} (sàn {fmt_number(area)} m²) thuộc diện quản lý về PCCC theo Phụ lục I NĐ 105/2025/NĐ-CP."
                )
            elif has_scale:
                pl1_status = STATUS_NOT_REQUIRED
                pl1_summary = f"Nhà kho hạng {grade} quy mô nhỏ dưới ngưỡng Phụ lục I NĐ 105/2025/NĐ-CP."
            else:
                pl1_status = STATUS_INSUFFICIENT
                pl1_summary = "Cần bổ sung diện tích sàn hoặc khối tích để đối chiếu Phụ lục I NĐ 105/2025/NĐ-CP."
        elif area >= 200 or volume >= 1000:
            pl1_status = STATUS_REQUIRED
            pl1_summary = (
                f"Nhà kho có diện tích sàn {fmt_number(area)} m² thuộc diện cơ sở quản lý về PCCC theo Phụ lục I NĐ 105/2025/NĐ-CP."
            )
        else:
            pl1_status = STATUS_INSUFFICIENT
            pl1_summary = "Cần bổ sung hạng nguy hiểm cháy và diện tích sàn nhà kho để đối chiếu Phụ lục I NĐ 105/2025/NĐ-CP."
    elif category == "factory":
        if grade in ("A", "B", "C"):
            pl1_status = STATUS_REQUIRED
            pl1_summary = (
                f"Cơ sở sản xuất công nghiệp hạng {grade} thuộc Mục 21 Phụ lục I NĐ 105/2025/NĐ-CP — "
                "thuộc diện quản lý về PCCC, bắt buộc lập hồ sơ và khai báo CSDL PCCC."
            )
        elif area >= 200 or volume >= 1000:
            pl1_status = STATUS_REQUIRED
            pl1_summary = (
                f"Cơ sở sản xuất công nghiệp (sàn {fmt_number(area)} m²) thuộc diện quản lý về PCCC theo Phụ lục I NĐ 105/2025/NĐ-CP."
            )
        elif has_scale and grade in ("D", "E"):
            pl1_status = STATUS_NOT_REQUIRED
            pl1_summary = f"Cơ sở sản xuất hạng {grade} quy mô nhỏ dưới ngưỡng Phụ lục I NĐ 105/2025/NĐ-CP."
        else:
            pl1_status = STATUS_INSUFFICIENT
            pl1_summary = "Cần bổ sung hạng nguy hiểm cháy và quy mô nhà xưởng để đối chiếu Phụ lục I NĐ 105/2025/NĐ-CP."
    elif category == "karaoke_entertainment":
        pl1_status = STATUS_REQUIRED
        pl1_summary = (
            "Cơ sở kinh doanh dịch vụ karaoke, vũ trường thuộc Mục 8 Phụ lục I NĐ 105/2025/NĐ-CP — "
            "bắt buộc lập hồ sơ quản lý và khai báo CSDL PCCC."
        )
    elif is_shophouse:
        if comm_area >= 50:
            pl1_status = STATUS_REQUIRED
            pl1_summary = (
                f"Nhà ở kết hợp kinh doanh có diện tích phục vụ SXKD ước tính {fmt_number(comm_area)} m² (≥ 50 m²) "
                "thuộc Mục 32 Phụ lục I NĐ 105/2025/NĐ-CP — thuộc diện quản lý về PCCC."
            )
        elif comm_area > 0:
            pl1_status = STATUS_NOT_REQUIRED
            pl1_summary = (
                f"Nhà ở kết hợp kinh doanh có diện tích phục vụ SXKD {fmt_number(comm_area)} m² (< 50 m²) "
                "chưa đạt ngưỡng Mục 32 Phụ lục I NĐ 105/2025/NĐ-CP."
            )
        else:
            pl1_status = STATUS_INSUFFICIENT
            pl1_summary = (
                "Cần khai báo tỷ lệ/diện tích phần kinh doanh để xác định ngưỡng Mục 32 Phụ lục I NĐ 105/2025/NĐ-CP (≥ 50 m² SXKD)."
            )
    elif category in ("mixed_residential", "office_hotel", "market_mall", "garage", "school", "hospital_medical", "assembly", "fuel_energy"):
        if category == "fuel_energy" or design_status == STATUS_REQUIRED or floors >= 2 or area >= 100 or volume >= 1000:
            pl1_status = STATUS_REQUIRED
            pl1_summary = (
                f"Công trình nhóm {basis.get('categoryLabel')} đạt quy mô thuộc diện quản lý về PCCC theo Phụ lục I NĐ 105/2025/NĐ-CP."
            )
        elif has_scale:
            pl1_status = STATUS_NOT_REQUIRED
            pl1_summary = "Quy mô nhỏ dưới ngưỡng danh mục cơ sở quản lý về PCCC tại Phụ lục I NĐ 105/2025/NĐ-CP."
        else:
            pl1_status = STATUS_INSUFFICIENT
            pl1_summary = "Cần bổ sung quy mô tầng/diện tích để đối chiếu Phụ lục I NĐ 105/2025/NĐ-CP."
    else:
        pl1_status = STATUS_INSUFFICIENT
        pl1_summary = "Chưa đủ thông tin công năng/quy mô để xác định diện quản lý theo Phụ lục I NĐ 105/2025/NĐ-CP."

    pl1_entry = _obligation_entry(
        status=pl1_status,
        label="Cơ sở thuộc diện quản lý về PCCC",
        appendix="Phụ lục I NĐ 105/2025/NĐ-CP",
        legal_ref="Phụ lục I Nghị định 105/2025/NĐ-CP",
        summary=pl1_summary,
    )

    # 3. Phụ lục II NĐ 105/2025/NĐ-CP — Cơ sở có nguy hiểm về cháy, nổ (Nhóm 1 & Nhóm 2)
    if category == "private_house":
        pl2_status = STATUS_NOT_REQUIRED
        pl2_summary = "Nhà ở riêng lẻ thuần túy không thuộc Danh mục cơ sở có nguy hiểm về cháy, nổ tại Phụ lục II NĐ 105/2025/NĐ-CP."
    elif category == "warehouse":
        if grade in ("A", "B", "C") and area >= 200:
            nhom = "Nhóm 1 (≥ 2.000 m²)" if area >= 2000 else "Nhóm 2 (từ 200 m² đến dưới 2.000 m²)"
            pl2_status = STATUS_REQUIRED
            pl2_summary = (
                f"Kho chứa hàng hóa hạng {grade} diện tích {fmt_number(area)} m² thuộc Mục 30 Phụ lục II NĐ 105/2025/NĐ-CP "
                f"({nhom}) — là cơ sở có nguy hiểm về cháy, nổ."
            )
        elif grade in ("A", "B", "C") and area > 0:
            pl2_status = STATUS_NOT_REQUIRED
            pl2_summary = (
                f"Kho hạng {grade} diện tích {fmt_number(area)} m² (< 200 m²) dưới ngưỡng Mục 30 Phụ lục II NĐ 105/2025/NĐ-CP."
            )
        elif grade in ("D", "E"):
            if area >= 1000 or volume >= 5000:
                pl2_status = STATUS_REQUIRED
                pl2_summary = (
                    f"Kho hạng {grade} đạt ngưỡng Mục 32 Phụ lục II NĐ 105/2025/NĐ-CP (≥ 1.000 m² hoặc ≥ 5.000 m³) — cơ sở có nguy hiểm về cháy, nổ."
                )
            elif has_scale:
                pl2_status = STATUS_NOT_REQUIRED
                pl2_summary = f"Kho hạng {grade} dưới ngưỡng Mục 32 Phụ lục II NĐ 105/2025/NĐ-CP (< 1.000 m² và < 5.000 m³)."
            else:
                pl2_status = STATUS_INSUFFICIENT
                pl2_summary = "Cần bổ sung diện tích sàn và khối tích kho để đối chiếu Phụ lục II NĐ 105/2025/NĐ-CP."
        else:
            pl2_status = STATUS_INSUFFICIENT
            pl2_summary = "Cần xác định hạng nguy hiểm cháy (A–E) và diện tích sàn để đối chiếu Phụ lục II NĐ 105/2025/NĐ-CP."
    elif category == "factory":
        if grade in ("A", "B", "C"):
            muc = "Mục 27" if grade in ("A", "B") else "Mục 28"
            nhom = (
                "Nhóm 1"
                if (grade in ("A", "B") and (area >= 1000 or volume >= 7000))
                or (grade == "C" and (area >= 2000 or volume >= 15000))
                else "Nhóm 2"
            )
            pl2_status = STATUS_REQUIRED
            pl2_summary = (
                f"Cơ sở sản xuất công nghiệp hạng {grade} thuộc {muc} Phụ lục II NĐ 105/2025/NĐ-CP ({nhom}) — "
                "là cơ sở có nguy hiểm về cháy, nổ."
            )
        elif grade in ("D", "E"):
            if area >= 1000 or volume >= 5000:
                pl2_status = STATUS_REQUIRED
                pl2_summary = (
                    f"Cơ sở sản xuất hạng {grade} đạt ngưỡng Mục 29 Phụ lục II NĐ 105/2025/NĐ-CP (≥ 1.000 m² hoặc ≥ 5.000 m³)."
                )
            elif has_scale:
                pl2_status = STATUS_NOT_REQUIRED
                pl2_summary = f"Cơ sở sản xuất hạng {grade} dưới ngưỡng Mục 29 Phụ lục II NĐ 105/2025/NĐ-CP."
            else:
                pl2_status = STATUS_INSUFFICIENT
                pl2_summary = "Cần bổ sung diện tích sàn và khối tích nhà xưởng để đối chiếu Phụ lục II NĐ 105/2025/NĐ-CP."
        else:
            pl2_status = STATUS_INSUFFICIENT
            pl2_summary = "Cần xác định hạng nguy hiểm cháy (A–E) của nhà xưởng để đối chiếu Phụ lục II NĐ 105/2025/NĐ-CP."
    elif category == "karaoke_entertainment":
        if floors >= 2 or area >= 300:
            nhom = "Nhóm 1 (≥ 4 tầng hoặc ≥ 1.000 m²)" if (floors >= 4 or area >= 1000) else "Nhóm 2 (2–3 tầng hoặc 300–<1.000 m²)"
            pl2_status = STATUS_REQUIRED
            pl2_summary = (
                f"Cơ sở karaoke/vũ trường ({floors} tầng, {fmt_number(area)} m²) thuộc Mục 10 Phụ lục II NĐ 105/2025/NĐ-CP ({nhom}) — "
                "là cơ sở có nguy hiểm về cháy, nổ."
            )
        elif has_scale:
            pl2_status = STATUS_NOT_REQUIRED
            pl2_summary = "Cơ sở karaoke/giải trí dưới ngưỡng Mục 10 Phụ lục II NĐ 105/2025/NĐ-CP (< 2 tầng và < 300 m²)."
        else:
            pl2_status = STATUS_INSUFFICIENT
            pl2_summary = "Cần bổ sung số tầng và tổng diện tích sàn để đối chiếu Mục 10 Phụ lục II NĐ 105/2025/NĐ-CP."
    elif is_shophouse:
        if comm_area >= 200:
            pl2_status = STATUS_REQUIRED
            pl2_summary = (
                f"Nhà ở kết hợp kinh doanh có diện tích phục vụ SXKD {fmt_number(comm_area)} m² (≥ 200 m²) "
                "thuộc Mục 46 Phụ lục II NĐ 105/2025/NĐ-CP (Nhóm 2) — cơ sở có nguy hiểm về cháy, nổ."
            )
        elif comm_area > 0:
            pl2_status = STATUS_NOT_REQUIRED
            pl2_summary = (
                f"Nhà ở kết hợp kinh doanh có diện tích phục vụ SXKD {fmt_number(comm_area)} m² (< 200 m²) "
                "chưa thuộc Danh mục cơ sở có nguy hiểm về cháy, nổ theo Mục 46 Phụ lục II NĐ 105/2025/NĐ-CP."
            )
        else:
            pl2_status = STATUS_INSUFFICIENT
            pl2_summary = (
                "Cần khai báo tỷ lệ/diện tích sàn kinh doanh để xác định ngưỡng Mục 46 Phụ lục II NĐ 105/2025/NĐ-CP (≥ 200 m² SXKD)."
            )
    elif category == "mixed_residential":
        if "chung cư" in ptype or "tập thể" in ptype:
            if floors >= 5 or area >= 1000:
                pl2_status = STATUS_REQUIRED
                pl2_summary = "Nhà chung cư, tập thể đạt ngưỡng Mục 1 Phụ lục II NĐ 105/2025/NĐ-CP (≥ 5 tầng hoặc ≥ 1.000 m²)."
            elif has_scale:
                pl2_status = STATUS_NOT_REQUIRED
                pl2_summary = "Nhà chung cư, tập thể dưới ngưỡng Mục 1 Phụ lục II NĐ 105/2025/NĐ-CP (< 5 tầng và < 1.000 m²)."
            else:
                pl2_status = STATUS_INSUFFICIENT
                pl2_summary = "Cần bổ sung số tầng và diện tích sàn để đối chiếu Mục 1 Phụ lục II NĐ 105/2025/NĐ-CP."
        else:
            if floors >= 3 or area >= 500:
                pl2_status = STATUS_REQUIRED
                pl2_summary = "Nhà hỗn hợp đạt ngưỡng Mục 22 Phụ lục II NĐ 105/2025/NĐ-CP (≥ 3 tầng hoặc ≥ 500 m²)."
            elif has_scale:
                pl2_status = STATUS_NOT_REQUIRED
                pl2_summary = "Nhà hỗn hợp dưới ngưỡng Mục 22 Phụ lục II NĐ 105/2025/NĐ-CP (< 3 tầng và < 500 m²)."
            else:
                pl2_status = STATUS_INSUFFICIENT
                pl2_summary = "Cần bổ sung số tầng và diện tích sàn để đối chiếu Mục 22 Phụ lục II NĐ 105/2025/NĐ-CP."
    elif category == "market_mall":
        if area >= 300:
            pl2_status = STATUS_REQUIRED
            pl2_summary = f"Chợ/TTTM/siêu thị diện tích {fmt_number(area)} m² (≥ 300 m²) thuộc Mục 13 Phụ lục II NĐ 105/2025/NĐ-CP."
        elif has_scale:
            pl2_status = STATUS_NOT_REQUIRED
            pl2_summary = f"Chợ/TTTM/siêu thị diện tích {fmt_number(area)} m² (< 300 m²) dưới ngưỡng Mục 13 Phụ lục II NĐ 105/2025/NĐ-CP."
        else:
            pl2_status = STATUS_INSUFFICIENT
            pl2_summary = "Cần bổ sung tổng diện tích sàn để đối chiếu Mục 13 Phụ lục II NĐ 105/2025/NĐ-CP."
    elif category == "office_hotel":
        if floors >= 3 or area >= 500:
            pl2_status = STATUS_REQUIRED
            pl2_summary = "Văn phòng/khách sạn đạt ngưỡng Phụ lục II NĐ 105/2025/NĐ-CP (≥ 3 tầng hoặc ≥ 500 m²)."
        elif has_scale:
            pl2_status = STATUS_NOT_REQUIRED
            pl2_summary = "Văn phòng/khách sạn dưới ngưỡng Phụ lục II NĐ 105/2025/NĐ-CP (< 3 tầng và < 500 m²)."
        else:
            pl2_status = STATUS_INSUFFICIENT
            pl2_summary = "Cần bổ sung số tầng và tổng diện tích sàn để đối chiếu Phụ lục II NĐ 105/2025/NĐ-CP."
    elif category == "garage":
        if area >= 500:
            pl2_status = STATUS_REQUIRED
            pl2_summary = f"Nhà để xe diện tích {fmt_number(area)} m² (≥ 500 m²) thuộc Mục 33 Phụ lục II NĐ 105/2025/NĐ-CP."
        elif has_scale:
            pl2_status = STATUS_NOT_REQUIRED
            pl2_summary = f"Nhà để xe diện tích {fmt_number(area)} m² (< 500 m²) dưới ngưỡng Mục 33 Phụ lục II NĐ 105/2025/NĐ-CP."
        else:
            pl2_status = STATUS_INSUFFICIENT
            pl2_summary = "Cần bổ sung diện tích sàn nhà để xe để đối chiếu Mục 33 Phụ lục II NĐ 105/2025/NĐ-CP."
    elif category == "fuel_energy":
        pl2_status = STATUS_REQUIRED
        pl2_summary = "Cửa hàng xăng dầu / cơ sở khí đốt thuộc Mục 18 Phụ lục II NĐ 105/2025/NĐ-CP (Nhóm 1)."
    elif category in ("school", "hospital_medical", "assembly"):
        if design_status == STATUS_REQUIRED or floors >= 3 or area >= 500:
            pl2_status = STATUS_REQUIRED
            pl2_summary = f"Cơ sở nhóm {basis.get('categoryLabel')} thuộc diện rà soát/áp dụng Phụ lục II NĐ 105/2025/NĐ-CP."
        else:
            pl2_status = STATUS_INSUFFICIENT
            pl2_summary = f"Cần đối chiếu quy mô đặc thù của {basis.get('categoryLabel')} theo Phụ lục II NĐ 105/2025/NĐ-CP."
    else:
        pl2_status = STATUS_INSUFFICIENT
        pl2_summary = "Chưa đủ thông tin công năng/quy mô để đối chiếu Phụ lục II NĐ 105/2025/NĐ-CP."

    pl2_entry = _obligation_entry(
        status=pl2_status,
        label="Cơ sở có nguy hiểm về cháy, nổ",
        appendix="Phụ lục II NĐ 105/2025/NĐ-CP",
        legal_ref="Phụ lục II Nghị định 105/2025/NĐ-CP",
        summary=pl2_summary,
    )

    # 4. Phụ lục VII NĐ 105/2025/NĐ-CP — Bảo hiểm cháy, nổ bắt buộc
    if pl2_status == STATUS_REQUIRED:
        pl7_status = STATUS_REQUIRED
        pl7_summary = (
            f"Cơ sở thuộc Danh mục phải mua bảo hiểm cháy, nổ bắt buộc theo Phụ lục VII NĐ 105/2025/NĐ-CP "
            f"(tương ứng phân loại cơ sở có nguy hiểm về cháy, nổ tại Phụ lục II)."
        )
    elif pl2_status == STATUS_NOT_REQUIRED:
        pl7_status = STATUS_NOT_REQUIRED
        pl7_summary = (
            "Công trình không thuộc Danh mục phải mua bảo hiểm cháy, nổ bắt buộc theo Phụ lục VII NĐ 105/2025/NĐ-CP "
            "(khuyến khích chủ sở hữu tham gia tự nguyện)."
        )
    else:
        pl7_status = STATUS_INSUFFICIENT
        pl7_summary = (
            "Chưa đủ căn cứ kết luận nghĩa vụ mua bảo hiểm cháy, nổ bắt buộc theo Phụ lục VII NĐ 105/2025/NĐ-CP — "
            "cần bổ sung đầy đủ thông số quy mô/hạng cháy."
        )

    pl7_entry = _obligation_entry(
        status=pl7_status,
        label="Bảo hiểm cháy, nổ bắt buộc",
        appendix="Phụ lục VII NĐ 105/2025/NĐ-CP",
        legal_ref="Phụ lục VII Nghị định 105/2025/NĐ-CP",
        summary=pl7_summary,
    )

    return {
        "designAppraisal": design_entry,
        "fireManagement": pl1_entry,
        "fireHazardFacility": pl2_entry,
        "compulsoryInsurance": pl7_entry,
    }


def build_appraisal_basis(project: Dict[str, Any]) -> Dict[str, Any]:
    """Verified Annex III replaced by ND347/2026 effective 15 September 2026.
    Scale screening only. Unknown subtype, hazard or scope never gets a fallback.
    """
    category, evidence = classify_building(project)
    label = CATEGORY_INFO[category]["label"]
    ptype = unicodedata.normalize("NFC", str(project.get("type") or "")).strip().lower()
    grade = str(project.get("hazardClass") or "")
    subtype = project.get("industrialSubtype") or ""
    limits, clause, needed = (), "", []
    if category == "factory":
        if subtype != "other":
            needed = ["industrialSpecialRule"] if subtype == "special" else ["industrialSubtype"] + (["hazardClass"] if not grade else [])
        elif grade not in {"A", "B", "C", "D", "E"}:
            needed = ["hazardClass"]
        else:
            volume, area = (7000, 1000) if grade in {"A", "B"} else (15000, 2000) if grade == "C" else (30000, 10000)
            limits, clause = (("volume", ">=", volume), ("totalFloorArea", ">=", area)), "mục 9 điểm d"
    elif category == "warehouse":
        if grade in {"A", "B", "C"}:
            limits, clause = (("volume", ">=", 15000), ("totalFloorArea", ">=", 2000)), "mục 10"
        else:
            needed = ["hazardClass"] if not grade else ["warehouseScope"]
    elif category == "karaoke_entertainment" and re.search(r"karaoke|vũ trường|vu truong", ptype):
        limits, clause = (("floors", ">=", 4), ("totalFloorArea", ">=", 1000)), "mục 5"
    elif category == "mixed_residential" and ptype in {"nhà hỗn hợp", "công trình hỗn hợp", "công trình đa năng"}:
        limits, clause = GENERAL_THRESHOLDS, "mục 8"
    elif category == "mixed_residential" and ptype in {"nhà chung cư", "chung cư", "nhà tập thể", "nhà ở tập thể", "nhà chung cư, tập thể"}:
        limits, clause = GENERAL_THRESHOLDS, "mục 1"
    elif category == "office_hotel":
        limits, clause = GENERAL_THRESHOLDS, "mục 7"
    elif category == "garage" and "kín" in ptype:
        limits, clause = (("totalFloorArea", ">=", 2000),), "mục 12"
    elif category == "market_mall" and re.search(r"chợ|trung tâm thương mại|siêu thị", ptype):
        limits, clause = (("totalFloorArea", ">=", 2000),), "mục 6"
    if not clause and not needed:
        needed = {
            "mixed_residential": ["mixedUseParts"],
            "private_house": ["privateHouseScope"],
            "school": ["schoolScope"],
            "assembly": ["assemblyScope"],
            "garage": ["garageScope"],
            "hospital_medical": ["medicalScope"],
            "fuel_energy": ["fuelScope"],
            "karaoke_entertainment": ["entertainmentScope"],
            "market_mall": ["marketScope"],
        }.get(category, ["unclassifiedType"] if ptype else ["type"])
    values = {k: to_number(project.get(k)) for k in ("floors", "totalFloorArea", "volume")}
    values["height"] = effective_height(project)
    thresholds = _build_threshold_rows({"thresholds": limits}, values)
    met = [row for row in thresholds if row["state"] == "met"]
    missing = [row["key"] for row in thresholds if row["state"] == "missing"]
    source = "statutory" if clause else "manual_review"
    display_missing = {
        "type": "loại công trình / công năng",
        "industrialSubtype": "phân loại sản xuất công nghiệp khác hay chuyên ngành",
        "hazardClass": "hạng nguy hiểm cháy/nổ",
        "mixedUseParts": "tỷ lệ diện tích sàn kinh doanh và công năng các phần của nhà ở kết hợp kinh doanh / nhà hỗn hợp",
        "industrialSpecialRule": "quy định áp dụng cho loại công nghiệp chuyên ngành đã khai báo",
        "warehouseScope": "phạm vi quy định áp dụng cho kho hạng D/E",
        "privateHouseScope": "xác nhận nhà ở riêng lẻ thuần túy hay có chuyển đổi công năng sản xuất, kinh doanh",
        "schoolScope": "cấp học, số nhóm trẻ/học sinh hoặc khối tích khối nhà học theo mục 2 Phụ lục III",
        "assemblyScope": "sức chứa số chỗ ngồi khán phòng (từ 300 chỗ) hoặc quy mô theo mục 4 Phụ lục III",
        "garageScope": "xác nhận nhà để xe ô tô dạng kín hay hở theo mục 12 Phụ lục III",
        "medicalScope": "loại hình cơ sở khám chữa bệnh, số giường nội trú hoặc quy mô theo mục 3 Phụ lục III",
        "fuelScope": "cấp cửa hàng xăng dầu, trạm cấp khí đốt LPG hoặc công suất theo Phụ lục III",
        "entertainmentScope": "loại hình dịch vụ giải trí (karaoke, vũ trường hay quán bar/pub) theo mục 5 Phụ lục III",
        "marketScope": "phân hạng chợ, siêu thị hoặc trung tâm thương mại theo mục 6 Phụ lục III",
        "unclassifiedType": "xác nhận nhóm công năng tương ứng trong Phụ lục III Nghị định 347/2026/NĐ-CP",
    }
    legal = (f"Sàng lọc quy mô theo {clause}, Phụ lục III kèm Nghị định 347/2026/NĐ-CP thay thế Phụ lục III của Nghị định 105/2025/NĐ-CP, hiệu lực 15/9/2026. "
             "Phải xác nhận loại dự án, giai đoạn, điều kiện áp dụng và thẩm quyền theo Điều 6, Điều 9 đã sửa đổi; không phải chứng nhận tuân thủ.") if clause else "Chưa áp dụng ngưỡng pháp định cho phân loại này; không dùng ngưỡng nhà hỗn hợp để thay thế."
    if not clause:
        status = STATUS_INSUFFICIENT
        missing = needed or ["type"]
        summary = f"Không tìm thấy quy định phù hợp đã xác minh và đủ điều kiện áp dụng cho nhóm {label}. Cần bổ sung hoặc xác nhận: {', '.join(display_missing.get(k, _MISSING_LABELS.get(k, k)) for k in missing)}; rà soát thủ công, chưa kết luận thuộc hoặc không thuộc diện thẩm định."
    else:
        status = STATUS_REQUIRED if met else STATUS_INSUFFICIENT if missing else STATUS_NOT_REQUIRED
        if category == "mixed_residential" and clause == "mục 8" and not met:
            status = STATUS_INSUFFICIENT
            missing.append("mixedUseParts")
        if status == STATUS_REQUIRED:
            summary = f"THUỘC NGƯỠNG DANH MỤC thẩm định: {'; '.join(_row_phrase(row) for row in met)}."
        elif status == STATUS_NOT_REQUIRED:
            summary = f"CHƯA ĐẠT NGƯỠNG tại {clause}: {'; '.join(_row_phrase(row) for row in thresholds)}. Không phải miễn mọi thủ tục PCCC."
        else:
            summary = f"CHƯA ĐỦ THÔNG SỐ để kết luận: {', '.join(_MISSING_LABELS.get(k, display_missing.get(k, k)) for k in missing)}."
    vol_display = f"{fmt_number(values['volume'])} m³ khối tích" if values["volume"] > 0 else "chưa nhập khối tích"
    basis_result: Dict[str, Any] = {
        "minFireRatingText": "Chưa đủ căn cứ xác định bậc chịu lửa tối thiểu",
        "status": status, "category": category, "categoryLabel": label, "categoryEvidence": evidence,
        "ruleMode": "threshold" if clause else "manual_review", "thresholdSource": source,
        "legalText": legal, "thresholds": thresholds, "triggeredBy": [r["key"] for r in met],
        "missingFields": missing, "summary": summary, "conclusion": summary + " " + legal,
        "actualScale": f"{fmt_number(values['floors'])} tầng nổi, {fmt_number(values['totalFloorArea'])} m² sàn, {vol_display}; hạng {grade or 'chưa xác định'}",
        "rulesVersion": RULES_VERSION, "sourceUrl": SOURCE_URL if clause else "",
    }
    basis_result["statutoryObligations"] = build_statutory_obligations(project, basis_result)
    return basis_result
