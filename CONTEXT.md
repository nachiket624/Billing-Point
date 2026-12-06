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
_Last synced: 2026-12-06 00:18:24_

| Timestamp | Entity | Document Ref | Ver | Action | Actor | Summary |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-12-05 18:44:56 | variant | 8901007001 | v2 | UPDATE | admin | Updated stock for Banarasi Organza Saree (Free/Emerald Green): 6.00 -> 6.00 |
| 2026-12-05 18:41:57 | variant |  | v2 | UPDATE | admin | Updated stock for sadi (Free/Default): 0.00 -> 5.00 |
| 2026-12-05 18:20:20 | store_settings | STORE-SETTINGS | v3 | UPDATE | admin | Updated store settings for 'Billing Point Textiles' |
| 2026-12-05 18:19:45 | store_settings | STORE-SETTINGS | v2 | UPDATE | admin | Updated store settings for 'Billing Point Textiles' |
| 2026-12-05 18:14:27 | store_settings | STORE-SETTINGS | v1 | UPDATE | admin | Updated store settings for 'Billing Point Textiles' |
| 2026-12-05 18:08:57 | invoice | INV-2026-0010 | v1 | CREATE | admin | POS Bill INV-2026-0010 for Ananya Patel total=11760.00 (PARTIAL) |
| 2026-12-05 18:04:55 | invoice | INV-DEMO-006 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-006 for Vikram Singh total=6151.26 (PARTIAL) |
| 2026-12-05 18:04:55 | invoice | INV-DEMO-005 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-005 for Rohan Textiles total=4725.00 (PAID) |
| 2026-12-05 18:04:55 | invoice | INV-DEMO-004 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-004 for Ananya Patel total=5437.88 (PAID) |
| 2026-12-05 18:04:55 | invoice | INV-DEMO-003 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-003 for Meera Boutique total=5586.00 (PAID) |
| 2026-12-05 18:04:55 | invoice | INV-DEMO-002 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-002 for Vikram Singh total=4936.64 (PAID) |
| 2026-12-05 18:04:55 | invoice | INV-DEMO-001 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-001 for Priya Sharma total=3832.50 (PAID) |
| 2026-12-05 18:04:55 | customer | CUST-0006 | v1 | CREATE | demo-seed | Created customer 'Meera Boutique' (9811223344) |
| 2026-12-05 18:04:55 | customer | CUST-0005 | v1 | CREATE | demo-seed | Created customer 'Vikram Singh' (9765432109) |
| 2026-12-05 18:04:55 | variant | 8901008001 | v1 | CREATE | demo-seed | Added variant 8901008001 (54-inch/Wine) stock=28.00 |
| 2026-12-05 18:04:55 | product | FAB-VEL-08 | v1 | CREATE | demo-seed | Created product FAB-VEL-08 (Embroidered Velvet Fabric, METRE) |
| 2026-12-05 18:04:55 | variant | 8901007001 | v1 | CREATE | demo-seed | Added variant 8901007001 (Free/Emerald Green) stock=9.00 |
| 2026-12-05 18:04:55 | product | SAR-BAN-07 | v1 | CREATE | demo-seed | Created product SAR-BAN-07 (Banarasi Organza Saree, PCS) |
| 2026-12-05 18:01:56 | variant |  | v1 | CREATE | admin | Added variant  (Free/Default) stock=0.00 |
| 2026-12-05 18:01:56 | product |  | v1 | CREATE | admin | Created product  (sadi, PCS) |
| 2026-12-05 17:37:25 | sales_return | RET-2026-0001 | v1 | CREATE | demo-seed | RETURN_CREDIT RET-2026-0001 on INV-2026-0003 (credit=1342.88) |
| 2026-12-05 17:37:25 | purchase | PUR-2026-0001 | v1 | CREATE | demo-seed | Purchase PUR-2026-0001 from Raymond Wholesale Hub total=8288.00 (Input GST=888.00) |
| 2026-12-05 17:37:25 | invoice | INV-2026-0003 | v1 | CREATE | demo-seed | POS Bill INV-2026-0003 for Ananya Patel total=2518.88 (PARTIAL) |
| 2026-12-05 17:37:25 | invoice | INV-2026-0002 | v1 | CREATE | demo-seed | POS Bill INV-2026-0002 for Rohan Textiles total=4836.64 (PAID) |
| 2026-12-05 17:37:25 | invoice | INV-2026-0001 | v1 | CREATE | demo-seed | POS Bill INV-2026-0001 for Priya Sharma total=6772.50 (PAID) |
<!-- CHANGE_LOG_END -->
