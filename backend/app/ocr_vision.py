"""Vision/OCR Extraction Model — Ngày 12-17 kế hoạch:

'Phát triển Vision/OCR Model (GPT-4o) để trích xuất thông tin từ file PDF/PNG
bản vẽ.' + 'Tinh chỉnh pipeline OCR để tự điền dữ liệu bóc tách được vào
ProjectData Model.'

Ghi chú kỹ thuật quan trọng: bản thiết kế gốc trong file kế hoạch đề xuất
GPT-4o Vision (OpenAI). Toàn bộ phần còn lại của hệ thống (chatbot, RAG,
appraisal) đã và đang dùng Gemini (`@google/genai` ở bản Node gốc, rồi
`google-genai` ở bản Python). Để tránh phải tích hợp thêm một nhà cung cấp
AI thứ hai (2 bộ API key, 2 SDK, 2 chi phí vận hành) chỉ cho riêng tính năng
OCR, module này dùng Gemini multimodal (cùng model đã cấu hình trong
gemini_client.py) — về mặt chức năng tương đương (đọc ảnh/bản vẽ kỹ thuật,
trả JSON có cấu trúc), chỉ khác nhà cung cấp. Nếu khách hàng yêu cầu đúng
GPT-4o Vision theo hợp đồng, chỉ cần thay client trong hàm
`_call_vision_model()` bên dưới bằng `openai.chat.completions.create(...,
model="gpt-4o", response_format={"type": "json_object"})` — phần rasterize
PDF và parse kết quả giữ nguyên.
"""
import base64
import io
import asyncio
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from google.genai import types

from app.gemini_client import clean_response_text, generate_content_with_retry
from app.models import ExtractedProjectInfo, sanitize_gemini_schema

logger = logging.getLogger("pccc.ocr_vision")

_OCR_MAX_IMAGE_DIM = 1800
_OCR_JPEG_QUALITY = 82
_OCR_TIMEOUT_SECONDS = 90.0

_VISION_SYSTEM_PROMPT = """Bạn là kỹ sư PCCC chuyên đọc bản vẽ kiến trúc / mặt bằng / khung tên bản vẽ xây dựng Việt Nam.

Nhiệm vụ: nhìn (các) ảnh bản vẽ được cung cấp (mặt bằng, mặt cắt, khung tên, ghi chú kỹ thuật) và trích xuất chính xác các thông số kỹ thuật của công trình. CHỈ điền giá trị khi bạn thực sự đọc thấy trên bản vẽ với giá trị và đơn vị được ghi rõ; không ước tính kích thước, khối tích, hạng nguy hiểm cháy hoặc bậc chịu lửa. Nếu không đọc được hoặc không chắc chắn, để trống (null) — KHÔNG bịa số liệu.

Trả về JSON đúng theo schema, các trường:
- name: Tên công trình (đọc từ khung tên bản vẽ)
- location: Địa điểm xây dựng
- investor: Chủ đầu tư (đọc từ khung tên)
- designer: Đơn vị thiết kế (đọc từ khung tên)
- type: Loại công trình / công năng (vd: "Nhà ở riêng lẻ kết hợp kinh doanh", "Nhà hỗn hợp")
- length, width: Chiều dài, chiều rộng khu đất/công trình (mét), đọc từ kích thước ghi trên mặt bằng
- height: Chiều cao công trình thực tế (mét)
- pcccHeight: Chiều cao tính toán PCCC (thường bằng chiều cao đến sàn tầng trên cùng có người sử dụng, mét)
- floorArea: Diện tích xây dựng 1 tầng điển hình (m²)
- totalFloorArea: Tổng diện tích sàn toàn công trình (m²) — cộng dồn qua các tầng nếu đọc được bảng thống kê diện tích
- floors: Số tầng nổi (đếm qua mặt cắt đứng hoặc ghi chú)
- basements: Số tầng hầm
- fireRating: Bậc chịu lửa nếu có ghi chú kỹ thuật (vd: "Bậc III")
- commercialDetails: Mô tả công năng kinh doanh nếu bản vẽ có ghi chú (vd: cửa hàng tầng 1, gara ô tô...)
- floorFunctions: Mảng công năng từng tầng theo thứ tự tầng 1 -> tầng cao nhất, nếu bản vẽ có chú thích công năng từng tầng

BẮT BUỘC mọi tài liệu trả TẤT CẢ các nhà trong components, kể cả một nhà cũng là danh sách một phần tử, mỗi nhà là một phần tử có id riêng, name, type, height, pcccHeight, floorArea, totalFloorArea, floors, volume (khối tích m³), hazardClass (A/B/C/D/E), fireRating, industrialSubtype (other chỉ khi ghi rõ sản xuất công nghiệp khác, special chỉ khi ghi rõ loại chuyên ngành), sourcePages (trang nguồn) và sourceText (dòng số liệu đọc được). Thông số chưa đọc được dùng 0 hoặc chuỗi rỗng, không điền từ nhà khác. Dòng “Nhà có quy mô lớn nhất”, “Tổng cộng” là dòng tổng hợp, tuyệt đối không tạo hạng mục. KHÔNG gộp các nhà thành nhà hỗn hợp, không cộng diện tích các nhà để áp ngưỡng một nhà. Không sao chép hạng C của một kho cho nhà xưởng hay văn phòng. Các trường kỹ thuật cấp dự án để null; chỉ metadata tên dự án/chủ đầu tư/địa điểm ở cấp dự án. Không suy ra totalFloorArea từ diện tích xây dựng hoặc pcccHeight từ chiều cao tổng thể.
Chỉ trả JSON, không thêm giải thích, không markdown code fence."""


class OCRInputError(ValueError):
    pass


class OCRDependencyError(RuntimeError):
    pass


def _encode_pil_jpeg(image: Any) -> bytes:
    """Resize and compress a PIL image to compact RGB JPEG for Gemini multimodal payload safety."""
    rgb = image.convert("RGB")
    rgb.thumbnail((_OCR_MAX_IMAGE_DIM, _OCR_MAX_IMAGE_DIM))
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=_OCR_JPEG_QUALITY, optimize=True)
    return buf.getvalue()


def _detect_image_mime(img_bytes: bytes) -> str:
    if img_bytes[:2] == b"\xff\xd8":
        return "image/jpeg"
    if img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
        return "image/webp"
    return "image/png"


def _pdf_to_images(pdf_path: str, max_pages: int = 24) -> List[bytes]:
    """Rasterize các trang PDF bản vẽ thành ảnh JPEG nén (ưu tiên pypdfium2, dự phòng pdf2image)."""
    from pypdf import PdfReader

    try:
        count = len(PdfReader(pdf_path).pages)
    except Exception as exc:
        raise OCRInputError("Không thể đọc file PDF bản vẽ. File có thể bị hỏng hoặc đặt mật khẩu.") from exc

    if count == 0:
        raise OCRInputError("File PDF bản vẽ không có trang nào.")
    if count > max_pages:
        raise OCRInputError(f"PDF có {count} trang; giới hạn OCR là {max_pages}. Tách hồ sơ thành các phần, không bỏ qua trang.")

    # Ưu tiên pypdfium2 (không phụ thuộc Poppler hệ điều hành)
    try:
        import pypdfium2 as pdfium  # type: ignore[import-not-found]

        images: List[bytes] = []
        pdf_doc = pdfium.PdfDocument(pdf_path)
        try:
            scale = 150.0 / 72.0
            for idx in range(min(len(pdf_doc), max_pages)):
                page = pdf_doc[idx]
                try:
                    bitmap = page.render(scale=scale)
                    pil_img = bitmap.to_pil()
                    images.append(_encode_pil_jpeg(pil_img))
                finally:
                    page.close()
        finally:
            pdf_doc.close()
        return images
    except ImportError:
        logger.debug("pypdfium2 không có sẵn, chuyển sang pdf2image/poppler")

    try:
        from pdf2image import convert_from_path

        pages = convert_from_path(
            pdf_path,
            dpi=150,
            first_page=1,
            last_page=max_pages,
            size=_OCR_MAX_IMAGE_DIM,
            thread_count=1,
            timeout=45,
        )
    except Exception as exc:
        if isinstance(exc, (ImportError, FileNotFoundError)) or type(exc).__name__ in (
            "PDFInfoNotInstalledError",
            "PDFPageCountError",
        ):
            raise OCRDependencyError(
                "Máy chủ chưa cài đặt thư viện chuyển đổi PDF sang ảnh (pypdfium2 hoặc Poppler/pdftoppm). "
                "Vui lòng cài đặt pypdfium2 hoặc tải lên file ảnh PNG/JPG."
            ) from exc
        raise
    return [_encode_pil_jpeg(page) for page in pages]


def _load_images_from_upload(file_path: str, content_type: str) -> List[bytes]:
    suffix = Path(file_path).suffix.lower()
    if suffix == ".pdf" or content_type == "application/pdf":
        return _pdf_to_images(file_path)
    # Ảnh trực tiếp (.png/.jpg/.jpeg/.webp)
    from PIL import Image, UnidentifiedImageError

    try:
        with Image.open(file_path) as image:
            return [_encode_pil_jpeg(image)]
    except UnidentifiedImageError as exc:
        raise OCRInputError("File ảnh bản vẽ không hợp lệ hoặc bị hỏng.") from exc


async def _call_vision_model(images: List[bytes]) -> Dict[str, Any]:
    """Gọi Gemini multimodal vision với schema đã làm sạch cho Gemini Developer API."""
    parts: List[Dict[str, Any]] = [{"text": _VISION_SYSTEM_PROMPT}]
    for page_number, img_bytes in enumerate(images, 1):
        parts.append({"text": f"Trang nguồn {page_number}"})
        parts.append(
            {
                "inline_data": {
                    "mime_type": _detect_image_mime(img_bytes),
                    "data": base64.b64encode(img_bytes).decode("ascii"),
                }
            }
        )

    sanitized_schema = sanitize_gemini_schema(ExtractedProjectInfo.model_json_schema())
    config = types.GenerateContentConfig(
        temperature=0.1,
        max_output_tokens=2048,
        thinking_config=types.ThinkingConfig(thinking_budget=0),
        response_mime_type="application/json",
        response_schema=sanitized_schema,
    )
    response = await generate_content_with_retry(
        contents=[{"role": "user", "parts": parts}],
        config=config,
        timeout_seconds=_OCR_TIMEOUT_SECONDS,
    )

    import json_repair

    text = getattr(response, "text", "") or ""
    cleaned = clean_response_text(text)
    try:
        return json_repair.loads(cleaned)
    except Exception:  # noqa: BLE001
        import json

        return json.loads(cleaned)


async def extract_project_data_from_multiple_drawings(
    file_paths: List[str],
    content_types: Optional[List[str]] = None,
    max_total_pages: int = 24,
) -> Dict[str, Any]:
    """Pipeline OCR đa bản vẽ (Ngày 6-7 kế hoạch):
    Cho phép nhận tối đa 5 file ảnh/PDF bản vẽ, bóc tách tất cả các trang,
    gửi qua Gemini Vision và gộp thông số thành ProjectData dict hoàn chỉnh.
    """
    if not file_paths:
        raise ValueError("Chưa có file bản vẽ nào được cung cấp.")
    if len(file_paths) > 5:
        raise OCRInputError("Chỉ cho phép tải lên tối đa 5 file bản vẽ cùng lúc.")

    all_images: List[bytes] = []
    file_page_map: List[Dict[str, Any]] = []

    for idx, fpath in enumerate(file_paths):
        ctype = content_types[idx] if content_types and idx < len(content_types) else ""
        imgs = await asyncio.to_thread(_load_images_from_upload, fpath, ctype)
        if not imgs:
            continue
        start_page = len(all_images) + 1
        all_images.extend(imgs)
        end_page = len(all_images)
        file_page_map.append({
            "fileName": Path(fpath).name,
            "pageCount": len(imgs),
            "pageRange": [start_page, end_page],
        })
        if len(all_images) > max_total_pages:
            raise OCRInputError(
                f"Tổng số trang bản vẽ ({len(all_images)} trang) vượt quá giới hạn xử lý tối đa ({max_total_pages} trang). "
                "Vui lòng chỉ tải các trang chứa mặt bằng, mặt cắt và khung tên chính."
            )

    if not all_images:
        raise ValueError("Không đọc được trang nào từ các file bản vẽ đã upload.")

    try:
        extracted = await _call_vision_model(all_images)
    except Exception as err:  # noqa: BLE001
        logger.error("Lỗi trích xuất OCR đa bản vẽ: %s", err)
        raise

    from pydantic import ValidationError
    try:
        extracted = ExtractedProjectInfo.model_validate(extracted).model_dump(exclude_none=True)
    except ValidationError as exc:
        raise OCRInputError("OCR chưa tách được danh sách hạng mục hợp lệ từ các bản vẽ. Vui lòng kiểm tra lại độ nét hoặc nhập tay.") from exc

    if not extracted.get("components"):
        raise OCRInputError("Không đọc được hạng mục công trình nào từ các bản vẽ. Vui lòng tải bản vẽ có khung tên và mặt bằng rõ ràng.")

    for building in extracted["components"]:
        if not building.get("sourcePages") or not building.get("sourceText", "").strip() or any(p > len(all_images) for p in building["sourcePages"]):
            raise OCRInputError("Hạng mục OCR thiếu trang nguồn hoặc dòng số liệu để đối chiếu. Không áp dụng dữ liệu chưa rõ nguồn.")

    result = {k: v for k, v in extracted.items() if v not in (None, "", [])}
    result["_ocrCoverage"] = {
        "filesRead": len(file_paths),
        "pagesRead": len(all_images),
        "completePageCoverage": True,
        "fileMap": file_page_map,
        "notice": f"Đã bóc tách thành công từ {len(file_paths)} file ({len(all_images)} trang bản vẽ). Kỹ sư cần đối chiếu số liệu trước khi phê duyệt.",
    }
    return result


async def extract_project_data_from_drawing(file_path: str, content_type: str = "") -> Dict[str, Any]:
    """Pipeline OCR đơn bản vẽ: tương thích ngược 100% với các test và lệnh gọi hiện tại."""
    return await extract_project_data_from_multiple_drawings([file_path], [content_type] if content_type else None)
