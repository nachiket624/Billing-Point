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
_Last synced: 2026-12-08 00:13:27_

| Timestamp | Entity | Document Ref | Ver | Action | Actor | Summary |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-12-07 18:43:27 | invoice | INV-DEMO-005 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-005 for Rohan Textiles total=4725.00 (PAID) |
| 2026-12-07 18:43:27 | invoice | INV-DEMO-004 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-004 for Ananya Patel total=5437.88 (PAID) |
| 2026-12-07 18:43:27 | invoice | INV-DEMO-003 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-003 for Meera Boutique total=5586.00 (PAID) |
| 2026-12-07 18:43:27 | invoice | INV-DEMO-002 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-002 for Vikram Singh total=4936.64 (PAID) |
| 2026-12-07 18:43:27 | invoice | INV-DEMO-001 | v1 | CREATE | demo-seed | POS Bill INV-DEMO-001 for Priya Sharma total=3832.50 (PAID) |
| 2026-12-07 18:43:27 | customer | CUST-0005 | v1 | CREATE | demo-seed | Created customer 'Meera Boutique' (9811223344) |
| 2026-12-07 18:43:27 | customer | CUST-0004 | v1 | CREATE | demo-seed | Created customer 'Vikram Singh' (9765432109) |
| 2026-12-07 18:43:27 | customer | CUST-0003 | v1 | CREATE | demo-seed | Created customer 'Ananya Patel' (9898011223) |
| 2026-12-07 18:43:27 | customer | CUST-0002 | v1 | CREATE | demo-seed | Created customer 'Rohan Textiles' (9820012345) |
| 2026-12-07 18:43:27 | customer | CUST-0001 | v1 | CREATE | demo-seed | Created customer 'Priya Sharma' (9876543210) |
| 2026-12-07 18:43:27 | variant | 8901008001 | v1 | CREATE | demo-seed | Added variant 8901008001 (54-inch/Wine) stock=28.00 |
| 2026-12-07 18:43:27 | product | FAB-VEL-08 | v1 | CREATE | demo-seed | Created product FAB-VEL-08 (Embroidered Velvet Fabric, METRE) |
| 2026-12-07 18:43:27 | variant | 8901007001 | v1 | CREATE | demo-seed | Added variant 8901007001 (Free/Emerald Green) stock=9.00 |
| 2026-12-07 18:43:27 | product | SAR-BAN-07 | v1 | CREATE | demo-seed | Created product SAR-BAN-07 (Banarasi Organza Saree, PCS) |
| 2026-12-07 18:43:27 | variant | 8901006001 | v1 | CREATE | demo-seed | Added variant 8901006001 (6-7Y/Royal Blue) stock=16.00 |
| 2026-12-07 18:43:27 | product | KID-ETH-06 | v1 | CREATE | demo-seed | Created product KID-ETH-06 (Kids Festive Kurta, PCS) |
| 2026-12-07 18:43:27 | variant | 8901005002 | v1 | CREATE | demo-seed | Added variant 8901005002 (L/Mint) stock=2.00 |
| 2026-12-07 18:43:27 | variant | 8901005001 | v1 | CREATE | demo-seed | Added variant 8901005001 (M/Peach) stock=12.00 |
| 2026-12-07 18:43:27 | product | KUR-CHI-05 | v1 | CREATE | demo-seed | Created product KUR-CHI-05 (Chikankari Kurta Set, PCS) |
| 2026-12-07 18:43:27 | variant | 8901004001 | v1 | CREATE | demo-seed | Added variant 8901004001 (44-inch/Mustard Floral) stock=50.00 |
| 2026-12-07 18:43:27 | product | FAB-COT-04 | v1 | CREATE | demo-seed | Created product FAB-COT-04 (Printed Cotton Suit Fabric, METRE) |
| 2026-12-07 18:43:27 | variant | 8901003001 | v1 | CREATE | demo-seed | Added variant 8901003001 (32/Indigo) stock=15.00 |
| 2026-12-07 18:43:27 | product | JEAN-DEN-03 | v1 | CREATE | demo-seed | Created product JEAN-DEN-03 (Slim Fit Denim Jeans, PCS) |
| 2026-12-07 18:43:27 | variant | 8901002002 | v1 | CREATE | demo-seed | Added variant 8901002002 (L/Sky Blue) stock=14.00 |
| 2026-12-07 18:43:27 | variant | 8901002001 | v1 | CREATE | demo-seed | Added variant 8901002001 (M/White) stock=18.00 |
<!-- CHANGE_LOG_END -->
