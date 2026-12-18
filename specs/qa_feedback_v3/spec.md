# Đặc tả Yêu cầu: Khắc phục 10 Lỗi Kiểm thử QA PCCC v3 (`qa_feedback_v3`)

## 1. Mục tiêu Nghiệp vụ (Business Goals)
Khắc phục toàn diện 10 lỗi phát hiện trong đợt kiểm thử QA thực tế ngày 05/12/2026 trên hệ thống Chatbot & Thẩm định PCCC:
- Đảm bảo tư vấn Chat RAG trả lời trực diện ngưỡng thẩm định thiết kế PCCC, không gán nhầm loại hình (kho kệ cao / shophouse), trích dẫn chính xác điều khoản (`QCVN 02:2020/BCA` mục `2.2.8`) và loại bỏ hoàn toàn văn bản lỗi font TCVN3 / dính bảng / raw markdown `**`.
- Đảm bảo Rules Engine (`appraisal_basis.py`, `rules_engine.py`, `session_service.py`) phân biệt rạch ròi 4 nghĩa vụ pháp lý độc lập (**Phụ lục III NĐ 347/2026**, **Phụ lục I/II/VII NĐ 105/2025**), áp dụng đúng **QCVN 10:2025/BCA** (Bảng A.1 Sprinkler, Bảng B.1 Họng nước), không tự bịa số liệu khi để trống (`volume`, `pcccHeight`), không chấm `"Không đạt"` khi chỉ thiếu bản vẽ/thông số, không tự chấm `"Đạt"` cho mục 17 không có bằng chứng, và tổng hợp số lượng hạng mục khớp 100%.
- Đảm bảo báo cáo Word/PDF đúng khổ **A4 (210 × 297 mm)**, đồng nhất 100% trạng thái checklist với Web, và Mục IV liệt kê đầy đủ danh mục căn cứ pháp lý thực tế đã đối chiếu.
- Đảm bảo độ ổn định API/OCR/Frontend: giữ CORS header ngay cả khi lỗi 500, khử lỗi `Failed to fetch` tiếng Anh và không xóa nội dung ô nhập chat khi gửi thất bại, loại bỏ thuộc tính JSON Schema không tương thích Gemini mldev (`additionalProperties`, `default`) trong OCR Vision và chống nhân đôi file upload `files` + `file`.

## 2. Cơ sở Pháp lý & Tham chiếu Kỹ thuật
- **Nghị định 347/2026/NĐ-CP** (hiệu lực 15/09/2026): Phụ lục III thay thế — Mục 5 (Karaoke/vũ trường: `>= 4 tầng` hoặc `>= 1.000 m²`), Mục 8 (Nhà hỗn hợp / nhà ở kết hợp kinh doanh), Mục 9 điểm d (Nhà xưởng hạng C: `>= 15.000 m³` hoặc `>= 2.000 m²`), Mục 10 (Nhà kho hạng A/B/C: `>= 15.000 m³` hoặc `>= 2.000 m²`).
- **Nghị định 105/2025/NĐ-CP**: Phụ lục I (Cơ sở thuộc diện quản lý về PCCC), Phụ lục II (Cơ sở có nguy hiểm về cháy, nổ), Phụ lục VII (Cơ sở phải mua bảo hiểm cháy, nổ bắt buộc), lộ trình khai báo CSDL PCCC & thiết bị truyền tin báo cháy sự cố.
- **QCVN 10:2025/BCA**: Bảng A.1 (Sprinkler — kho nông sản dạng hạt `>= 3.000 m²`, kho hạng C xếp kệ cao `> 5,5 m`, nhà ở/kết hợp kinh doanh cao `>= 30 m`), Bảng B.1 (Họng nước chữa cháy trong nhà — nhà xưởng/kho theo khối tích & hạng cháy, không áp cứng `> 12m`; nhà ở riêng lẻ kết hợp kinh doanh phần KD `<= 70%` từ `>= 7 tầng`).
- **QCVN 06:2022/BXD (Sửa đổi 1:2023)**: Phụ lục H (Bậc chịu lửa), mục A.4 (Nhà ở kết hợp kinh doanh), yêu cầu thoát nạn (nhà 1 tầng không tầng hầm không bắt buộc thang bộ L1/L2).
- **QCVN 02:2020/BCA**: Mục `2.2.8` (Máy bơm chữa cháy dự phòng: 1–3 máy vận hành cần `>= 1` máy dự phòng; từ 4 máy trở lên cần `>= 2` máy dự phòng).
- **TCVN 7336:2021**, **TCVN 9385:2012**, **TCVN 14496:2025** (chỉ áp dụng cho kho xếp giá đỡ kệ cao `> 5,5 m`).

## 3. Bảng Phân tích Ranh giới (Truth Table T1–T10)

| Mã | Lỗi QA | Đầu vào / Kịch bản | Trạng thái / Điều kiện biên | Kết quả Mong đợi (Expected Output) | Điều kiện Cấm / Ngoại lệ |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **T1** | Bug 1 | Chat hỏi về Kho lúa gạo Thới Lai: 1 tầng, 1.015 m², cao đỉnh mái 13,5 m, 11.930 m³, hạng C, không xếp kệ cao | Gemini bị tắt/mock (`None`) để kiểm chứng cả nhánh deterministic RAG | Kết luận **không thuộc diện thẩm định thiết kế PCCC** (Mục 10 Phụ lục III NĐ 347/2026); nêu Phụ lục I/II/VII NĐ 105/2025; báo cháy tự động & họng nước bắt buộc; Sprinkler **không bắt buộc** | Không phân loại là `"kho xếp giá đỡ kệ cao"`, không bắt buộc `TCVN 14496:2025` |
| **T2** | Bug 2 | Quét toàn bộ `backend/app/qc_tc_bundle.json.gz` & gọi `convert_tcvn3_to_unicode(...)` | Dữ liệu bundle 19 văn bản + chuỗi Unicode sạch chứa chữ hoa `Ê/Ì/È/Đ` | 0 token TCVN3 lỗi (`liệt kờ`, `cụng trỡnh`, `chỏy`, `PHềNG`); `doc_13` 0 chuỗi dính bảng (`NướcDung dịch`, `10,080,040`); `doc_5` có NFC sạch tại `2.2.8` (không gãy khoảng trắng `d ự phòng`, `ph ải`); `convert_tcvn3_to_unicode` giữ nguyên chuỗi Unicode sạch | Không làm hỏng Unicode sạch |
| **T3** | Bug 3 | `evaluate_appraisal` trên Kho Thới Lai (`floors=1`, `basements=0`, `height=13.5`, `pcccHeight=0`, `floorArea=1015`, `totalFloorArea=1015`, `volume=11930`, `hazardClass="C"`, `warehouseGoodsType="grain_agri"`, `storageRackHeight=0`) | Không khai báo `fireRating`, không có bản vẽ | `isSubjectToAppraisal=False`; `statutoryObligations` đủ 4 khóa (`designAppraisal`, `fireManagement=required`, `fireHazardFacility=required`, `compulsoryInsurance=required`); `stt=12` `"Không bắt buộc"`; `stt=5` `"Không bắt buộc"`; `stt=4` không nhắc `"khu vực ở"`; `stt=2,9,11` không chấm `"Không đạt"`; `stt=14,15,16` `"Bắt buộc thực hiện"`; `stt=17` `"Lưu ý vận hành"`; tổng số hạng mục chat summary bằng đúng `len(checklist[1:])` | Không rớt hạng mục `"Cần xem xét"`, `stt=17` không bao giờ `"Đạt"` |
| **T4** | Bug 4 | `generate_pccc_report` trên payload Kho Thới Lai | Xuất file Word `.docx` | Khổ giấy A4 (`210 ± 1 mm × 297 ± 1 mm`); bảng checklist trùng số dòng & trạng thái với payload (`stt=17` `"Lưu ý vận hành"`); Mục IV liệt kê thực tế các văn bản căn cứ pháp lý đã áp dụng | Không dùng US Letter; Mục IV không được rỗng |
| **T5** | Bug 5 | `evaluate_appraisal` trên Nhà xưởng hạng C (`floors=1`, `height=8`, `pcccHeight=0`, `totalFloorArea=2100`, `volume=16800`, `hazardClass="C"`, `industrialSubtype="other"`) | Chiều cao 8m (`<= 12m`), kích hoạt theo khối tích/hạng cháy | `stt=11` (Họng nước trong nhà) trích dẫn chính xác `QCVN 10:2025` `Bảng B.1` theo tiêu chí thực sự kích hoạt | Không in `"(> 12m)"` |
| **T6** | Bug 6 | `evaluate_appraisal` trên Karaoke 5 tầng, `pcccHeight=18`, `floorArea=100`, `totalFloorArea=500`, `fireRating="Bậc III"`, `volume=None` (và `volume=0`) | Để trống khối tích | Không có ghi chú nào chứa `"1.800 m³"` hay `"(>= 5.000 m³)"`; `get_appraisal_threshold_summary("karaoke_entertainment")` và `_get_building_type_pccc_guidance` đều thống nhất `4 tầng` / `1.000 m²` | Không tự suy diễn khối tích `1.800 m³`; không ghi ngưỡng cũ `3 tầng` / `500 m²` |
| **T7** | Bug 7 | `evaluate_appraisal` trên Nhà ở riêng lẻ kết hợp kinh doanh (`floors=4`, `basements=0`, `pcccHeight=14`, `totalFloorArea=400`, `volume=1400`, `commercialAreaRatio=50`) | Kiểm tra cả khi `fireRating="Bậc III"` và khi bỏ trống | Không đòi Bậc II (`Bậc III` đạt, không chấm `"Không đạt"`); `stt=11` `"Không bắt buộc"`; `stt=12` `"Không bắt buộc"` | Không nâng cấp nhầm thành Karaoke/Bậc II |
| **T8** | Bug 8 | Yêu cầu HTTP có `Origin` hợp lệ (trong `ALLOWED_ORIGINS`) gặp ngoại lệ chưa xử lý (HTTP 500) | `TestClient(..., raise_server_exceptions=False)` + `Origin: http://localhost:5173` | Phản hồi 500 vẫn trả về header `Access-Control-Allow-Origin: http://localhost:5173` và JSON tiếng Việt | Không để `ServerErrorMiddleware` trả 500 mất CORS |
| **T9** | Bug 9 | `generate_hybrid_rag_reply` (Gemini tắt/mock) hỏi về `QCVN 02-2020` máy bơm chữa cháy dự phòng | Phiên chat đang chọn `project_data.type = "Nhà ở riêng lẻ kết hợp kinh doanh"` | Trích `2.2.8` với nội dung bơm dự phòng (`một đến ba` / `bốn máy`); không nhắc `Shophouse` / `Nhà ở riêng lẻ kết hợp`; không dính `"quy hoạch đô thị"`; không lặp `"Phụ lục B"` 2 lần | Không ghép ngữ cảnh loại công trình không liên quan vào câu hỏi quy chuẩn đích danh |
| **T10** | Bug 10 | (A) `sanitize_gemini_schema` & `config.response_schema` trong `_call_vision_model`; (B) `POST /api/ocr/extract-drawing` gửi trùng cả `files` và `file` giống nhau | Ảnh/PDF hợp lệ, mock `generate_content_with_retry` & hàm OCR | (A) Schema đệ quy có 0 khóa `"additionalProperties"` và 0 khóa `"default"`; (B) Chỉ xử lý 1 file duy nhất (`extract_project_data_from_drawing` gọi 1 lần, không gọi `extract_project_data_from_multiple_drawings`) | Không gửi `additionalProperties`/`default` lên Gemini mldev; không nhân đôi số trang |

## 4. Hợp đồng Giao diện (Interface Contract)
1. **ProjectData / `ProjectUpdateRequest` (bổ sung trường tùy chọn)**:
   - `warehouseGoodsType: Optional[str]` (`""`, `"grain_agri"`, `"combustible"`, `"non_combustible"`).
   - `storageRackHeight: Optional[float]` (`>= 0`, mét).
   - `commercialAreaRatio: Optional[float]` (`0..100`, %).
2. **`appraisal_basis.py`**:
   - `build_appraisal_basis(project)` bổ sung khóa `statutoryObligations` gồm đúng 4 mục:
     - `designAppraisal`: `{"status": "required"|"not_required"|"insufficient_data", "appendix": "Phụ lục III NĐ 347/2026/NĐ-CP", "summary": str}`
     - `fireManagement`: `{"status": ..., "appendix": "Phụ lục I NĐ 105/2025/NĐ-CP", "summary": str}`
     - `fireHazardFacility`: `{"status": ..., "appendix": "Phụ lục II NĐ 105/2025/NĐ-CP", "summary": str}`
     - `compulsoryInsurance`: `{"status": ..., "appendix": "Phụ lục VII NĐ 105/2025/NĐ-CP", "summary": str}`
   - Hàm mới `get_appraisal_threshold_summary(category: str) -> str` làm nguồn chân lý duy nhất (Single Source of Truth) về ngưỡng thẩm định NĐ 347/2026 cho cả UI, Rules Engine và RAG guidance.
3. **`rules_engine.py` & `services/session_service.py`**:
   - Không tự suy diễn `volume` / `pcccHeight` khi người dùng bỏ trống (`None` hoặc `0`).
   - Trạng thái checklist chuẩn hóa: `"Đạt"`, `"Không đạt"` (chỉ khi thông số khai báo vi phạm rõ ràng), `"Cần bổ sung hồ sơ"`, `"Bắt buộc trang bị"`, `"Bắt buộc thực hiện"`, `"Không bắt buộc"`, `"Cần đo đạc"`, `"Cần xem xét"`, `"Khuyến nghị"`, `"Khuyến nghị mạnh"`, `"Lưu ý vận hành"`.
   - `_build_appraisal_chat_message(pinfo, evaluation)` (và alias `format_appraisal_chat_summary` nếu export) phân nhóm bao phủ 100% `checklist[1:]` không bỏ sót bất kỳ trạng thái nào.
4. **`docx_report.py`**:
   - `generate_pccc_report(project, checklist, conclusions)` thiết lập `section.page_width = Mm(210)`, `section.page_height = Mm(297)`; Mục IV tự động tổng hợp danh mục văn bản pháp lý đã áp dụng (loại trùng, lọc bỏ chuỗi `"Chưa tìm thấy..."`).
5. **`ocr_vision.py` & `routers/ocr.py`**:
   - Hàm `sanitize_gemini_schema(schema: Dict[str, Any]) -> Dict[str, Any]` loại bỏ đệ quy `"additionalProperties"`, `"default"` (và chuẩn hóa `$ref`/`$defs` tương thích Gemini mldev), được dùng trong `_call_vision_model`.
   - `routers/ocr.py` khử trùng lặp upload theo `(filename, sha256(content))` khi cả `files` và `file` cùng gửi 1 file giống nhau.
6. **`main.py`**:
   - Đăng ký global exception handler (hoặc bảo đảm `CORSMiddleware` bọc ngoài xử lý ngoại lệ) trả `JSONResponse(500)` có đầy đủ `Access-Control-Allow-Origin` cho các origin hợp lệ trong `ALLOWED_ORIGINS`.
