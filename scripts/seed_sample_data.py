"""Seed realistic Clothing & Textile POS sample data into the configured database."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select

import app.database as db
from app.database import Base, init_db, session_scope
from app.models import Customer, Invoice
from app.services.billing_service import (
    BillingService,
    PosLineInput,
    PurchaseLineInput,
)
from app.services.change_tracker import sync_context_document


def seed_demo_data(*, reset: bool = False) -> None:
    """Populate Clothing & Textile products, customers, bills, purchases, and reminders."""
    if reset:
        Base.metadata.drop_all(bind=db.engine)
    init_db()
    with session_scope() as session:
        svc = BillingService(session, actor="demo-seed")

        # 1. Ensure rich clothing catalog & variants
        variants = {v.barcode: v for v in svc.search_variants("")}
        demo_catalog = [
            ("SAR-KAN-01", "Kanjeevaram Silk Saree", "Saree", "Nalli", "Pure Silk", "PCS", "5.00", "8901001001", "Free", "Maroon Gold", "3200.00", "4500.00", "12.00", "3.00"),
            ("SHRT-LIN-02", "Linen Formal Shirt", "Shirt", "Raymond", "Linen", "PCS", "12.00", "8901002001", "M", "White", "750.00", "1299.00", "18.00", "5.00"),
            ("SHRT-LIN-02", "Linen Formal Shirt", "Shirt", "Raymond", "Linen", "PCS", "12.00", "8901002002", "L", "Sky Blue", "750.00", "1299.00", "14.00", "5.00"),
            ("JEAN-DEN-03", "Slim Fit Denim Jeans", "Jeans", "Levis", "Cotton Denim", "PCS", "12.00", "8901003001", "32", "Indigo", "1100.00", "1899.00", "15.00", "4.00"),
            ("FAB-COT-04", "Printed Cotton Suit Fabric", "Fabric", "FabIndia", "Cotton", "METRE", "5.00", "8901004001", "44-inch", "Mustard Floral", "180.00", "320.00", "50.00", "10.00"),
            ("KUR-CHI-05", "Chikankari Kurta Set", "Suit", "Biba", "Georgette", "PCS", "5.00", "8901005001", "M", "Peach", "1100.00", "1950.00", "12.00", "3.00"),
            ("KUR-CHI-05", "Chikankari Kurta Set", "Suit", "Biba", "Georgette", "PCS", "5.00", "8901005002", "L", "Mint", "1100.00", "1950.00", "2.00", "3.00"),
            ("KID-ETH-06", "Kids Festive Kurta", "Kids Wear", "Manyavar", "Cotton Silk", "PCS", "12.00", "8901006001", "6-7Y", "Royal Blue", "650.00", "1199.00", "16.00", "4.00"),
            ("SAR-BAN-07", "Banarasi Organza Saree", "Saree", "Kalanjali", "Organza Silk", "PCS", "5.00", "8901007001", "Free", "Emerald Green", "2400.00", "3650.00", "9.00", "3.00"),
            ("FAB-VEL-08", "Embroidered Velvet Fabric", "Fabric", "Raymond", "Velvet", "METRE", "5.00", "8901008001", "54-inch", "Wine", "350.00", "620.00", "28.00", "8.00"),
        ]
        for sku, name, cat, brand, fabric, unit, gst, bc, size, col, cost, price, stock, min_s in demo_catalog:
            if bc not in variants:
                variants[bc] = svc.create_product_with_variant(
                    sku=sku,
                    name=name,
                    category=cat,
                    brand=brand,
                    fabric=fabric,
                    unit_type=unit,
                    gst_rate=Decimal(gst),
                    barcode=bc,
                    size=size,
                    colour=col,
                    purchase_price=Decimal(cost),
                    selling_price=Decimal(price),
                    stock_qty=Decimal(stock),
                    min_stock_level=Decimal(min_s),
                )

        # 2. Ensure sample customers with realistic Udhaar & reminder settings
        existing_phones = {c.phone: c for c in svc.list_customers()}
        today = date.today()
        demo_customers = [
            ("Priya Sharma", "9876543210", None, Decimal("0.00"), True, None, None, None),
            ("Rohan Textiles", "9820012345", "24AAACR1234F1Z5", Decimal("3200.00"), True, 5, today, "Promised to clear today"),
            ("Ananya Patel", "9898011223", None, Decimal("1450.00"), True, 7, today + timedelta(days=4), "Follow up on Friday"),
            ("Vikram Singh", "9765432109", None, Decimal("0.00"), True, None, None, None),
            ("Meera Boutique", "9811223344", "07AAACM4433B1Z9", Decimal("2100.00"), False, None, None, "Paused per request"),
        ]
        first_names = [
            "Aarav", "Aditi", "Akash", "Amruta", "Anjali", "Arjun", "Bhavna", "Chetan",
            "Deepika", "Devendra", "Diya", "Gaurav", "Harsha", "Ishaan", "Jaya", "Karan",
            "Kavita", "Kiran", "Komal", "Laxmi", "Madhuri", "Manish", "Maya", "Meenakshi",
            "Neha", "Nikhil", "Nisha", "Omkar", "Pallavi", "Pankaj", "Pooja", "Prachi",
            "Pranav", "Prashant", "Radhika", "Rahul", "Rajesh", "Ramesh", "Rashmi", "Rekha",
            "Ritu", "Rohit", "Rupali", "Sagar", "Sakshi", "Sameer", "Sandhya", "Sanjay",
            "Sapna", "Sarika", "Shraddha", "Shreya", "Siddharth", "Sneha", "Sonal", "Sunita",
            "Suresh", "Swati", "Tanvi", "Tushar", "Umesh", "Vaishali", "Varun", "Vidya", "Yogesh",
        ]
        last_names = [
            "Deshmukh", "Kulkarni", "Joshi", "Patil", "Pawar", "Shinde", "Chavan", "Jadhav",
            "More", "Gokhale", "Bhosale", "Kadam", "Sawant", "Gaikwad", "Mane", "Raut",
            "Bansal", "Gupta", "Agarwal", "Verma", "Mehta", "Nair", "Iyer", "Reddy", "Malhotra",
        ]
        while len(demo_customers) < 100:
            idx = len(demo_customers) + 1
            fn = first_names[(idx * 7) % len(first_names)]
            ln = last_names[(idx * 11) % len(last_names)]
            phone = f"98{10000000 + idx:08d}"
            has_udhaar = (idx % 3 != 0)
            op_udh = Decimal(str(((idx * 175) % 4500) + 150)) if has_udhaar else Decimal("0.00")
            rem_on = (idx % 5 != 0)
            rem_days = 7 if idx % 2 == 0 else 5
            next_dt = today + timedelta(days=(idx % 9) - 2) if (has_udhaar and rem_on) else None
            rem_note = f"Sample reminder #{idx}" if next_dt else None
            gstin = f"27AAACS{1000 + idx:04d}F1Z5" if idx % 10 == 0 else None
            demo_customers.append(
                (f"{fn} {ln}", phone, gstin, op_udh, rem_on, rem_days if rem_on else None, next_dt, rem_note)
            )
        for cname, phone, gstin, op_udh, rem_on, rem_days, next_dt, rem_note in demo_customers:
            if phone not in existing_phones:
                existing_phones[phone] = svc.create_customer(
                    name=cname,
                    phone=phone,
                    gstin=gstin,
                    opening_udhaar=op_udh,
                    udhaar_reminder_enabled=rem_on,
                    udhaar_reminder_days=rem_days,
                    next_reminder_date=next_dt,
                    reminder_note=rem_note,
                )

        # 3. Ensure multi-day sample invoices for 7-day Sales Trend Chart
        existing_inv_nos = set(session.scalars(select(Invoice.invoice_number)))
        sample_bills = [
            (
                "INV-DEMO-001",
                existing_phones["9876543210"].id,
                today - timedelta(days=5),
                [PosLineInput(variant_id=variants["8901007001"].id, quantity=Decimal("1.00"))],
                Decimal("0.00"),
                Decimal("3832.50"),
                Decimal("0.00"),
                Decimal("0.00"),
            ),
            (
                "INV-DEMO-002",
                existing_phones["9765432109"].id,
                today - timedelta(days=4),
                [
                    PosLineInput(variant_id=variants["8901002001"].id, quantity=Decimal("2.00")),
                    PosLineInput(variant_id=variants["8901003001"].id, quantity=Decimal("1.00")),
                ],
                Decimal("100.00"),
                Decimal("2000.00"),
                Decimal("2936.64"),
                Decimal("0.00"),
            ),
            (
                "INV-DEMO-003",
                existing_phones["9811223344"].id,
                today - timedelta(days=3),
                [
                    PosLineInput(variant_id=variants["8901008001"].id, quantity=Decimal("6.00")),
                    PosLineInput(variant_id=variants["8901004001"].id, quantity=Decimal("5.00")),
                ],
                Decimal("0.00"),
                Decimal("0.00"),
                Decimal("0.00"),
                Decimal("5586.00"),
            ),
            (
                "INV-DEMO-004",
                existing_phones["9898011223"].id,
                today - timedelta(days=2),
                [
                    PosLineInput(variant_id=variants["8901005001"].id, quantity=Decimal("2.00")),
                    PosLineInput(variant_id=variants["8901006001"].id, quantity=Decimal("1.00")),
                ],
                Decimal("0.00"),
                Decimal("2500.00"),
                Decimal("2937.88"),
                Decimal("0.00"),
            ),
            (
                "INV-DEMO-005",
                existing_phones["9820012345"].id,
                today - timedelta(days=1),
                [PosLineInput(variant_id=variants["8901001001"].id, quantity=Decimal("1.00"))],
                Decimal("0.00"),
                Decimal("1725.00"),
                Decimal("3000.00"),
                Decimal("0.00"),
            ),
            (
                "INV-DEMO-006",
                existing_phones["9765432109"].id,
                today,
                [
                    PosLineInput(variant_id=variants["8901003001"].id, quantity=Decimal("2.00")),
                    PosLineInput(variant_id=variants["8901005002"].id, quantity=Decimal("1.00")),
                ],
                Decimal("150.00"),
                Decimal("3000.00"),
                Decimal("2500.00"),
                Decimal("0.00"),
            ),
        ]

        created_count = 0
        for inv_no, cust_id, inv_date, lines, disc, cash, upi, card in sample_bills:
            if inv_no not in existing_inv_nos:
                svc.create_pos_invoice(
                    invoice_number=inv_no,
                    customer_id=cust_id,
                    lines=lines,
                    bill_discount=disc,
                    paid_cash=cash,
                    paid_upi=upi,
                    paid_card=card,
                    issue_date=inv_date,
                )
                created_count += 1

        sync_context_document(session)
        print(
            f"Seeded {created_count} new multi-day invoices, "
            f"{len(variants)} total variants, {len(existing_phones)} customers!"
        )


if __name__ == "__main__":
    import sys

    seed_demo_data(reset="--reset" in sys.argv)
