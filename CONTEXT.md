# Billing Point — Project Context & Change Tracking Document

## 1. Overview
**Billing Point** is a Clothing & Textile Retail POS & Billing application with both **Desktop (PySide6)** and **Web POS (FastAPI + Mobile LAN/HTTPS)** interfaces:
- **Desktop UI**: PySide6 + Qt Designer (`ui/main_window.ui`, `app/ui/main_window.py`, `app/ui/styles.qss` with `app/ui/chevron-down.svg` for visible dropdown arrows)
- **Web POS**: FastAPI (`web/server.py`) + responsive single-page UI (`web/static/index.html`) with mobile camera barcode scanning (`html5-qrcode`), toast notifications, and LAN/HTTPS support (`certs/`, `scripts/generate_ssl_cert.py`)
- **Database**: Local MySQL (`127.0.0.1:3306`) or SQLite via SQLAlchemy 2.0 + PyMySQL, with auto-migrations in `app/database.py` (`init_db`)
- **Change Tracking**: Every mutation to invoices, customers, products, variants, purchases, and sales returns writes an immutable `document_change_logs` row with field-level JSON diffs and before/after snapshots, and syncs into this `CONTEXT.md`.

## 2. Implemented Modules
1. **Fast Billing (POS) & Walk-in Manual Mode**: Barcode/SKU/name search (`Enter` quick-add, stock badges, click-outside dismiss), GST slabs (`0% / 5% / 12% / 18%`), item/bill discounts, split payments (`Cash / UPI / Card / Store Credit / Udhaar`), historical bill editing (`v1 -> v2`), **Fast Bill Manual Mode** (type manual item & manual customer name without adding to DB, stored via `Invoice.manual_customer_name`), 2"/3" thermal & A4/A5 receipts, and WhatsApp share.
2. **Product & Stock Management + Catalog Export/Import**: Category dropdown, `GST: 5%/12%/18%/0%` selector, brand/fabric/unit/size/colour, predefined barcode **Scan** + **Auto** + duplicate barcode warning, live design filter when typing Product Name, full **Edit** & **Delete** (blocked if used in invoices/purchases/returns), **Export Catalog (CSV)** & **Import Catalog (CSV)** with **`append`**, **`deduplicate`**, and **`full_load`** modes, plus Barcode PDF generation with **A0–A6, Letter, Thermal (50×25mm / 80×40mm)** page sizes, paper-aware column layouts, and predefined/custom **Width × Height (mm)** sticker sizes (`app/services/barcode_pdf_service.py`, `app/ui/barcode_dialog.py`).
3. **Purchase Entry**: Supplier master, purchase entry with automatic stock addition, Input GST credit tracking, supplier payment settlement, and supplier reminders.
4. **Returns & Exchange**: Single-item & multi-item Return/Exchange, invoice-filtered item dropdown, rapid-click save lock, duplicate return prevention, **Deduct from Udhaar vs. Cash Refund** choice (`deduct_from_udhaar` with bill-discount scaling and settlement breakdown on Return Bills), and table-row Print Bill.
5. **Customer Records & Udhaar**: Searchable 100+ customer directory, Add / **Edit** / **Delete** (blocked if customer has invoices/returns), Udhaar balance & installment settlement, customer-level & store-level Udhaar reminders, and CSV import/template.
6. **Dashboard, Reports & GST**: Today's Sales, Cash in Hand, **Today's UPI**, **Today's Card**, **Total Cash (All Time)**, **Today's Collected**, Total Udhaar Owed, Low Stock Alerts, sales/profit charts, item velocity, gross profit, and GSTR-1 / GSTR-3B summaries.

## 3. Environment & Verification Notes (For Next Session)
- **Test Suite**: Run `.\.venv\Scripts\python.exe -m pytest -v` (22 tests passing across `tests/test_billing_and_tracking.py`, `tests/test_ten_year_simulation.py`, and `tests/test_web_api.py`).
- **Database**: Local MySQL on `127.0.0.1:3306` (commands accessing live DB/tests require `BypassSandbox: true`). To seed 100 sample customers & demo bills, run `.\.venv\Scripts\python.exe -m scripts.seed_sample_data`.
- **Web Server Restart**: After pulling or editing Python files (`app/`, `web/server.py`), restart `uvicorn web.server:app` so backend changes take effect; refresh browser (`Ctrl+F5`) for `web/static/index.html` updates.

## 4. Live Change Tracking Log
<!-- CHANGE_LOG_START -->
_Last synced: 2026-12-09 17:21:51_

| Timestamp | Entity | Document Ref | Ver | Action | Actor | Summary |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-12-09 11:51:51 | invoice | INV-DEMO-005 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-005 for Rohan Textiles total=4725.00 (PAID) |
| 2026-12-09 11:51:51 | invoice | INV-DEMO-004 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-004 for Ananya Patel total=5437.88 (PAID) |
| 2026-12-09 11:51:51 | invoice | INV-DEMO-003 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-003 for Meera Boutique total=5586.00 (PAID) |
| 2026-12-09 11:51:51 | invoice | INV-DEMO-002 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-002 for Vikram Singh total=4936.64 (PAID) |
| 2026-12-09 11:51:51 | invoice | INV-DEMO-001 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-001 for Priya Sharma total=3832.50 (PAID) |
| 2026-12-09 11:51:51 | customer | CUST-0100 | v1 | CREATE | demo-seed | Created customer 'Shraddha Deshmukh' (9810000100) |
| 2026-12-09 11:51:51 | customer | CUST-0099 | v1 | CREATE | demo-seed | Created customer 'Sagar Mane' (9810000099) |
| 2026-12-09 11:51:51 | customer | CUST-0098 | v1 | CREATE | demo-seed | Created customer 'Rajesh Patil' (9810000098) |
| 2026-12-09 11:51:51 | customer | CUST-0097 | v1 | CREATE | demo-seed | Created customer 'Pankaj Gupta' (9810000097) |
| 2026-12-09 11:51:51 | customer | CUST-0096 | v1 | CREATE | demo-seed | Created customer 'Maya Chavan' (9810000096) |
| 2026-12-09 11:51:51 | customer | CUST-0095 | v1 | CREATE | demo-seed | Created customer 'Karan Mehta' (9810000095) |
| 2026-12-09 11:51:51 | customer | CUST-0094 | v1 | CREATE | demo-seed | Created customer 'Deepika Gokhale' (9810000094) |
| 2026-12-09 11:51:51 | customer | CUST-0093 | v1 | CREATE | demo-seed | Created customer 'Aditi Reddy' (9810000093) |
| 2026-12-09 11:51:51 | customer | CUST-0092 | v1 | CREATE | demo-seed | Created customer 'Tushar Sawant' (9810000092) |
| 2026-12-09 11:51:51 | customer | CUST-0091 | v1 | CREATE | demo-seed | Created customer 'Siddharth Kulkarni' (9810000091) |
| 2026-12-09 11:51:51 | customer | CUST-0090 | v1 | CREATE | demo-seed | Created customer 'Sameer Raut' (9810000090) |
| 2026-12-09 11:51:51 | customer | CUST-0089 | v1 | CREATE | demo-seed | Created customer 'Rashmi Pawar' (9810000089) |
| 2026-12-09 11:51:51 | customer | CUST-0088 | v1 | CREATE | demo-seed | Created customer 'Prachi Agarwal' (9810000088) |
| 2026-12-09 11:51:51 | customer | CUST-0087 | v1 | CREATE | demo-seed | Created customer 'Neha Jadhav' (9810000087) |
| 2026-12-09 11:51:51 | customer | CUST-0086 | v1 | CREATE | demo-seed | Created customer 'Kiran Nair' (9810000086) |
| 2026-12-09 11:51:51 | customer | CUST-0085 | v1 | CREATE | demo-seed | Created customer 'Diya Bhosale' (9810000085) |
| 2026-12-09 11:51:51 | customer | CUST-0084 | v1 | CREATE | demo-seed | Created customer 'Amruta Malhotra' (9810000084) |
| 2026-12-09 11:51:51 | customer | CUST-0083 | v1 | CREATE | demo-seed | Created customer 'Vaishali Gaikwad' (9810000083) |
| 2026-12-09 11:51:51 | customer | CUST-0082 | v1 | CREATE | demo-seed | Created customer 'Sonal Joshi' (9810000082) |
| 2026-12-09 11:51:51 | customer | CUST-0081 | v1 | CREATE | demo-seed | Created customer 'Sanjay Bansal' (9810000081) |
<!-- CHANGE_LOG_END -->
