# Kế hoạch Kiến trúc MVC: Khắc phục 10 Lỗi QA PCCC v3 (`qa_feedback_v3`)

## 1. Phân rã Tầng Backend (FastAPI — MVC & Modular)

### 1.1. Schema & ORM Models
- `backend/app/schemas_project.py`: Thêm các trường tùy chọn `warehouseGoodsType`, `storageRackHeight`, `commercialAreaRatio` vào `ProjectUpdateRequest` (và `BuildingComponent` nếu cần) với ràng buộc Pydantic `ge=0`, `le=100` (tỷ lệ %), giữ nguyên `extra="forbid"`.
- `backend/app/db_models.py`: Lưu trữ các trường mở rộng trong `ProjectData` (cột hoặc JSON metadata an toàn tương thích SQLite & PostgreSQL hiện có) và phản ánh qua `to_dict()` / `apply_dict()`.

### 1.2. Core Rules & Appraisal Layer
- `backend/app/appraisal_basis.py`:
  - Thêm `get_appraisal_threshold_summary(category: str) -> str` thống nhất theo NĐ 347/2026/NĐ-CP Phụ lục III (vd. `karaoke_entertainment`: `4 tầng` / `1.000 m²`).
  - Thêm hàm tính `statutoryObligations` (Phụ lục III NĐ 347/2026, Phụ lục I/II/VII NĐ 105/2025) gắn vào output của `build_appraisal_basis()`.
  - Tách bạch rõ `pcccHeight` vs `height` (nhà 1 tầng không nâng `pcccHeight` thành chiều cao đỉnh mái).
- `backend/app/rules_engine.py`:
  - Loại bỏ việc tự bịa `volume` khi để trống (`volume=None`/`0` -> giữ `0.0` và ghi chú thiếu thông số thay vì `1.800 m³`).
  - Sửa `stt=2, 4, 5, 9, 11, 12, 14, 15, 16, 17` đúng QCVN 06:2022 SĐ 1:2023, QCVN 10:2025/BCA Bảng A.1 & Bảng B.1, NĐ 105/2025/NĐ-CP.
  - Chuẩn hóa điều kiện ghi chú động cho `stt=11` (không hardcode `> 12m` hay `>= 5.000 m³` khi tiêu chí kích hoạt khác).
- `backend/app/services/session_service.py`:
  - Cập nhật `_build_appraisal_chat_message` (export thêm alias `format_appraisal_chat_summary` nếu cần) để nhóm 100% trạng thái của `checklist[1:]` không bỏ sót `"Cần xem xét"`, `"Bắt buộc trang bị"`, `"Bắt buộc thực hiện"`, `"Cần bổ sung hồ sơ"`, `"Lưu ý vận hành"`.

### 1.3. RAG, Document Parsing & Bundle Repair
- `backend/app/doc_extract.py`:
  - Sửa `convert_tcvn3_to_unicode`: thêm chốt chặn nhận diện Unicode tiếng Việt hợp lệ trước khi áp heuristic TCVN3 để không phá chữ hoa `Ê/Ì/È/Đ`.
  - Sửa `sanitize_text()` thay `\x07` bằng phân tách ô (`" | "` / `"\n"`) thay vì xóa rỗng; sửa `_clean_extracted_text()` nối dòng bằng khoảng trắng thay vì `""` và chuẩn hóa NFC + sửa khoảng trắng gãy dấu tiếng Việt PDF.
- `backend/app/qc_tc_bundle.json.gz`: Tái xây dựng/làm sạch toàn bộ 19 tài liệu (xóa sạch TCVN3 mojibake, tách bảng `doc_13`, chuẩn hóa NFC mục `2.2.8` trong `doc_5`).
- `backend/app/services/document_parser.py`:
  - Bổ sung chunking theo điều/mục đánh số (`2.2.8.`) cho QCVN/TCVN; giảm điểm/loại bỏ dòng Mục lục (TOC) có số trang ở cuối dòng; chuẩn hóa ranking để điều khoản nội dung thắng mục lục.
- `backend/app/services/rag_service.py`:
  - Tách luồng câu hỏi quy chuẩn đích danh (vd. `QCVN 02-2020`) để không ghép `building_guidance` của hồ sơ đang mở và không ép nạp `NĐ 105` / `QCVN 06` không liên quan.
  - Hỗ trợ trích xuất thông số kịch bản nội tuyến (inline scenario) trong chat (Bug 1: Kho Thới Lai) để gọi trực tiếp `build_appraisal_basis()` & `evaluate_appraisal()` ngay cả khi Gemini tắt/lỗi.
  - Phân tách kho thường vs kho xếp giá đỡ kệ cao (`không xếp kệ cao` không kích hoạt `TCVN 14496:2025`); cập nhật ngưỡng Karaoke trong `_get_building_type_pccc_guidance` từ `get_appraisal_threshold_summary()`.
  - Khử trùng citation theo mã văn bản đã chuẩn hóa (`QCVN 02:2020`).

### 1.4. Reports Layer
- `backend/app/docx_report.py` & `backend/app/pdf_report.py`:
  - Thiết lập khổ giấy A4 tường minh (`Mm(210)`, `Mm(297)`) và màu trạng thái đầy đủ cho các nhãn mới.
  - Tự động điền Mục IV danh mục căn cứ pháp lý từ `conclusions["appraisalBasis"]` + `checklist[*]["reference"]` (khử trùng, bỏ mục không xác định).

### 1.5. OCR Vision, Gemini Client & Global CORS/Error Handling
- `backend/app/ocr_vision.py`:
  - Viết `sanitize_gemini_schema(schema)` giải quyết `$ref`/`$defs` và xóa đệ quy `additionalProperties` & `default`, truyền dict sạch vào `GenerateContentConfig(response_schema=...)`.
  - Tối ưu ảnh sang JPEG nén hợp lý để tránh vượt giới hạn payload 20 MB; bổ sung fallback rasterizer PDF nếu thiếu Poppler.
- `backend/app/routers/ocr.py`:
  - Khử trùng lặp file upload trong `ocr_extract_drawing` dựa trên `(filename, sha256)` trước khi gọi single/multi OCR.
  - Trả mã lỗi rõ ràng thay vì gộp mọi lỗi vào một thông báo 502 mơ hồ.
- `backend/app/gemini_client.py`: Loại bỏ model không tồn tại (`gemini-3.5-flash`) khỏi danh sách fallback.
- `backend/app/main.py` (giữ `< 150` dòng): Đăng ký xử lý ngoại lệ toàn cục đảm bảo mọi phản hồi 500 vẫn đi qua/gắn header CORS cho `ALLOWED_ORIGINS`.

## 2. Phân rã Tầng Frontend (React + Vite + TypeScript)
- `frontend/src/features/project-specs/`: Bổ sung trường kho (`warehouseGoodsType`, `storageRackHeight`, chiều cao đỉnh mái `height`) và `commercialAreaRatio`; reset trường phụ lỗi thời (`floorFunctions`, `commercialDetails`, `hazardClass`) khi đổi loại công trình.
- `frontend/src/features/compliance/`: Đồng bộ bộ lọc trạng thái mới & biểu đồ tổng hợp khớp đúng số hạng mục.
- `frontend/src/features/chat/`: Sửa render badge citation tránh lộ raw `**`; sửa `ChatInput.tsx` chỉ xóa text sau khi gửi thành công (khôi phục khi lỗi).
- `frontend/src/utils/errorParser.ts` & `frontend/src/lib/api.ts`: Chuẩn hóa `TypeError("Failed to fetch")` / `TimeoutError` sang thông báo tiếng Việt thân thiện.
- `frontend/src/features/blueprint/hooks/useBlueprintOcr.ts`: Chỉ gửi `files` (bỏ append trùng `file`).
- `frontend/src/components/AiHealthIndicator.tsx` & `Sidebar.tsx`: Hiển thị trung thực trạng thái chưa ping và tách nhãn `"Nhà kho chứa hàng hóa"` khỏi `"Nhà kho xếp giá đỡ kệ cao"`.

## 3. Rủi ro & Giảm thiểu (Risk & Mitigation)
- **Hồi quy trên 111+ test hiện có & 3.000 kịch bản fuzz**: Mọi thay đổi trong `rules_engine.py` và `appraisal_basis.py` đều phải chạy lại toàn bộ `unittest discover` và `test_rules_fuzz.py`.
- **Tương thích Python 3.12 CI/CD**: Import tường minh `Any, Dict, List, Optional, Tuple, Union` từ `typing` trong mọi file mới/sửa.
- **Giữ sạch kiến trúc MVC**: Không dồn logic vào `main.py` (< 150 dòng) và không để file `.tsx` > 400 dòng.
