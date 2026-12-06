<<<<<<< HEAD
# Billing-Point
=======
# Billing Point — Clothing & Textile POS

PySide6 + Qt Designer desktop billing software backed by Dockerized MySQL 8.0 with built-in document change tracking (`document_change_logs` + `CONTEXT.md` sync).

## Quick Start

### 1. Start MySQL & Adminer with Docker
```powershell
docker compose up -d mysql adminer
```
- MySQL runs on `127.0.0.1:3306` (`billing_point` database, seeded automatically from `docker/mysql/init/01_schema.sql`).
- Adminer DB UI runs on `http://localhost:8080`.

### 2. Activate Virtual Environment & Run Desktop App
```powershell
.\.venv\Scripts\python.exe -m app.main
```

### 3. Edit UI in Qt Designer
Open `ui/main_window.ui` in Qt Designer (`pyside6-designer` or PyQt Designer). The app loads `ui/main_window.ui` dynamically via `QUiLoader`, or you can compile it inside Docker/Linux using `python scripts/compile_ui.py`.

### 4. Run Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
>>>>>>> 2055250 (Add Billing Point POS with Desktop/Web sync, GST/Non-GST, Udhaar ledger, A6 print, and analytics)
