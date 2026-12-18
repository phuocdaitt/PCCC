# Danh sách Đầu việc Triển khai: Khắc phục 10 Lỗi QA PCCC v3 (`qa_feedback_v3`)

## Giai đoạn 1: SDD & TDD RED (`tdd-verifier`)
- [x] **Task 0.1**: Tạo tài liệu đặc tả `specs/qa_feedback_v3/spec.md`, `plan.md`, `tasks.md` kèm Truth Table T1–T10.
- [x] **Task 0.2**: Viết bộ test TDD RED `backend/tests/test_qa_feedback_v3.py` phủ kín 10 kịch bản T1–T10 (kế thừa trực tiếp `unittest.TestCase`, tường minh `typing` cho Python 3.12).
- [x] **Task 0.3**: Chạy `unittest` trên `test_qa_feedback_v3.py` xác nhận FAIL (RED) trước khi chạm mã nguồn sản xuất (`Ran 10 tests — FAILED (failures=10)`).

## Giai đoạn 2: Sửa lỗi Backend & Data (Song song theo module)
- [x] **Task 1 (Bug 3, 5, 6, 7 — Rules & Appraisal)**:
  - Tệp: `backend/app/schemas_project.py`, `backend/app/db_models.py`, `backend/app/appraisal_basis.py`, `backend/app/rules_engine.py`, `backend/app/services/session_service.py`
  - Tiêu chí: Pass T3, T5, T6, T7 và không phá vỡ `test_rules_fuzz.py`.
- [x] **Task 2 (Bug 2 — Encoding & Legal Bundle)**:
  - Tệp: `backend/app/doc_extract.py`, `backend/app/qc_tc_bundle.json.gz`
  - Tiêu chí: Pass T2 (0 mojibake, 0 chuỗi dính bảng `doc_13`, sạch NFC `doc_5` mục 2.2.8, bảo vệ Unicode sạch).
- [x] **Task 3 (Bug 1 & Bug 9 — RAG & Chat Pipeline)**:
  - Tệp: `backend/app/services/document_parser.py`, `backend/app/services/rag_service.py`, `backend/app/routers/chat.py`, `backend/app/gemini_client.py`
  - Tiêu chí: Pass T1 và T9 (trên cả nhánh deterministic khi Gemini tắt/mock).
- [x] **Task 4 (Bug 4 — Word/PDF Reports)**:
  - Tệp: `backend/app/docx_report.py`, `backend/app/pdf_report.py`
  - Tiêu chí: Pass T4 (A4 210×297 mm, đồng nhất trạng thái checklist & mục 17, Mục IV đầy đủ căn cứ).
- [x] **Task 5 (Bug 8 & Bug 10 — CORS 500 & OCR Vision)**:
  - Tệp: `backend/app/main.py`, `backend/app/ocr_vision.py`, `backend/app/routers/ocr.py`
  - Tiêu chí: Pass T8 và T10 (`sanitize_gemini_schema` sạch `additionalProperties`/`default`, khử trùng lặp file `files`+`file`, 500 giữ CORS).

## Giai đoạn 3: Sửa lỗi Frontend UI/UX
- [x] **Task 6 (UI Sync — Specs, Chat, OCR, Error Handling)**:
  - Tệp: `frontend/src/features/project-specs/*`, `frontend/src/features/compliance/*`, `frontend/src/features/chat/*`, `frontend/src/features/blueprint/hooks/useBlueprintOcr.ts`, `frontend/src/utils/errorParser.ts`, `frontend/src/lib/api.ts`, `frontend/src/components/AiHealthIndicator.tsx`, `frontend/src/components/Sidebar.tsx`
  - Tiêu chí: `npm --prefix frontend run lint` (0 lỗi) & `npm --prefix frontend run build` (PASS), mọi file `.tsx` < 400 dòng.

## Giai đoạn 4: Nghiệm thu Toàn diện (TDD GREEN & Verification Loop)
- [x] **Task 7**: Chạy `backend/tests/test_qa_feedback_v3.py` -> PASS 10/10.
- [x] **Task 8**: Chạy toàn bộ `unittest discover -s backend/tests -p "test_*.py" -v` (121/121 PASS), `test_rules_fuzz.py` (3,000/3,000 PASS), `npm --prefix frontend run lint` (0 lỗi), `npm --prefix frontend run build` (PASS), và đồng bộ `graphify update .` (1,652 nodes, 3,568 edges).
