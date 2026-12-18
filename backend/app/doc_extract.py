"""Text extraction for uploaded .txt / .docx / .doc / .pdf legal documents.

Port of the extraction branch inside POST /api/documents/upload in server.ts:
- .txt  -> read as-is (utf-8 / TCVN3 conversion)
- .docx -> docx2txt.process
- .doc  -> OLE2 Compound File Binary / piece table extraction (Word 97-2003)
- .pdf  -> pypdf.PdfReader
"""
import logging
from pathlib import Path
import re
import struct
from typing import Dict, List, Optional
import unicodedata

import docx2txt
from pypdf import PdfReader

# Tắt cảnh báo ồn ào của pypdf khi thiếu fontTools trong môi trường runtime
logging.getLogger("pypdf").setLevel(logging.ERROR)

logger = logging.getLogger("pccc.doc_extract")

TCVN3_MAP: Dict[int, str] = {
    0x7C: "ư",  # Ký tự | trong font ABC/.VnTime thường dùng cho chữ ư
    0x82: "à", 0x83: "ả", 0x84: "ã", 0x85: "á", 0x86: "ạ",
    0x87: "ầ", 0x88: "ẩ", 0x89: "ẫ", 0x8A: "ấ", 0x8B: "ậ",
    0x8C: "è", 0x8D: "ẻ", 0x8E: "ẽ", 0x8F: "é", 0x90: "ẹ",
    0x91: "ề", 0x92: "ể", 0x93: "ễ", 0x94: "ế", 0x95: "ệ",
    0x96: "ì", 0x97: "ỉ", 0x98: "ĩ", 0x99: "í", 0x9A: "ị",
    0x9B: "ò", 0x9C: "ỏ", 0x9D: "õ", 0x9E: "ó", 0x9F: "ọ",
    0xA1: "ă", 0xA2: "â", 0xA3: "ê", 0xA4: "ô", 0xA5: "ơ",
    0xA6: "ư", 0xA7: "đ", 0xA8: "Ă", 0xA9: "Â", 0xAA: "Ê",
    0xAB: "Ô", 0xAC: "Ơ", 0xAD: "Ư", 0xAE: "Đ",
    0xB5: "à", 0xB6: "ả", 0xB7: "ã", 0xB8: "á", 0xB9: "ạ",
    0xBB: "ằ", 0xBC: "ẳ", 0xBD: "ẵ", 0xBE: "ắ", 0xC6: "ặ",
    0xC7: "ầ", 0xC8: "ẩ", 0xC9: "ẫ", 0xCA: "ấ", 0xCB: "ậ",
    0xCC: "è", 0xCE: "ẻ", 0xCF: "ẽ", 0xD0: "é", 0xD1: "ẹ",
    0xD2: "ề", 0xD3: "ể", 0xD4: "ễ", 0xD5: "ế", 0xD6: "ệ",
    0xD7: "ì", 0xD8: "ỉ", 0xDC: "ĩ", 0xDD: "í", 0xDE: "ị",
    0xDF: "ò", 0xE1: "ỏ", 0xE2: "õ", 0xE3: "ó", 0xE4: "ọ",
    0xE5: "ồ", 0xE6: "ổ", 0xE7: "ỗ", 0xE8: "ố", 0xE9: "ộ",
    0xEA: "ờ", 0xEB: "ở", 0xEC: "ỡ", 0xED: "ớ", 0xEE: "ợ",
    0xEF: "ù", 0xF1: "ủ", 0xF2: "ũ", 0xF3: "ú", 0xF4: "ụ",
    0xF5: "ừ", 0xF6: "ử", 0xF7: "ữ", 0xF8: "ứ", 0xF9: "ự",
    0xFA: "ỳ", 0xFB: "ỷ", 0xFC: "ỹ", 0xFD: "ý", 0xFE: "ỵ",
}


_EXTENDED_VN_UNICODE_RE = re.compile(r"[\u0102-\u01B0\u1EA0-\u1EF9]")
_VN_ACCENTED_VOWELS = "àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ"
_VN_LOWER_VOWELS = "aăâeêioôơuưy" + _VN_ACCENTED_VOWELS
_VN_CONSONANT_ONSET = r"(?:ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|[bcdfghklmnpqrstvwxđ])"
_STANDALONE_VOWEL_WORDS = {
    "ở", "ít", "ý", "ô", "áp", "ăn", "ống", "ước", "ứng", "ưu", "ích",
}
_UNIT_SINGLE_LETTERS = {"m", "l", "s", "h", "g", "t", "a", "b", "c", "d", "e"}
_PDF_BROKEN_WORD_RE = re.compile(
    rf"(?<![A-Za-zÀ-ỹ0-9])(ngh|ng|nh|ch|gh|gi|kh|ph|qu|th|tr|su|nư|lư|cư|tư|mư|hư|dư|bư|chư|như|thư|trư|khư|phư|[bcdfghklmnpqrstvwxđBCDFGHKLMNPQRSTVWXĐ])\s+([{_VN_ACCENTED_VOWELS}][a-zà-ỹ]*)",
)


def _repair_pdf_split_words(text: str) -> str:
    """Sửa lỗi tách khoảng trắng giữa phụ âm đầu và nguyên âm có dấu do pypdf (vd: 'd ự phòng' -> 'dự phòng')."""
    if not text:
        return ""

    def _merge(match: "re.Match[str]") -> str:
        left = match.group(1)
        right = match.group(2)
        left_low = left.lower()
        right_low = right.lower()
        # Tránh ghép đơn vị đo đứng ngay sau chữ số (vd: '5 m ở', '10 l ứng')
        start = match.start()
        if len(left) == 1 and left_low in _UNIT_SINGLE_LETTERS:
            if right_low in _STANDALONE_VOWEL_WORDS:
                return match.group(0)
            if start >= 2 and text[start - 2 : start].strip().isdigit():
                return match.group(0)
        # Không ghép 'su/nư/lư/...' trừ các âm tiết tiếng Việt đặc thù bị tách (su ất, nư ớc, lư ợng, lư ực)
        if len(left_low) >= 2 and left_low.endswith(("u", "ư")):
            if left_low == "qu":
                return left + right
            if (left_low == "su" and right_low.startswith(("ất", "ắt", "ố", "ổ", "ộ"))) or (
                left_low.endswith("ư") and right_low[0] in "ớờởỡợơ"
            ):
                return left + right
            return match.group(0)
        return left + right

    return _PDF_BROKEN_WORD_RE.sub(_merge, text)


def convert_tcvn3_to_unicode(text: str) -> str:
    """Chuyển đổi văn bản tiếng Việt từ mã TCVN3 (ABC/.VnTime) sang Unicode chuẩn."""
    if not text:
        return ""
    # Chốt chặn: nếu văn bản đã có ký tự Unicode tiếng Việt mở rộng (Ă-ư, ạ-ỹ) sau NFC
    # thì đây là văn bản Unicode sạch — tuyệt đối KHÔNG chạy chuyển đổi TCVN3 để tránh phá chữ hoa Ê/Ì/È/Đ.
    nfc_sample = unicodedata.normalize("NFC", text[:5000])
    if _EXTENDED_VN_UNICODE_RE.search(nfc_sample):
        return text

    tcvn3_markers = [
        "tiªu", "ch¸y", "c«ng", "nhµ", "ng¨n", "®iÒu", "tiªu chuÈn",
        "yªu cÇu", "thiÕt kÕ", "b¶o vÖ", "ch÷a ch¸y", "tho¸t",
        "phßng", "tr×nh", "chèng",
    ]
    sample = text[:5000].lower()
    has_tcvn3 = any(marker in sample for marker in tcvn3_markers)
    if not has_tcvn3:
        # Chỉ đếm các mã đặc trưng TCVN3 không trùng với chữ hoa Unicode tiếng Việt (loại 0xC8/0xCA/0xCC/0xD0)
        tcvn_count = sum(1 for c in text[:2000] if ord(c) in (0xAA, 0xA3, 0xA8, 0xA9, 0xAB, 0xAC, 0xAD, 0xAE, 0xB5, 0xB6, 0xB8, 0xB9, 0xDF))
        if tcvn_count < 5:
            return text

    chars = []
    n = len(text)
    for i, c in enumerate(text):
        code = ord(c)
        if code in TCVN3_MAP:
            mapped = TCVN3_MAP[code]
            if code in (0xA8, 0xA9, 0xAA, 0xAB, 0xAC, 0xAD, 0xAE):
                prev_is_lower = (i > 0 and text[i - 1].isalpha() and text[i - 1].islower())
                next_is_lower = (i + 1 < n and text[i + 1].isalpha() and text[i + 1].islower())
                if prev_is_lower or next_is_lower:
                    mapped = mapped.lower()
            chars.append(mapped)
        else:
            chars.append(c)

    res = "".join(chars)
    # Khắc phục chữ Đ hoa giữa các từ thường trong bảng mã TCVN3 cũ (ví dụ: thẩmĐịnh -> thẩm định, quyĐịnh -> quy định)
    res = re.sub(r"(?<=[a-zà-ỹ])Đ(?=[a-zà-ỹ])", "đ", res)
    return res


def _clean_extracted_text(text: str) -> str:
    """Chuẩn hóa NFC, bảo toàn phân tách ô bảng .doc, sửa gãy dòng/tách từ PDF mà không làm dính từ."""
    if not text:
        return ""
    text = unicodedata.normalize("NFC", text)
    # Tách ô và dòng bảng Word 97-2003 (.doc) trước khi làm sạch ký tự điều khiển
    text = re.sub(r"\x07{2,}", "\n", text)
    text = text.replace("\x07", " | ")
    # 1. Nối các từ bị gãy giữa âm tiết trong PDF TCVN3 cũ (không có dấu cách trước \n):
    #    - 'Phòn\ng ', 'ch\no ', 'thiết k\nế', 'Y\nêu '
    text = re.sub(
        rf"(?i)(?<![A-Za-zÀ-ỹ])({_VN_CONSONANT_ONSET})\n(?=[{_VN_LOWER_VOWELS}])",
        r"\1",
        text,
    )
    text = re.sub(r"(?<=Y)\n(?=êu\b)", "", text)
    text = re.sub(r"(?<=[A-Za-zÀ-ỹ])\n([bcdfghklmnpqrstvwxđ])(?=[\s,.;:!?)]|$)", r"\1", text)
    # 2. Với các dòng xuống hàng thông thường giữa hai từ -> nối bằng 1 dấu cách (KHÔNG dùng chuỗi rỗng!)
    text = re.sub(r"(?<=[A-Za-zÀ-ỹ])[ \t]*\n[ \t]*(?=[a-zà-ỹ])", " ", text)
    # 3. Sửa lỗi khoảng trắng giữa phụ âm đầu và nguyên âm có dấu trong PDF (vd: 'd ự phòng' -> 'dự phòng')
    text = _repair_pdf_split_words(text)
    # 4. Chuẩn hóa khoảng trắng ngang và dọn dư dấu '|' đầu/cuối dòng
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"(?:\s*\|\s*){2,}", " | ", text)
    text = re.sub(r"(?m)^\s*\|\s*", "", text)
    text = re.sub(r"(?m)\s*\|\s*$", "", text)
    return text


def extract_txt(path: str) -> str:
    with open(path, "r", encoding="utf-8-sig", errors="strict") as f:
        raw = f.read()
    return _clean_extracted_text(convert_tcvn3_to_unicode(raw))


def extract_docx(path: str) -> str:
    raw = docx2txt.process(path) or ""
    return _clean_extracted_text(convert_tcvn3_to_unicode(raw))


def extract_doc(path: str) -> str:
    """Trích xuất nội dung văn bản thuần túy từ file Word 97-2003 (.doc) định dạng nhị phân OLE2.

    Phân tích cấu trúc Piece Table (CLX) trong Table stream và đọc trực tiếp
    văn bản Unicode (UTF-16LE) hoặc CP1252/TCVN3 không phụ thuộc thư viện ngoài.
    """
    with open(path, "rb") as f:
        data = f.read()
    if not data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        raise ValueError("File .doc không đúng định dạng OLE2 Compound Document.")

    sector_shift = struct.unpack("<H", data[30:32])[0]
    sector_size = 1 << sector_shift
    fat_sectors_count = struct.unpack("<I", data[44:48])[0]
    first_dir_sector = struct.unpack("<I", data[48:52])[0]

    fat_sectors = []
    for i in range(min(109, fat_sectors_count)):
        sec = struct.unpack("<I", data[76 + i * 4 : 80 + i * 4])[0]
        if sec < 0xFFFFFFFA:
            fat_sectors.append(sec)

    fat = []
    for fs in fat_sectors:
        pos = (fs + 1) * sector_size
        entries = struct.unpack(f"<{sector_size // 4}I", data[pos : pos + sector_size])
        fat.extend(entries)

    def get_stream(start_sector: int) -> bytes:
        chain = []
        cur = start_sector
        while cur < 0xFFFFFFFA and cur < len(fat):
            chain.append(cur)
            cur = fat[cur]
        return b"".join(data[(s + 1) * sector_size : (s + 2) * sector_size] for s in chain)

    dir_data = get_stream(first_dir_sector)
    word_doc_stream: Optional[bytes] = None
    table_stream_0: Optional[bytes] = None
    table_stream_1: Optional[bytes] = None

    for i in range(0, len(dir_data), 128):
        entry = dir_data[i : i + 128]
        name_len = struct.unpack("<H", entry[64:66])[0]
        if name_len > 0:
            name = entry[: name_len - 2].decode("utf-16le", errors="ignore")
            start_sec = struct.unpack("<I", entry[116:120])[0]
            size = struct.unpack("<I", entry[120:124])[0]
            if name == "WordDocument":
                word_doc_stream = get_stream(start_sec)[:size]
            elif name == "0Table":
                table_stream_0 = get_stream(start_sec)[:size]
            elif name == "1Table":
                table_stream_1 = get_stream(start_sec)[:size]

    if not word_doc_stream or len(word_doc_stream) < 512:
        raise ValueError("Không tìm thấy dòng dữ liệu WordDocument trong file .doc.")

    flags = struct.unpack("<H", word_doc_stream[10:12])[0]
    f_which_tbl = (flags >> 9) & 1
    table_stream = table_stream_1 if f_which_tbl else table_stream_0
    if not table_stream:
        raise ValueError("Không tìm thấy Table stream trong file .doc.")

    fc_clx = struct.unpack("<I", word_doc_stream[0x01A2:0x01A6])[0]
    lcb_clx = struct.unpack("<I", word_doc_stream[0x01A6:0x01AA])[0]
    clx = table_stream[fc_clx : fc_clx + lcb_clx]

    pos = 0
    pcdt_offset = None
    while pos < len(clx):
        clx_type = clx[pos]
        pos += 1
        if clx_type == 1:
            cb = struct.unpack("<H", clx[pos : pos + 2])[0]
            pos += 2 + cb
        elif clx_type == 2:
            pcdt_offset = pos
            break
        else:
            break

    if pcdt_offset is None:
        raise ValueError("Không tìm thấy Piece Table (CLX) trong file .doc.")

    lcb = struct.unpack("<I", clx[pcdt_offset : pcdt_offset + 4])[0]
    plcfpcd = clx[pcdt_offset + 4 : pcdt_offset + 4 + lcb]
    num_pieces = (lcb - 4) // 12
    cp_list = [struct.unpack("<I", plcfpcd[i * 4 : (i + 1) * 4])[0] for i in range(num_pieces + 1)]
    pcd_offset = (num_pieces + 1) * 4

    text_parts = []
    for i in range(num_pieces):
        char_count = cp_list[i + 1] - cp_list[i]
        pcd = plcfpcd[pcd_offset + i * 8 : pcd_offset + (i + 1) * 8]
        fc = struct.unpack("<I", pcd[2:6])[0]
        is_compressed = bool(fc & 0x40000000)
        actual_fc = fc & ~0x40000000
        if is_compressed:
            byte_offset = actual_fc // 2
            raw_bytes = word_doc_stream[byte_offset : byte_offset + char_count]
            piece = raw_bytes.decode("windows-1252", errors="replace")
        else:
            byte_offset = actual_fc
            raw_bytes = word_doc_stream[byte_offset : byte_offset + char_count * 2]
            piece = raw_bytes.decode("utf-16le", errors="replace")
        text_parts.append(piece)

    raw_text = "".join(text_parts).replace("\r\n", "\n").replace("\r", "\n")
    return _clean_extracted_text(convert_tcvn3_to_unicode(raw_text))


def extract_pdf(path: str, original_filename: str) -> str:
    try:
        reader = PdfReader(path)
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
        if text.strip():
            return _clean_extracted_text(convert_tcvn3_to_unicode(text))
        raise ValueError("PDF không có lớp văn bản. Cần OCR trước khi nạp thư viện.")
    except Exception:
        logger.exception("Không trích xuất được PDF")
        raise


async def extract_pdf_async(path: str, original_filename: str) -> str:
    """Trích xuất PDF có hỗ trợ tự động bóc tách trang scan bằng Vision OCR (DEF-03)."""
    try:
        reader = PdfReader(path)
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
        if len(text.strip()) > 80:
            return _clean_extracted_text(convert_tcvn3_to_unicode(text))
    except Exception as e:
        logger.warning("pypdf đọc text thất bại, chuyển sang kiểm tra scan OCR: %s", e)

    # Thử OCR Vision các trang scan bằng Gemini Vision
    try:
        import asyncio
        import base64
        from app.gemini_client import generate_content_with_retry
        from google.genai import types

        reader = PdfReader(path)

        async def ocr_single_page(p_idx: int, img_obj) -> Optional[str]:
            try:
                mime = "image/jpeg" if (img_obj.name or "").lower().endswith((".jpg", ".jpeg")) else "image/png"
                b64 = base64.b64encode(img_obj.data).decode("ascii")
                parts = [
                    {"text": "Trích xuất toàn bộ văn bản tiếng Việt có trong trang văn bản quy chuẩn này, giữ nguyên các điều khoản, định mức kỹ thuật:"},
                    {"inline_data": {"mime_type": mime, "data": b64}},
                ]
                cfg = types.GenerateContentConfig(
                    temperature=0.1,
                    max_output_tokens=2048,
                    thinking_config=types.ThinkingConfig(thinking_budget=0),
                )
                resp = await generate_content_with_retry(
                    contents=[{"role": "user", "parts": parts}],
                    config=cfg,
                )
                txt = getattr(resp, "text", "") or ""
                if txt.strip():
                    return f"--- TRANG {p_idx + 1} ---\n{txt.strip()}"
            except Exception as e_p:
                logger.warning("Lỗi OCR trang %d: %s", p_idx + 1, e_p)
            return None

        tasks = []
        max_pages = min(5, len(reader.pages))
        for p_idx in range(max_pages):
            page = reader.pages[p_idx]
            if not page.images:
                continue
            best_img = max(page.images, key=lambda i: len(getattr(i, "data", b"") or b""))
            if getattr(best_img, "data", None) and len(best_img.data) >= 500:
                tasks.append(ocr_single_page(p_idx, best_img))

        if tasks:
            page_results = await asyncio.gather(*tasks)
            ocr_pages = [r for r in page_results if r]
            if ocr_pages:
                return _clean_extracted_text("\n\n".join(ocr_pages))
    except Exception as err:
        logger.warning("Thử OCR Vision cho PDF scan thất bại: %s", err)

    raise ValueError("PDF không có lớp văn bản (bản scan). Hệ thống đã thử OCR tự động nhưng không thành công. Hãy tải lên bản PDF có lớp text hoặc file Word (.docx, .doc).")


def sanitize_text(text: str) -> str:
    """Strip control bytes & null terminators while preserving .doc table cell delimiters and NFC."""
    text = unicodedata.normalize("NFC", text or "").replace("\u0000", "")
    text = re.sub(r"\x07{2,}", "\n", text)
    text = text.replace("\x07", " | ")
    text = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]", "", text)
    return text.strip()


def detect_document_metadata(original_filename: str, text: str) -> Dict[str, str]:
    """Tự động trích xuất mã hiệu (code), tiêu đề (title) và loại văn bản (type) từ tên file hoặc nội dung."""
    stem = Path(original_filename.replace("\\", "/")).stem
    clean_stem = re.sub(r"[_\-]+", " ", stem).strip()

    doc_code = ""
    doc_title = ""
    doc_type = "Khác"

    # 1. Nhận diện Luật PCCC
    if re.search(r"(?i)\bluật\s+(?:pccc|phòng\s+cháy)\b", stem):
        doc_code = "Luật PCCC & CNCH"
        doc_type = "LUẬT"
        doc_title = "Luật Phòng cháy, chữa cháy và Cứu nạn, cứu hộ"

    # 2. Nhận diện các quy chuẩn, tiêu chuẩn, nghị định, thông tư
    if not doc_code:
        code_pattern = r"(?i)\b(TCVN|QCVN|QC|NĐ|ND|TT)\s*[:\-_/.]?\s*([0-9]+(?:\s*[:\-_/.\s]\s*[0-9]+)*)"
        m = re.search(code_pattern, stem)
        if not m and text:
            m = re.search(code_pattern, text[:1500])

        if m:
            prefix = m.group(1).upper()
            if prefix == "QC":
                prefix = "QCVN"
            num_raw = m.group(2)
            parts = [p.strip() for p in re.split(r"[:\-_/.\s]+", num_raw) if p.strip()]
            if prefix in ("TCVN", "QCVN"):
                doc_type = prefix
                # Tìm phần 4 chữ số biểu thị năm ban hành (ví dụ: 1995, 2020, 2022, 2025...)
                year_idx = -1
                for idx, p in enumerate(parts):
                    if len(p) == 4 and p.isdigit() and 1950 <= int(p) <= 2050:
                        year_idx = idx
                        break

                if year_idx > 0:
                    code_num = "-".join(parts[:year_idx])
                    year = parts[year_idx]
                    doc_code = f"{prefix} {code_num}:{year}"
                    # Giữ hậu tố cơ quan ban hành (vd: /BCA, /BXD, /BCT) nếu có trong phần đầu văn bản
                    if prefix == "QCVN" and text:
                        agency_m = re.search(
                            rf"(?i)\bQCVN\s*0*{re.escape(code_num.lstrip('0') or code_num)}[\s:\-]+{year}\s*/\s*([A-Z]{{2,6}})\b",
                            text[:2000],
                        )
                        if agency_m:
                            doc_code = f"{doc_code}/{agency_m.group(1).upper()}"
                elif len(parts) >= 1:
                    doc_code = f"{prefix} {'-'.join(parts)}"
            elif prefix in ("NĐ", "ND"):
                doc_code = f"{num_raw}/NĐ-CP" if "nđ-cp" not in num_raw.lower() else num_raw.upper()
                doc_type = "Nghị định"
            elif prefix == "TT":
                doc_code = f"{num_raw}/TT-BCA" if "tt" not in num_raw.lower() else num_raw.upper()
                doc_type = "Thông tư"

    if not doc_code:
        doc_code = clean_stem.upper()[:64]

    # 3. Bóc tách tiêu đề văn bản từ nội dung
    if not doc_title and text:
        cleaned_head = _clean_extracted_text(text[:2500])
        lines = [ln.strip() for ln in cleaned_head.splitlines() if ln.strip()]
        for i, line in enumerate(lines[:20]):
            line_lower = line.lower()
            if any(h in line_lower for h in [
                "cộng hòa xã hội", "độc lập - tự do", "tiêu chuẩn việt nam",
                "tiêu chuẩn quốc gia", "quy chuẩn kỹ thuật quốc gia",
                "bộ xây dựng", "bộ công an", "xuất bản lần", "ban hành kèm theo"
            ]):
                continue
            if re.match(r"(?i)^(?:TCVN|QCVN|NĐ|TT)\s*[\d\s:/\-]+$", line):
                continue
            if any(k in line_lower for k in [
                "phòng cháy", "chống cháy", "an toàn cháy", "quy định",
                "yêu cầu thiết kế", "hệ thống", "trang bị", "thông gió",
                "chữa cháy", "chiếu sáng", "hút khói", "cứu nạn", "cứu hộ"
            ]):
                cand = line
                # Nối dòng kế tiếp nếu là phụ đề (ví dụ: " - Yêu cầu thiết kế")
                if i + 1 < len(lines):
                    next_l = lines[i + 1]
                    if next_l.startswith("-") or any(sub in next_l.lower() for sub in ["yêu cầu", "thiết kế", "lắp đặt"]):
                        cand += " " + next_l
                cand = re.sub(r"\s+", " ", cand).strip()
                if len(cand) >= 15:
                    doc_title = cand[:500]
                    break

    if doc_title and re.match(r"(?i)^về\s+", doc_title):
        if doc_type == "QCVN":
            doc_title = f"Quy chuẩn kỹ thuật Quốc gia {doc_title.lower()}"
        elif doc_type == "TCVN":
            doc_title = f"Tiêu chuẩn Quốc gia {doc_title.lower()}"

    if not doc_title:
        doc_title = clean_stem[:500]

    return {
        "code": doc_code or clean_stem.upper(),
        "title": doc_title or clean_stem,
        "type": doc_type,
    }


