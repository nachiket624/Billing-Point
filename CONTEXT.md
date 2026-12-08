# Billing Point — Project Context & Change Tracking Document

## 1. Overview
**Billing Point** is a Clothing & Textile Retail POS & Billing desktop application built with:
- **UI**: PySide6 + Qt Designer (`ui/main_window.ui` loaded via `QUiLoader` or compiled via `scripts/compile_ui.py`)
- **Database**: MySQL 8.0 (`docker-compose.yml` + `docker/mysql/init/01_schema.sql`) via SQLAlchemy 2.0 + PyMySQL
- **Change Tracking**: Every mutation to invoices, customers, products, variants, purchases, and sales returns writes an immutable `document_change_logs` row with field-level JSON diffs and before/after snapshots, and can sync directly into this `CONTEXT.md`.

## 2. Implemented Modules
1. **Fast Billing (POS)**: Barcode/SKU/name search, GST slabs (5% / 12% / 18%), item-wise & bill-wise discounts, split payments (Cash / UPI / Card / Store Credit / Udhaar), 2"/3" thermal receipt formatting, and WhatsApp bill sharing.
2. **Product & Stock Management**: Category, brand, fabric, `PCS` & `METRE` units, size/colour variants with barcodes, barcode price label formatting, live stock deduction, and low-stock alerts.
3. **Purchase Entry**: Supplier master, purchase entry with automatic stock addition, Input GST credit tracking, and supplier payable balances.
4. **Returns & Exchange**: Sales return to Store Credit and size/colour Exchange with automatic stock adjustments.
5. **Customer Records & Udhaar**: Mobile number indexing, purchase history, Udhaar balance & payment settlement.
6. **Reports & GST**: Daily sales & cash in hand, top-selling & dead stock, category/brand sales, gross profit report, and GSTR-1 & GSTR-3B summaries.

## 3. Live Change Tracking Log
<!-- CHANGE_LOG_START -->
_Last synced: 2026-12-08 20:25:40_

| Timestamp | Entity | Document Ref | Ver | Action | Actor | Summary |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-12-08 14:55:40 | invoice | INV-DEMO-005 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-005 for Rohan Textiles total=4725.00 (PAID) |
| 2026-12-08 14:55:40 | invoice | INV-DEMO-004 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-004 for Ananya Patel total=5437.88 (PAID) |
| 2026-12-08 14:55:40 | invoice | INV-DEMO-003 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-003 for Meera Boutique total=5586.00 (PAID) |
| 2026-12-08 14:55:40 | invoice | INV-DEMO-002 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-002 for Vikram Singh total=4936.64 (PAID) |
| 2026-12-08 14:55:40 | invoice | INV-DEMO-001 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-001 for Priya Sharma total=3832.50 (PAID) |
| 2026-12-08 14:55:40 | customer | CUST-0100 | v1 | CREATE | demo-seed | Created customer 'Shraddha Deshmukh' (9810000100) |
| 2026-12-08 14:55:40 | customer | CUST-0099 | v1 | CREATE | demo-seed | Created customer 'Sagar Mane' (9810000099) |
| 2026-12-08 14:55:40 | customer | CUST-0098 | v1 | CREATE | demo-seed | Created customer 'Rajesh Patil' (9810000098) |
| 2026-12-08 14:55:40 | customer | CUST-0097 | v1 | CREATE | demo-seed | Created customer 'Pankaj Gupta' (9810000097) |
| 2026-12-08 14:55:40 | customer | CUST-0096 | v1 | CREATE | demo-seed | Created customer 'Maya Chavan' (9810000096) |
| 2026-12-08 14:55:40 | customer | CUST-0095 | v1 | CREATE | demo-seed | Created customer 'Karan Mehta' (9810000095) |
| 2026-12-08 14:55:40 | customer | CUST-0094 | v1 | CREATE | demo-seed | Created customer 'Deepika Gokhale' (9810000094) |
| 2026-12-08 14:55:40 | customer | CUST-0093 | v1 | CREATE | demo-seed | Created customer 'Aditi Reddy' (9810000093) |
| 2026-12-08 14:55:40 | customer | CUST-0092 | v1 | CREATE | demo-seed | Created customer 'Tushar Sawant' (9810000092) |
| 2026-12-08 14:55:40 | customer | CUST-0091 | v1 | CREATE | demo-seed | Created customer 'Siddharth Kulkarni' (9810000091) |
| 2026-12-08 14:55:40 | customer | CUST-0090 | v1 | CREATE | demo-seed | Created customer 'Sameer Raut' (9810000090) |
| 2026-12-08 14:55:40 | customer | CUST-0089 | v1 | CREATE | demo-seed | Created customer 'Rashmi Pawar' (9810000089) |
| 2026-12-08 14:55:40 | customer | CUST-0088 | v1 | CREATE | demo-seed | Created customer 'Prachi Agarwal' (9810000088) |
| 2026-12-08 14:55:40 | customer | CUST-0087 | v1 | CREATE | demo-seed | Created customer 'Neha Jadhav' (9810000087) |
| 2026-12-08 14:55:40 | customer | CUST-0086 | v1 | CREATE | demo-seed | Created customer 'Kiran Nair' (9810000086) |
| 2026-12-08 14:55:40 | customer | CUST-0085 | v1 | CREATE | demo-seed | Created customer 'Diya Bhosale' (9810000085) |
| 2026-12-08 14:55:40 | customer | CUST-0084 | v1 | CREATE | demo-seed | Created customer 'Amruta Malhotra' (9810000084) |
| 2026-12-08 14:55:40 | customer | CUST-0083 | v1 | CREATE | demo-seed | Created customer 'Vaishali Gaikwad' (9810000083) |
| 2026-12-08 14:55:40 | customer | CUST-0082 | v1 | CREATE | demo-seed | Created customer 'Sonal Joshi' (9810000082) |
| 2026-12-08 14:55:40 | customer | CUST-0081 | v1 | CREATE | demo-seed | Created customer 'Sanjay Bansal' (9810000081) |
<!-- CHANGE_LOG_END -->
