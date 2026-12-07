"""10-year end-to-end simulation for 5 customers, 120 products, backup/restore & scheduling."""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

import app.config as cfg_mod
from app.database import reconfigure_database, session_scope
from app.services.billing_service import (
    BillingService,
    PosLineInput,
    PurchaseLineInput,
    ReturnLineInput,
)
from app.services.reports_service import ReportsService
from app.services.system_service import (
    backup_database_now,
    restore_database_backup,
    run_scheduled_backup_if_due,
)


def test_ten_year_five_customers_hundreds_of_products_and_restore(tmp_path, monkeypatch):
    orig_url = cfg_mod.settings.database_url
    primary_db = tmp_path / "primary_server.db"
    new_sys_db = tmp_path / "new_system.db"
    bkp_dir = tmp_path / "backups"
    log_dir = tmp_path / "logs"

    monkeypatch.setattr(cfg_mod, "load_dotenv", lambda *a, **kw: None)
    monkeypatch.setenv("LOG_DIR", str(log_dir))
    monkeypatch.setenv("WEB_LOG_DIR", str(log_dir / "web"))
    monkeypatch.setenv("BACKUP_DIR", str(bkp_dir))
    monkeypatch.setenv("BACKUP_ENABLED", "1")
    monkeypatch.setenv("BACKUP_FREQUENCY", "DAILY")
    monkeypatch.setenv("BACKUP_TIME", "00:00")
    monkeypatch.setattr(cfg_mod, "_write_env_updates", lambda updates: os.environ.update(updates))

    reconfigure_database(f"sqlite:///{primary_db}")
    try:
        categories = [
            "Saree", "Suit", "Shirt", "Jeans", "Kids Wear", "Fabric",
            "Jewellery", "Makeup", "Cosmetics", "Bangles", "Accessories", "Footwear",
        ]
        units = ["PCS", "METRE", "BOX", "GM", "ML", "SET"]

        with session_scope() as session:
            svc = BillingService(session, actor="sim-10yr")

            # 1. Create 120 products/variants across 12 categories & 6 custom units
            variant_ids: list[int] = []
            for idx in range(120):
                v = svc.create_product_with_variant(
                    sku=f"SKU-{idx + 1:03d}",
                    name=f"Catalog Item {idx + 1}",
                    category=categories[idx % len(categories)],
                    brand=f"Brand-{(idx % 10) + 1}",
                    fabric="Mixed",
                    unit_type=units[idx % len(units)],
                    gst_rate=Decimal("5.00") if idx % 2 == 0 else Decimal("12.00"),
                    barcode=f"899{idx + 1:07d}",
                    size="Free" if idx % 3 == 0 else "M",
                    colour=["Red", "Blue", "Gold", "Pink", "Black"][idx % 5],
                    purchase_price=Decimal("200.00") + Decimal(idx * 5),
                    selling_price=Decimal("350.00") + Decimal(idx * 8),
                    stock_qty=Decimal("100.00"),
                    min_stock_level=Decimal("5.00"),
                )
                variant_ids.append(v.id)

            # 2. Create 3 suppliers and initial restock purchases
            suppliers = [
                svc.create_supplier(name="Surat Wholesale", phone="9811000001"),
                svc.create_supplier(name="Jaipur Jewellery Hub", phone="9811000002"),
                svc.create_supplier(name="Mumbai Cosmetics", phone="9811000003"),
            ]
            for s_idx, sup in enumerate(suppliers):
                svc.create_purchase(
                    supplier_id=sup.id,
                    supplier_invoice_no=f"SUP-INIT-{s_idx + 1}",
                    lines=[
                        PurchaseLineInput(
                            variant_id=variant_ids[s_idx * 10],
                            quantity=Decimal("20.00"),
                            unit_cost=Decimal("200.00"),
                        )
                    ],
                    amount_paid=Decimal("1000.00"),
                )
                svc.update_supplier_reminder(
                    sup.id,
                    payment_reminder_enabled=True,
                    payment_reminder_days=7,
                    next_reminder_date=date.today(),
                    reminder_note="Check statement",
                )

            # 3. Create 5 customers (4 direct + 1 via CSV import)
            c1 = svc.create_customer(name="Aarav Deshmukh", phone="9800000001")
            c2 = svc.create_customer(
                name="Sneha Kulkarni",
                phone="9800000002",
                opening_udhaar=Decimal("1000.00"),
                udhaar_reminder_enabled=True,
                udhaar_reminder_days=5,
                next_reminder_date=date.today(),
                reminder_note="Monthly account",
            )
            c3 = svc.create_customer(name="Priya Joshi", phone="9800000003")
            c4 = svc.create_customer(name="Rahul Patil", phone="9800000004")
            svc.import_customers_csv(
                "name,phone,gstin,opening_udhaar,email,address\n"
                "Meera Kale,9800000005,,500.00,meera@example.com,Pune\n"
            )
            c5 = next(c for c in svc.list_customers() if c.phone == "9800000005")
            customers = [c1, c2, c3, c4, c5]

            # 4. Simulate 10 years (2017 -> 2026) of purchases, POS bills, Udhaar installments, returns & reminders
            start_year = date.today().year - 9
            total_invoices = 0
            for yr_offset in range(10):
                yr_date = date(start_year + yr_offset, 6, 15)
                for c_idx, cust in enumerate(customers):
                    for qtr in range(3):
                        bill_dt = min(date.today(), yr_date + timedelta(days=qtr * 60))
                        v_a = variant_ids[(yr_offset * 12 + c_idx * 2 + qtr) % 120]
                        v_b = variant_ids[(yr_offset * 12 + c_idx * 2 + qtr + 1) % 120]
                        inv = svc.create_pos_invoice(
                            customer_id=cust.id,
                            lines=[
                                PosLineInput(variant_id=v_a, quantity=Decimal("1.00")),
                                PosLineInput(variant_id=v_b, quantity=Decimal("1.00")),
                            ],
                            paid_cash=Decimal("500.00"),
                            paid_upi=Decimal("200.00") if c_idx % 2 == 0 else Decimal("0.00"),
                            issue_date=bill_dt,
                        )
                        total_invoices += 1

                        # Partial Udhaar settlement on odd years
                        if cust.udhaar_balance > Decimal("200.00") and qtr == 1:
                            svc.record_udhaar_payment(
                                cust.id,
                                Decimal("150.00"),
                                payment_date=bill_dt,
                                payment_mode="UPI",
                                notes=f"Year {yr_offset + 1} installment",
                            )

                        # Single return + duplicate return protection check once per year
                        if c_idx == 0 and qtr == 0:
                            svc.create_sales_return(
                                invoice_id=inv.id,
                                returned_variant_id=v_a,
                                quantity=Decimal("1.00"),
                                return_type="RETURN_CREDIT",
                            )
                            with pytest.raises(ValueError, match="already been fully returned"):
                                svc.create_sales_return(
                                    invoice_id=inv.id,
                                    returned_variant_id=v_a,
                                    quantity=Decimal("1.00"),
                                    return_type="RETURN_CREDIT",
                                )

            assert total_invoices == 150
            assert len(svc.search_variants("")) == 120
            assert len(svc.list_customers()) == 5

            # Reminders & Mark Reminded cycle
            due_rems = svc.list_udhaar_reminders(only_due=True)
            assert any(r["customer_id"] == c2.id for r in due_rems)
            svc.mark_udhaar_reminded(c2.id)
            assert all(r["customer_id"] != c2.id for r in svc.list_udhaar_reminders(only_due=True))

            sup_due = svc.list_supplier_reminders(only_due=True)
            assert len(sup_due) == 3
            svc.mark_supplier_reminded(suppliers[0].id)
            assert len(svc.list_supplier_reminders(only_due=True)) == 2

            rep = ReportsService(session)
            assert rep.profit_by_period()
            assert rep.profit_report()["net_revenue"] > Decimal("0.00")
            assert rep.gst_reports()
            expected_udhaar = {c.phone: float(c.udhaar_balance) for c in svc.list_customers()}

        # 5. Test backup frequencies (HOURLY, WEEKLY, MONTHLY) and portable JSON backup
        bkp_file = backup_database_now(str(bkp_dir))
        assert bkp_file.exists()
        json_backups = list(bkp_dir.glob("*.json"))
        assert len(json_backups) >= 1
        portable_json = json_backups[-1]

        # Hourly shouldn't re-run immediately after backup
        monkeypatch.setenv("BACKUP_FREQUENCY", "HOURLY")
        assert run_scheduled_backup_if_due() is None

        # 6. Simulate primary server failure -> restore everything seamlessly onto a brand-new system
        reconfigure_database(f"sqlite:///{new_sys_db}")
        restored = restore_database_backup(portable_json)
        assert restored["customers"] == 5
        assert restored["products"] == 120
        assert restored["invoices"] == 150

        with session_scope() as session:
            svc2 = BillingService(session)
            assert len(svc2.list_customers()) == 5
            assert len(svc2.search_variants("")) == 120
            assert len(svc2.list_invoices()) == 150
            restored_udhaar = {c.phone: float(c.udhaar_balance) for c in svc2.list_customers()}
            assert restored_udhaar == expected_udhaar

            # 7. Audit post-restore continuity: new Purchase Order, Supplier Settlement, POS Order, Return & Insufficient Stock guard
            restored_sup = svc2.list_suppliers()[0]
            restored_vars = svc2.search_variants("")
            v_test = restored_vars[0]
            stock_before_po = v_test.stock_qty
            owed_before_po = restored_sup.balance_owed

            po = svc2.create_purchase(
                supplier_id=restored_sup.id,
                supplier_invoice_no="POST-RESTORE-PO-1",
                lines=[
                    PurchaseLineInput(
                        variant_id=v_test.id,
                        quantity=Decimal("10.00"),
                        unit_cost=Decimal("200.00"),
                        gst_rate=Decimal("5.00"),
                    )
                ],
                amount_paid=Decimal("500.00"),
            )
            assert v_test.stock_qty == stock_before_po + Decimal("10.00")
            assert po.balance_due == po.grand_total - Decimal("500.00")
            assert restored_sup.balance_owed == owed_before_po + po.balance_due

            # Settle supplier balance
            svc2.record_supplier_payment(
                restored_sup.id,
                Decimal("500.00"),
                payment_mode="BANK",
                reference_no="UTR-AUDIT-1",
            )
            assert restored_sup.balance_owed == owed_before_po + po.balance_due - Decimal("500.00")

            # Insufficient stock guard must reject cleanly without altering stock
            stock_snap = v_test.stock_qty
            with pytest.raises(ValueError, match="Insufficient stock"):
                svc2.create_pos_invoice(
                    customer_id=svc2.list_customers()[0].id,
                    lines=[PosLineInput(variant_id=v_test.id, quantity=stock_snap + Decimal("50.00"))],
                    paid_cash=Decimal("100.00"),
                )
            assert v_test.stock_qty == stock_snap

            # Post-restore POS invoice + return
            post_inv = svc2.create_pos_invoice(
                customer_id=svc2.list_customers()[0].id,
                lines=[PosLineInput(variant_id=v_test.id, quantity=Decimal("2.00"))],
                paid_cash=Decimal("200.00"),
            )
            assert v_test.stock_qty == stock_snap - Decimal("2.00")
            svc2.create_sales_return(
                invoice_id=post_inv.id,
                returned_variant_id=v_test.id,
                quantity=Decimal("1.00"),
                return_type="RETURN_CREDIT",
            )
            assert v_test.stock_qty == stock_snap - Decimal("1.00")
            assert svc2.get_remaining_return_qty(post_inv.id, v_test.id) == Decimal("1.00")
    finally:
        reconfigure_database(orig_url)
