# Billing Point — Retail POS & Udhaar Management (v1.0.0)

PySide6 Desktop + FastAPI Web POS application backed by MySQL 8.0 / SQLite with real-time sync, Udhaar & Supplier payment reminders, GST/Non-GST billing, Marathi & English UI, and automated backup & logging.

## Key Features
- **Fast Billing (POS)**: Barcode & instant autocomplete search, split payments (Cash / UPI / Card / Credit / Udhaar), historical bill editing, GST & Non-GST mode, Thermal (58mm/80mm) & A4/A5/A6 printing.
- **Products & Stock**: Custom/editable categories (Saree, Suit, Shirt, Jewellery, Makeup, Cosmetics, etc.), brand autocomplete, free-text unit types (`PCS`, `METRE`, `BOX`, `GM`, `ML`), barcode label PDF & Excel export.
- **Returns & Exchanges**: Single-item and multi-item return + exchange, configurable Store Credit vs Full Refund setting, duplicate/excess return prevention.
- **Customers & Suppliers**: Opening Udhaar CSV template & auto-mapped import, installment tracking, customer-level & store-level Udhaar reminders, and supplier/purchase payment reminders with 1-click **Reminded** cycle progression.
- **Bilingual UI (English / मराठी)**: Full Marathi translation with `Nirmala UI` / `Noto Sans Devanagari` font support.
- **Desktop-Only Administration**: Live Database Configuration (MySQL/SQLite), System & Web Log folder settings, and Scheduled / Manual Database Backups.

---

## Ubuntu Docker Setup Guide (Web POS + MySQL)

### 1. Install Docker & Docker Compose on Ubuntu
```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker $USER
newgrp docker
```

### 2. Clone Repository & Configure `.env`
```bash
git clone <your-repo-url> billing-point
cd billing-point
cp .env.example .env
```
Edit `.env` to set strong database passwords:
```env
APP_NAME=Billing Point
APP_ENV=production
DB_ROOT_PASSWORD=your_strong_root_password
DB_NAME=billing_point
DB_USER=billing_user
DB_PASSWORD=your_strong_db_password
DB_PORT=3306
WEB_PORT=8000
```

### 3. Build & Start Services on Ubuntu
```bash
mkdir -p logs/web backups
docker compose up -d --build mysql web
```
Optional (Adminer DB web UI on port `8080`):
```bash
docker compose up -d adminer
```

### 4. Verify Running Containers & Access
```bash
docker compose ps
docker compose logs -f web
```
- **Web POS**: `http://<ubuntu-server-ip>:8000`
- **MySQL**: `<ubuntu-server-ip>:3306`
- **Web Request Logs**: `./logs/web/web.log`

### 5. Useful Docker Operations
- **Run test suite inside Docker**:
  ```bash
  docker compose run --rm app python -m pytest -v
  ```
- **Backup MySQL database on Ubuntu**:
  ```bash
  docker exec billing_point_mysql mysqldump -u root -p"$DB_ROOT_PASSWORD" billing_point > backups/billing_point_$(date +%F_%H%M).sql
  ```
- **Update & Restart after `git pull`**:
  ```bash
  git pull
  docker compose up -d --build web
  ```

---

## Windows Desktop Setup (Local Development)

### 1. Start MySQL (Docker) or Use SQLite
```powershell
docker compose up -d mysql adminer
```

### 2. Run Desktop App
```powershell
.\.venv\Scripts\python.exe -m app.main
```

### 3. Run Web Server Locally
```powershell
.\.venv\Scripts\python.exe -m uvicorn web.server:app --host 0.0.0.0 --port 8000
```

### 4. Run Automated Tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
