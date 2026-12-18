# Triển khai online (Netlify + Vercel + Neon)

| Thành phần | Nền tảng | Cấu hình |
|---|---|---|
| Frontend React/Vite | Netlify (`pccc-phuocdai.netlify.app`) | `netlify.toml` (base `frontend`) |
| Backend FastAPI | Vercel (`pccc-api-phuocdai.vercel.app`), Root Directory = `backend` | `backend/vercel.json`, `backend/api/index.py` |
| PostgreSQL | Neon (tạo từ Vercel Storage), biến `DATABASE_URL` | `backend/app/db.py` tự xử lý `sslmode`, `channel_binding`, `-pooler` |

## Biến môi trường backend (Vercel)
- `DATABASE_URL`: do tích hợp Neon tự thêm.
- `JWT_SECRET` (≥ 32 ký tự), `PCCC_ADMIN_PASSWORD` (≥ 10 ký tự, có chữ và số), `GEMINI_API_KEY`.
- `NODE_ENV=production`, `PCCC_ALLOWED_ORIGINS=https://pccc-phuocdai.netlify.app`, `GEMINI_MODELS`, `JWT_EXPIRE_MINUTES=120`.

## Realtime
- Mọi request ghi thành công (POST/PUT/DELETE) trên `/api/documents`, `/api/auth/users`, `/api/sessions`, `/api/chat`, `/api/ocr` được ghi vào bảng `realtime_events`.
- Trình duyệt giữ kết nối SSE `/api/realtime/stream?since=<id>`; máy chủ đọc bảng mỗi 2 giây, đẩy sự kiện, đóng sau 240 giây và client tự nối lại từ id cuối, không mất sự kiện.
- Client (`frontend/src/lib/realtime.ts`) tự tải lại văn bản, hồ sơ, danh sách tài khoản khi nhận sự kiện từ người dùng/tab khác.

## Giới hạn khi chạy serverless
- File gốc tải lên chỉ lưu tạm ở `/tmp`; nội dung văn bản đã bóc tách vẫn nằm trong PostgreSQL.
- OCR file PDF dùng `pypdfium2` (không có poppler trên Vercel).
