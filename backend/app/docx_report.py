"""Word (.docx) compliance report generator.

Direct port of src/report_generator.ts (generatePcccReport), using
python-docx as the exact functional counterpart of the `docx` npm package.
Colors, fonts, sizes and section order are preserved 1:1.
"""
import io
from datetime import date
from typing import Any, Dict, List, Optional, Set

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Inches, Mm, Pt, RGBColor

FONT = "Times New Roman"
A4_WIDTH_MM = 210.0
A4_HEIGHT_MM = 297.0
MARGIN_TOP_MM = 20.0
MARGIN_BOTTOM_MM = 20.0
MARGIN_LEFT_MM = 25.0
MARGIN_RIGHT_MM = 15.0
PAGE_WIDTH_IN = (A4_WIDTH_MM - MARGIN_LEFT_MM - MARGIN_RIGHT_MM) / 25.4  # ~6.69 in usable width on A4

_GOODS_TYPE_LABELS: Dict[str, str] = {
    "grain_agri": "Lúa gạo / nông sản đóng bao",
    "combustible": "Hàng hóa, vật tư dễ cháy",
    "non_combustible": "Hàng hóa không cháy",
}

_INDUSTRIAL_SUBTYPE_LABELS: Dict[str, str] = {
    "other": "Sản xuất công nghiệp khác",
    "special": "Sản xuất công nghiệp chuyên ngành",
}

_OBLIGATION_ORDER = (
    ("designAppraisal", "Thẩm định thiết kế PCCC (Phụ lục III NĐ 347/2026/NĐ-CP)"),
    ("fireManagement", "Diện quản lý về PCCC (Phụ lục I NĐ 105/2025/NĐ-CP)"),
    ("fireHazardFacility", "Cơ sở có nguy hiểm về cháy, nổ (Phụ lục II NĐ 105/2025/NĐ-CP)"),
    ("compulsoryInsurance", "Bảo hiểm cháy, nổ bắt buộc (Phụ lục VII NĐ 105/2025/NĐ-CP)"),
)

_OBLIGATION_STATUS_LABELS: Dict[str, str] = {
    "required": "Thuộc diện bắt buộc",
    "not_required": "Không thuộc diện / Dưới ngưỡng",
    "insufficient_data": "Cần bổ sung dữ liệu / xác minh",
}


def status_hex_color(result: str) -> str:
    """Consistent color mapping across Word and PDF reports for all checklist statuses."""
    r = (result or "").strip()
    if r in ("Đạt", "Không bắt buộc", "Dưới ngưỡng danh mục"):
        return "385723"
    if r in ("Không đạt", "Thuộc diện thẩm định", "Bắt buộc trang bị", "Bắt buộc thực hiện"):
        return "C00000"
    if r in ("Cần bổ sung hồ sơ", "Khuyến nghị mạnh", "Khuyến nghị", "Cần đo đạc", "Cần xem xét"):
        return "C05621"
    if r == "Lưu ý vận hành":
        return "1F4E79"
    return "1F2937"


def _ref_sort_key(ref: str) -> tuple:
    low = ref.lower()
    if "347/2026" in low:
        return (0, low)
    if "105/2025" in low:
        return (1, low)
    if "qcvn" in low:
        return (2, low)
    if "tcvn" in low:
        return (3, low)
    if "nguồn" in low or "http" in low:
        return (5, low)
    return (4, low)


def _normalize_ref_key(text: str) -> str:
    low = " ".join(text.lower().split())
    low = low.replace("nđ ", "nghị định ").replace("nđ-", "nghị định ")
    return low.rstrip(".")


def collect_applied_legal_references(
    checklist: List[Dict[str, Any]],
    conclusions: Dict[str, Any],
) -> List[str]:
    """Extract, deduplicate, and sort all applied legal references from appraisalBasis & checklist."""
    raw_refs: List[str] = []
    basis: Dict[str, Any] = conclusions.get("appraisalBasis") or {}

    obligations = basis.get("statutoryObligations")
    if isinstance(obligations, dict):
        for key, _ in _OBLIGATION_ORDER:
            entry = obligations.get(key)
            if isinstance(entry, dict):
                chosen = str(entry.get("legalRef") or entry.get("appendix") or "").strip()
                if chosen:
                    raw_refs.append(chosen)

    for item in checklist or []:
        ref = str(item.get("reference") or "").strip()
        if ref:
            raw_refs.append(ref)

    source_url = str(basis.get("sourceUrl") or "").strip()
    if source_url:
        raw_refs.append(f"Nguồn văn bản công báo: {source_url}")

    seen: Set[str] = set()
    cleaned: List[str] = []
    for raw in raw_refs:
        for part in raw.split(";"):
            text = part.strip().rstrip(".")
            low = text.lower()
            if not text or "chưa tìm thấy" in low or "chưa xác minh" in low:
                continue
            norm_key = _normalize_ref_key(text)
            if norm_key not in seen:
                seen.add(norm_key)
                cleaned.append(text)

    if not cleaned:
        legal_text = str(basis.get("legalText") or "").strip()
        if legal_text and "chưa áp dụng" not in legal_text.lower():
            cleaned.append(legal_text)

    cleaned.sort(key=_ref_sort_key)
    return cleaned


def format_goods_type(val: Optional[str]) -> str:
    if not val:
        return "Chưa cập nhật"
    return _GOODS_TYPE_LABELS.get(str(val).strip(), str(val).strip())


def format_industrial_subtype(val: Optional[str]) -> str:
    if not val:
        return "Chưa cập nhật"
    return _INDUSTRIAL_SUBTYPE_LABELS.get(str(val).strip(), str(val).strip())

# docx.js "size" values are in half-points; python-docx Pt() takes whole points.
def _pt(js_size: int) -> Pt:
    return Pt(js_size / 2)


def _set_cell_shading(cell, hex_color: str) -> None:
    shd = cell._tc.get_or_add_tcPr()
    shd_el = shd.makeelement(qn("w:shd"), {qn("w:fill"): hex_color})
    shd.append(shd_el)


def _run(paragraph, text: str, *, bold=False, italic=False, size=22, color=None, font=FONT):
    run = paragraph.add_run(text)
    run.bold = bold
    run.italic = italic
    run.font.size = _pt(size)
    run.font.name = font
    run.font.element.rPr.rFonts.set(qn("w:eastAsia"), font)
    if color:
        run.font.color.rgb = RGBColor.from_string(color)
    return run


def _add_paragraph(doc, text="", *, align=None, bold=False, italic=False, size=22, color=None,
                    space_after=None, bullet=False):
    p = doc.add_paragraph()
    if align is not None:
        p.alignment = align
    if space_after is not None:
        p.paragraph_format.space_after = Pt(space_after / 20)
    if bullet:
        p.style = "List Bullet"
    if text:
        _run(p, text, bold=bold, italic=italic, size=size, color=color)
    return p


def _input_row(table, label: str, val: Any) -> None:
    row = table.add_row()
    c0, c1 = row.cells
    _run(c0.paragraphs[0], label, bold=True, size=18)
    _run(c1.paragraphs[0], str(val), size=18)


def _set_col_widths(table, weights: List[float]) -> None:
    total = sum(weights)
    table.autofit = False
    for row in table.rows:
        for idx, cell in enumerate(row.cells):
            cell.width = Inches(PAGE_WIDTH_IN * weights[idx] / total)


def generate_pccc_report(
    project: Dict[str, Any],
    checklist: List[Dict[str, Any]],
    conclusions: Dict[str, Any],
) -> bytes:
    is_no_appraisal = not conclusions.get("isAppraisalRequired")

    doc = Document()
    for section in doc.sections:
        section.page_width = Mm(A4_WIDTH_MM)
        section.page_height = Mm(A4_HEIGHT_MM)
        section.top_margin = Mm(MARGIN_TOP_MM)
        section.bottom_margin = Mm(MARGIN_BOTTOM_MM)
        section.left_margin = Mm(MARGIN_LEFT_MM)
        section.right_margin = Mm(MARGIN_RIGHT_MM)

    # ---- Header ----
    _add_paragraph(doc, "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", align=WD_ALIGN_PARAGRAPH.CENTER, bold=True, size=24)
    _add_paragraph(doc, "Độc lập – Tự do – Hạnh phúc", align=WD_ALIGN_PARAGRAPH.CENTER, bold=True, size=22)
    _add_paragraph(doc, "─────────────────────────────", align=WD_ALIGN_PARAGRAPH.CENTER, bold=True, size=18, space_after=240)
    _add_paragraph(doc, "BẢNG TƯ VẤN AN TOÀN PHÒNG CHÁY CHỮA CHÁY", align=WD_ALIGN_PARAGRAPH.CENTER, bold=True, size=32, color="C00000")

    name = project.get("name", "")
    floors = project.get("floors", 0)
    total_floor_area = project.get("totalFloorArea", 0)
    _add_paragraph(
        doc,
        f"{str(name).upper()} – {floors} TẦNG – {total_floor_area}m² SÀN",
        align=WD_ALIGN_PARAGRAPH.CENTER, bold=True, size=26, space_after=300,
    )

    today = date.today()
    _add_paragraph(
        doc,
        f"Ngày lập: ngày {today.day} tháng {today.month} năm {today.year}",
        align=WD_ALIGN_PARAGRAPH.CENTER, italic=True, size=22, space_after=400,
    )

    # ---- I. Input Data ----
    _add_paragraph(doc, "I. THÔNG TIN CÔNG TRÌNH ĐẦU VÀO", bold=True, size=24, color="1F4E79", space_after=120)

    input_table = doc.add_table(rows=1, cols=2)
    input_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = input_table.rows[0].cells
    _set_cell_shading(hdr[0], "1F4E79")
    _set_cell_shading(hdr[1], "1F4E79")
    _run(hdr[0].paragraphs[0], "THÔNG SỐ", bold=True, size=20, color="FFFFFF")
    _run(hdr[1].paragraphs[0], "GIÁ TRỊ / MÔ TẢ CHI TIẾT", bold=True, size=20, color="FFFFFF")

    _input_row(input_table, "Tên công trình", project.get("name", ""))
    _input_row(input_table, "Chủ đầu tư", project.get("investor") or "Chưa cập nhật")
    _input_row(input_table, "Địa điểm xây dựng", project.get("location") or "Chưa cập nhật")
    _input_row(
        input_table,
        "Đơn vị thiết kế / Giai đoạn",
        f"{project.get('designer') or 'Chưa cập nhật'} / {project.get('stage') or 'Chưa cập nhật'}",
    )
    _input_row(input_table, "Loại công trình & Công năng", project.get("type", ""))
    # FIX B21 (Bao_Cao_QA_Lan_3.md — Thấp): trước đây khi length/width = 0
    # (chưa nhập) vẫn in "0.0m (dài) × 0.0m (rộng)" như thể đã có số liệu
    # thật — trên văn bản có mục ký xác nhận tư vấn, việc này dễ gây hiểu
    # nhầm là đã đo đạc. Đổi thành "Chưa cập nhật" khi cả 2 giá trị đều 0.
    _length, _width = project.get("length") or 0, project.get("width") or 0
    _dimensions_text = f"{_length}m (dài) × {_width}m (rộng)" if (_length or _width) else "Chưa cập nhật"
    _input_row(input_table, "Kích thước hình học", _dimensions_text)
    _floor_area_val = project.get("floorArea") or 0
    _input_row(input_table, "Diện tích xây dựng tầng 1", f"{_floor_area_val} m²" if _floor_area_val else "Chưa cập nhật")
    if total_floor_area:
        if floors and _floor_area_val:
            _total_area_text = f"~{total_floor_area} m² ({floors} tầng nổi × {_floor_area_val} m²)"
        else:
            _total_area_text = f"{total_floor_area} m²"
    else:
        _total_area_text = "Chưa cập nhật"
    _input_row(input_table, "Tổng diện tích sàn", _total_area_text)
    _volume_val = project.get("volume") or 0
    _input_row(input_table, "Khối tích công trình", f"{_volume_val} m³" if _volume_val else "Chưa cập nhật")
    _input_row(input_table, "Quy mô tầng", f"{floors} tầng nổi, {project.get('basements', 0)} tầng hầm")
    _input_row(input_table, "Chiều cao công trình (H)", f"{project.get('height', 0)} m" if project.get("height") else "Chưa cập nhật")
    _pccc_h_val = project.get("pcccHeight")
    _input_row(input_table, "Chiều cao PCCC", f"{_pccc_h_val} m" if _pccc_h_val else ("0 m (nhà 1 tầng)" if floors == 1 and not project.get("basements") else "Chưa cập nhật"))
    _input_row(input_table, "Bậc chịu lửa dự kiến", project.get("fireRating") or "Chưa chọn")
    _input_row(input_table, "Hạng nguy hiểm cháy, nổ", project.get("hazardClass") or "Chưa cập nhật")
    if project.get("industrialSubtype"):
        _input_row(input_table, "Phân loại công nghiệp", format_industrial_subtype(project.get("industrialSubtype")))
    if project.get("warehouseGoodsType"):
        _input_row(input_table, "Loại hàng hóa lưu trữ", format_goods_type(project.get("warehouseGoodsType")))
    if project.get("storageRackHeight") is not None and project.get("storageRackHeight") != "":
        _rack_h = project.get("storageRackHeight")
        _input_row(input_table, "Chiều cao xếp giá đỡ / kệ hàng", f"{_rack_h} m" if _rack_h else "Không xếp kệ cao (0 m)")
    if project.get("commercialAreaRatio") is not None and project.get("commercialAreaRatio") != "":
        _input_row(input_table, "Tỷ lệ diện tích sàn kinh doanh", f"{project.get('commercialAreaRatio')}%")
    # FIX B21: trước đây fallback "Tầng 1 kinh doanh thương mại dịch vụ" —
    # một câu MÔ TẢ CỤ THỂ tự bịa ra khi người dùng để trống, khác hẳn cách
    # các trường khác đều fallback trung thực về "Chưa cập nhật". Đồng bộ lại.
    _input_row(
        input_table,
        "Chi tiết phần kinh doanh",
        project.get("commercialDetails") or "Chưa cập nhật",
    )
    _set_col_widths(input_table, [35, 65])

    if project.get("components"):
        _add_paragraph(doc, "DANH SÁCH HẠNG MỤC ĐỘC LẬP — KHÔNG GỘP QUY MÔ", bold=True, size=22)
        for c in project["components"]:
            _add_paragraph(doc, f"{c['name']} — {c.get('type') or 'Chưa rõ công năng'}; {c.get('floors') or '?'} tầng; cao {c.get('height') or '?'} m; tổng sàn {c.get('totalFloorArea') or '?'} m²; khối tích {c.get('volume') or '?'} m³; hạng {c.get('hazardClass') or '?'}; bậc chịu lửa {c.get('fireRating') or '?'}. Nguồn: {c.get('sourceText') or 'Nhập tay'}", size=20)

    # ---- II. Conclusion ----
    _add_paragraph(doc, "II. KẾT QUẢ RÀ SOÁT QUY ĐỊNH PCCC", bold=True, size=24, color="1F4E79", space_after=120)

    # FIX ("lý do sai" theo ảnh chụp): tiêu đề theo 3 trạng thái thật thay vì
    # nhị phân — hồ sơ chưa đủ thông số không được in "KHÔNG THUỘC DIỆN".
    verdict_status = conclusions.get("status") or ("not_required" if is_no_appraisal else "required")
    if verdict_status == "insufficient_data":
        status_text = "⚠ CẦN BỔ SUNG DỮ LIỆU / XÁC NHẬN PHÂN LOẠI PCCC"
        status_color = "B45F06"
    elif verdict_status == "not_required":
        status_text = "✓ DƯỚI NGƯỠNG DANH MỤC ĐÃ XÉT; CẦN XÁC NHẬN PHẠM VI"
        status_color = "385723"
    else:
        status_text = "✗ THUỘC DIỆN THẨM ĐỊNH THIẾT KẾ VỀ PCCC THEO NGƯỠNG QUY MÔ"
        status_color = "C00000"
    _add_paragraph(doc, status_text, bold=True, size=24, color=status_color)

    p = doc.add_paragraph()
    _run(p, "Lý do / Giải trình: ", bold=True, size=22)
    _run(p, conclusions.get("reason", ""), size=22)
    if conclusions.get("basisText"):
        p2 = doc.add_paragraph()
        _run(p2, "Quy định đã đối chiếu / tình trạng căn cứ: ", bold=True, size=22)
        _run(p2, conclusions["basisText"], size=22)

    obligations = (conclusions.get("appraisalBasis") or {}).get("statutoryObligations")
    if isinstance(obligations, dict) and obligations:
        _add_paragraph(
            doc,
            "Tổng hợp 4 nghĩa vụ pháp lý PCCC độc lập (NĐ 347/2026/NĐ-CP & NĐ 105/2025/NĐ-CP):",
            bold=True, size=22, color="1F4E79", space_after=80,
        )
        for key, default_label in _OBLIGATION_ORDER:
            entry = obligations.get(key)
            if not entry:
                continue
            if isinstance(entry, dict):
                raw_st = str(entry.get("status") or ("required" if entry.get("required") else "not_required"))
                st_label = _OBLIGATION_STATUS_LABELS.get(raw_st, raw_st)
                appendix = str(entry.get("appendix") or entry.get("legalRef") or "").strip()
                summary_txt = str(entry.get("summary") or entry.get("reason") or "").strip()
                title_txt = str(entry.get("label") or default_label).strip()
                if appendix and appendix.lower() not in title_txt.lower():
                    title_txt = f"{title_txt} ({appendix})"
            else:
                st_label = _OBLIGATION_STATUS_LABELS.get(str(entry), str(entry))
                title_txt = default_label
                summary_txt = ""
            op = _add_paragraph(doc, bullet=True, space_after=60)
            _run(op, f"{title_txt}: ", bold=True, size=20)
            ob_color = "C00000" if st_label == "Thuộc diện bắt buộc" else ("385723" if "Không thuộc diện" in st_label else "C05621")
            _run(op, f"[{st_label}]", bold=True, size=20, color=ob_color)
            if summary_txt:
                _run(op, f" — {summary_txt}", size=20)

    warnings = conclusions.get("warnings") or []
    if warnings:
        _add_paragraph(doc, "⚠ CẢNH BÁO / LƯU Ý BẤT THƯỜNG TRONG HỒ SƠ:", bold=True, color="C00000", size=22)
        for warn in warnings:
            _add_paragraph(doc, warn, size=22, bullet=True)

    # ---- III. Checklist Table ----
    _add_paragraph(doc, "III. CHECKLIST TỔNG HỢP KIỂM TRA RÀ SOÁT CHI TIẾT", bold=True, size=24, color="1F4E79", space_after=120)

    headers = ["STT", "HẠNG MỤC KIỂM TRA", "YÊU CẦU QUY CHUẨN", "KẾT LUẬN CHI TIẾT", "ĐÁNH GIÁ"]
    weights = [6, 22, 30, 27, 15]

    checklist_table = doc.add_table(rows=1, cols=5)
    checklist_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr_cells = checklist_table.rows[0].cells
    for i, h in enumerate(headers):
        _set_cell_shading(hdr_cells[i], "1F4E79")
        _run(hdr_cells[i].paragraphs[0], h, bold=True, color="FFFFFF", size=18)

    for item in checklist:
        result = str(item.get("result", ""))
        status_color = status_hex_color(result)

        row = checklist_table.add_row()
        cells = row.cells
        _run(cells[0].paragraphs[0], str(item.get("stt", "")), size=18)

        _run(cells[1].paragraphs[0], item.get("criteria", ""), bold=True, size=18)
        ref_p = cells[1].add_paragraph()
        _run(ref_p, f"({item.get('reference', '')})", italic=True, size=16, color="595959")

        _run(cells[2].paragraphs[0], item.get("requirement", ""), size=18)
        _run(cells[3].paragraphs[0], item.get("note", ""), size=18)

        cells[4].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        _run(cells[4].paragraphs[0], result, bold=True, color=status_color, size=18)

    _set_col_widths(checklist_table, weights)

    # ---- IV. Signatures & Applied Legal References ----
    _add_paragraph(doc, "IV. DANH MỤC CĂN CỨ VÀ KÝ XÁC NHẬN TƯ VẤN", bold=True, size=24, color="1F4E79", space_after=120)
    applied_refs = collect_applied_legal_references(checklist, conclusions)
    if applied_refs:
        _add_paragraph(doc, "Các văn bản quy phạm pháp luật, quy chuẩn, tiêu chuẩn đã đối chiếu trong báo cáo:", bold=True, size=20, space_after=80)
        for idx, ref_text in enumerate(applied_refs, 1):
            _add_paragraph(doc, f"{idx}. {ref_text}", size=20, space_after=60)
    _add_paragraph(
        doc,
        "Lưu ý trách nhiệm: kỹ sư cần xác nhận toàn văn, hiệu lực và điều khoản áp dụng trước khi ký. Các hạng mục chưa có bằng chứng không được xem là đạt yêu cầu.",
        italic=True, size=20, space_after=240,
    )

    sig = doc.add_paragraph()
    sig.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    _run(sig, "ĐƠN VỊ TƯ VẤN THẨM ĐỊNH PCCC\n\n\n\n", bold=True, size=22)
    _run(sig, "(Ký và ghi rõ họ tên, đóng dấu sản phẩm)", italic=True, size=20)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
