"""End-to-end tests for Clothing & Textile POS, inventory, returns, reports, and change tracking."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.services.billing_service import (
    BillingService,
    PosLineInput,
    PurchaseLineInput,
)
from app.services.change_tracker import sync_context_document
from app.services.receipt_service import (
    format_barcode_label,
    format_thermal_receipt,
    format_whatsapp_share,
)
from app.services.reports_service import ReportsService


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = Session()
    try:
        yield session
        session.commit()
    finally:
        session.close()


def test_pos_billing_stock_udhaar_and_change_tracking(db_session, tmp_path):
    svc = BillingService(db_session, actor="cashier1")

    cust = svc.create_customer(name="Asha Verma", phone="9876543210")
    v_saree = svc.create_product_with_variant(
        sku="SAR-01",
        name="Banarasi Saree",
        category="Saree",
        brand="Nalli",
        fabric="Silk",
        unit_type="PCS",
        gst_rate=Decimal("5.00"),
        barcode="890001",
        size="Free",
        colour="Red",
        purchase_price=Decimal("2000.00"),
        selling_price=Decimal("3000.00"),
        stock_qty=Decimal("5.00"),
        min_stock_level=Decimal("2.00"),
    )
    v_fabric = svc.create_product_with_variant(
        sku="FAB-01",
        name="Cotton Suit Cloth",
        category="Fabric",
        brand="FabIndia",
        fabric="Cotton",
        unit_type="METRE",
        gst_rate=Decimal("5.00"),
        barcode="890002",
        size="44-inch",
        colour="Blue",
        purchase_price=Decimal("150.00"),
        selling_price=Decimal("250.00"),
        stock_qty=Decimal("20.00"),
        min_stock_level=Decimal("5.00"),
    )

    # Bill 1 saree (3000) + 2.5 metres fabric (625) = 3625 + 5% GST (181.25) = 3806.25
    # Split payment: Cash 2000 + UPI 1000 => Udhaar 806.25
    inv = svc.create_pos_invoice(
        customer_id=cust.id,
        lines=[
            PosLineInput(variant_id=v_saree.id, quantity=Decimal("1.00")),
            PosLineInput(variant_id=v_fabric.id, quantity=Decimal("2.50")),
        ],
        paid_cash=Decimal("2000.00"),
        paid_upi=Decimal("1000.00"),
        issue_date=date.today(),
    )

    assert inv.status == "PARTIAL"
    assert inv.grand_total == Decimal("3806.25")
    assert inv.udhaar_added == Decimal("806.25")
    assert cust.udhaar_balance == Decimal("806.25")
    assert v_saree.stock_qty == Decimal("4.00")
    assert v_fabric.stock_qty == Decimal("17.50")

    # Store Settings reflected on Thermal Receipt & WhatsApp Share
    store = svc.update_store_settings(
        store_name="Royal Silks Jaipur",
        phone="9811100099",
        gstin="08AAACR9999K1Z1",
        address="Johari Bazar, Jaipur",
        invoice_footer="No cash refund, exchange within 7 days.",
        paper_size="A4 Standard",
        invoice_layout="Detailed GST Tax Invoice",
        show_gstin=True,
        show_item_discount=True,
        print_copies=2,
    )
    receipt = format_thermal_receipt(inv, store=store)
    assert "ROYAL SILKS JAIPUR" in receipt
    assert "08AAACR9999K1Z1" in receipt
    assert "GST 5%" in receipt
    assert "No cash refund" in receipt
    assert "890001" in format_barcode_label(v_saree, store=store)
    msg, url = format_whatsapp_share(inv, store=store)
    assert "Royal Silks Jaipur" in msg
    assert "08AAACR9999K1Z1" in msg
    assert inv.invoice_number in msg
    assert "https://wa.me/919876543210" in url

    # Settle Udhaar in multiple installments across different dates
    from datetime import timedelta

    svc.record_udhaar_payment(
        cust.id,
        Decimal("300.00"),
        payment_date=date.today() - timedelta(days=1),
        payment_mode="CASH",
        notes="1st installment",
    )
    svc.record_udhaar_payment(
        cust.id,
        Decimal("200.00"),
        payment_date=date.today(),
        payment_mode="UPI",
        notes="2nd installment",
    )
    assert cust.udhaar_balance == Decimal("306.25")
    installments = svc.list_udhaar_payments(cust.id)
    assert len(installments) == 2
    assert installments[0].payment_mode == "UPI"
    assert installments[0].balance_after == Decimal("306.25")

    # Verify Pending Udhaar + last 3 transactions (Purchases & Payments) appear on printed invoice
    from app.services.receipt_service import format_html_invoice

    ledger = svc.get_customer_recent_ledger(cust.id, limit=3)
    inv_html = format_html_invoice(inv, store=store, ledger_entries=ledger)
    assert "Total Pending Udhaar: Rs. 306.25" in inv_html
    assert "Bill Total" in inv_html
    assert installments[0].receipt_number in inv_html
    assert inv.invoice_number in inv_html

    # Edit POS invoice: change fabric qty from 2.50 to 3.50 & pay remaining cash
    updated_inv = svc.update_pos_invoice(
        inv.id,
        customer_id=cust.id,
        lines=[
            PosLineInput(variant_id=v_saree.id, quantity=Decimal("1.00")),
            PosLineInput(variant_id=v_fabric.id, quantity=Decimal("3.50")),
        ],
        paid_cash=Decimal("2500.00"),
        paid_upi=Decimal("1000.00"),
    )
    assert updated_inv.version == 2
    assert v_fabric.stock_qty == Decimal("16.50")

    # Purchase entry adds stock & tracks Input GST
    sup = svc.create_supplier(name="Surat Wholesale")
    purch = svc.create_purchase(
        supplier_id=sup.id,
        lines=[
            PurchaseLineInput(
                variant_id=v_saree.id,
                quantity=Decimal("3.00"),
                unit_cost=Decimal("2100.00"),
                gst_rate=Decimal("5.00"),
            )
        ],
        amount_paid=Decimal("3000.00"),
    )
    assert v_saree.stock_qty == Decimal("7.00")
    assert purch.input_gst_total == Decimal("315.00")
    assert sup.balance_owed == Decimal("3615.00")

    # Periodic supplier settlement across dates
    svc.record_supplier_payment(
        sup.id,
        Decimal("1500.00"),
        payment_date=date.today(),
        payment_mode="BANK",
        reference_no="NEFT-998877",
        notes="Part settlement",
    )
    assert sup.balance_owed == Decimal("2115.00")
    assert purch.balance_due == Decimal("2115.00")
    sup_pays = svc.list_supplier_payments(sup.id)
    assert len(sup_pays) == 1
    assert sup_pays[0].reference_no == "NEFT-998877"

    # Exchange saree for fabric or another variant
    v_saree_green = svc.create_product_with_variant(
        sku="SAR-01",
        name="Banarasi Saree",
        category="Saree",
        brand="Nalli",
        fabric="Silk",
        unit_type="PCS",
        gst_rate=Decimal("5.00"),
        barcode="890003",
        size="Free",
        colour="Green",
        purchase_price=Decimal("2000.00"),
        selling_price=Decimal("3000.00"),
        stock_qty=Decimal("4.00"),
    )
    ret = svc.create_sales_return(
        invoice_id=inv.id,
        returned_variant_id=v_saree.id,
        quantity=Decimal("1.00"),
        return_type="EXCHANGE",
        exchange_variant_id=v_saree_green.id,
    )
    assert ret.return_type == "EXCHANGE"
    assert v_saree.stock_qty == Decimal("8.00")
    assert v_saree_green.stock_qty == Decimal("3.00")

    # Simultaneous multi-item Return + Exchange (MIXED) + Return Bill HTML
    from app.services.billing_service import ReturnLineInput
    from app.services.receipt_service import format_return_bill_html

    mixed_ret = svc.create_multi_sales_return(
        invoice_id=inv.id,
        lines=[
            ReturnLineInput(
                returned_variant_id=v_fabric.id,
                quantity=Decimal("1.00"),
                action_type="RETURN_CREDIT",
            ),
            ReturnLineInput(
                returned_variant_id=v_fabric.id,
                quantity=Decimal("1.00"),
                action_type="EXCHANGE",
                exchange_variant_id=v_saree_green.id,
            ),
        ],
    )
    assert mixed_ret.return_type == "MIXED"
    assert len(mixed_ret.items) == 2
    assert not store.store_credit_enabled
    assert cust.store_credit_balance == Decimal("0.00")
    ret_html = format_return_bill_html(mixed_ret, store=store)
    assert "RETURN &amp; EXCHANGE BILL" in ret_html
    assert "Full Refund Given:" in ret_html
    assert mixed_ret.return_number in ret_html

    # Unified ledger includes Purchases, Returns/Exchanges, and Udhaar Payments with configurable limit
    ledger4 = svc.get_customer_recent_ledger(cust.id, limit=4)
    assert len(ledger4) == 4
    refs4 = " | ".join(e["ref"] for e in ledger4)
    assert mixed_ret.return_number in refs4
    assert ret.return_number in refs4
    assert inv.invoice_number in refs4
    assert installments[0].receipt_number in refs4
    ledger2 = svc.get_customer_recent_ledger(cust.id, limit=2)
    assert len(ledger2) == 2

    html_4 = format_html_invoice(
        inv, store=store, ledger_entries=ledger4, show_udhaar_history=True
    )
    assert "Last 4 transactions: Purchases, Returns &amp; Payments" in html_4
    assert mixed_ret.return_number in html_4
    html_hidden = format_html_invoice(
        inv, store=store, ledger_entries=ledger4, show_udhaar_history=False
    )
    assert "Total Pending Udhaar" not in html_hidden

    updated_store = svc.update_store_settings(
        store_name=store.store_name,
        show_udhaar_history=False,
        udhaar_history_limit=5,
    )
    assert updated_store.show_udhaar_history is False
    assert updated_store.udhaar_history_limit == 5

    # Reports
    rep = ReportsService(db_session)
    daily = rep.daily_sales_summary()
    assert daily["cash_in_hand"] == Decimal("2500.00")
    gst = rep.gst_reports()
    assert gst["gstr3b"]["output_gst"] == Decimal("193.75")
    assert gst["gstr3b"]["input_gst_credit"] == Decimal("315.00")
    profit = rep.profit_report()
    assert profit["gross_profit"] == Decimal("1350.00")

    # Change tracking & CONTEXT.md sync
    logs = svc.list_change_logs()
    assert len(logs) >= 6
    ctx_file = tmp_path / "CONTEXT.md"
    sync_context_document(db_session, context_path=ctx_file)
    assert inv.invoice_number in ctx_file.read_text(encoding="utf-8")

    # Code-39 barcode encoding
    from app.services.barcode_pdf_service import encode_code39_modules

    modules = encode_code39_modules("890001")
    assert len(modules) > 20

    # Non-GST small store mode: disabling GST forces 0% GST on bills & omits GSTIN/GST labels
    non_gst_store = svc.update_store_settings(
        store_name="Small Textile Shop",
        gst_enabled=False,
    )
    assert non_gst_store.gst_enabled is False
    non_gst_inv = svc.create_pos_invoice(
        customer_id=cust.id,
        lines=[PosLineInput(variant_id=v_saree.id, quantity=Decimal("1.00"))],
        paid_cash=Decimal("3000.00"),
    )
    assert non_gst_inv.gst_total == Decimal("0.00")
    assert non_gst_inv.grand_total == Decimal("3000.00")
    non_gst_thermal = format_thermal_receipt(non_gst_inv, store=non_gst_store)
    assert "RETAIL INVOICE" in non_gst_thermal
    assert "GST TAX INVOICE" not in non_gst_thermal
    assert "GST Total" not in non_gst_thermal
    non_gst_html = format_html_invoice(non_gst_inv, store=non_gst_store)
    assert "GST Total:" not in non_gst_html

    # Period (Day/Week/Month), Trend, and Per-Product Revenue & Profit Analytics
    period_rows = rep.profit_by_period()
    assert len(period_rows) == 4
    assert any(r["period"] == "Today (1 Day)" and r["bill_count"] >= 1 for r in period_rows)
    trend_rows = rep.profit_trend_by_day(14)
    assert len(trend_rows) == 14
    prod_rows = rep.product_revenue_profit_report()
    assert len(prod_rows) >= 2
    assert all("cost_price" in r and "actual_profit" in r for r in prod_rows)

    # Opening Udhaar balance for existing customers before software setup
    old_cust = svc.create_customer(
        name="Old Ledger Customer",
        phone="9988776655",
        opening_udhaar=Decimal("1500.00"),
    )
    assert old_cust.udhaar_balance == Decimal("1500.00")
    svc.record_udhaar_payment(old_cust.id, Decimal("500.00"), payment_mode="CASH")
    assert old_cust.udhaar_balance == Decimal("1000.00")

    # CSV template & import with auto-mapped IDs
    tpl = svc.customer_csv_template()
    assert "name,phone,gstin,opening_udhaar,email,address" in tpl
    imp_res = svc.import_customers_csv(
        "name,phone,gstin,opening_udhaar,email,address\n"
        "New CSV Cust,9111222333,,2450.50,new@example.com,Pune\n"
        "Old Ledger Customer Updated,9988776655,,1200.00,,\n"
        ",9000000001,,100,,\n"
    )
    assert imp_res["created"] == 1
    assert imp_res["updated"] == 1
    assert imp_res["skipped"] == 1
    by_phone = {c.phone: c for c in svc.list_customers()}
    assert by_phone["9111222333"].id is not None
    assert by_phone["9111222333"].udhaar_balance == Decimal("2450.50")
    assert by_phone["9988776655"].udhaar_balance == Decimal("1200.00")


def test_store_credit_setting_toggle(db_session):
    from app.services.billing_service import BillingService, PosLineInput, ReturnLineInput
    from app.services.receipt_service import format_return_bill_html

    svc = BillingService(db_session)
    store = svc.get_store_settings()
    assert store.store_credit_enabled is False

    svc.update_store_settings(
        store_name=store.store_name,
        store_credit_enabled=True,
    )
    assert store.store_credit_enabled is True

    cust = svc.create_customer(name="Credit Toggle Cust", phone="9000011111")
    v = svc.create_product_with_variant(
        name="Kurti",
        category="Kurti",
        brand="Test",
        fabric="Cotton",
        unit_type="PCS",
        gst_rate=Decimal("0.00"),
        sku="KUR-M-BLU",
        barcode="899991",
        size="M",
        colour="Blue",
        purchase_price=Decimal("400.00"),
        selling_price=Decimal("600.00"),
        stock_qty=Decimal("5.00"),
    )
    inv = svc.create_pos_invoice(
        lines=[PosLineInput(variant_id=v.id, quantity=Decimal("1.00"))],
        customer_id=cust.id,
        paid_cash=Decimal("600.00"),
    )
    ret = svc.create_multi_sales_return(
        invoice_id=inv.id,
        lines=[ReturnLineInput(returned_variant_id=v.id, quantity=Decimal("1.00"), action_type="RETURN_CREDIT")],
    )
    assert cust.store_credit_balance == Decimal("600.00")
    html = format_return_bill_html(ret, store=store)
    assert "Store Credit Issued:" in html


def test_udhaar_reminders_store_and_customer_level(db_session):
    from datetime import timedelta

    svc = BillingService(db_session)
    store = svc.get_store_settings()
    assert store.udhaar_reminder_enabled is True
    assert store.udhaar_reminder_days == 7

    c_due = svc.create_customer(
        name="Due Customer",
        phone="9876543210",
        opening_udhaar=Decimal("1200.00"),
        next_reminder_date=date.today(),
        reminder_note="Call before 6pm",
    )
    c_off = svc.create_customer(
        name="Muted Customer",
        phone="9876543211",
        opening_udhaar=Decimal("2000.00"),
        udhaar_reminder_enabled=False,
    )
    c_low = svc.create_customer(
        name="Small Balance",
        phone="9876543212",
        opening_udhaar=Decimal("50.00"),
        next_reminder_date=date.today(),
    )

    svc.update_store_settings(
        store_name=store.store_name,
        udhaar_reminder_enabled=True,
        udhaar_reminder_days=5,
        udhaar_reminder_min_amount=Decimal("100.00"),
        udhaar_reminder_message="Hi {name}, Rs. {balance} pending at {store_name}",
    )

    rems = svc.list_udhaar_reminders()
    ids = [r["customer_id"] for r in rems]
    assert c_due.id in ids
    assert c_off.id not in ids
    assert c_low.id not in ids

    due_row = next(r for r in rems if r["customer_id"] == c_due.id)
    assert due_row["is_due"] is True
    assert due_row["status"] == "DUE"
    assert due_row["reminder_note"] == "Call before 6pm"

    # Customer-level reminder override & mark_udhaar_reminded
    svc.update_customer_reminder(
        c_due.id,
        udhaar_reminder_enabled=True,
        udhaar_reminder_days=3,
        next_reminder_date=date.today(),
        reminder_note="Updated note",
    )
    svc.mark_udhaar_reminded(c_due.id)
    assert c_due.last_reminded_at is not None
    assert c_due.next_reminder_date == date.today() + timedelta(days=3)

    rems_after = svc.list_udhaar_reminders(only_due=True)
    assert all(r["customer_id"] != c_due.id for r in rems_after)

    # Disabling store-wide reminders hides all reminders
    svc.update_store_settings(
        store_name=store.store_name,
        udhaar_reminder_enabled=False,
    )
    assert svc.list_udhaar_reminders() == []


def test_supplier_payment_reminders(db_session):
    from datetime import timedelta

    svc = BillingService(db_session)
    store = svc.get_store_settings()
    assert store.supplier_reminder_enabled is True

    sup = svc.create_supplier(name="Surat Silk House", phone="9822112233")
    v = svc.create_product_with_variant(
        name="Silk Dupatta",
        category="Dupatta",
        brand="Surat",
        fabric="Silk",
        unit_type="PCS",
        gst_rate=Decimal("5.00"),
        sku="DUP-01",
        barcode="899111",
        size="Free",
        colour="Red",
        purchase_price=Decimal("250.00"),
        selling_price=Decimal("450.00"),
        stock_qty=Decimal("0.00"),
    )
    svc.create_purchase(
        supplier_id=sup.id,
        supplier_invoice_no="SUP-INV-1",
        lines=[PurchaseLineInput(variant_id=v.id, quantity=Decimal("10.00"), unit_cost=Decimal("250.00"))],
        amount_paid=Decimal("500.00"),
    )
    assert sup.balance_owed > Decimal("0.00")

    svc.update_supplier_reminder(
        sup.id,
        payment_reminder_enabled=True,
        payment_reminder_days=5,
        next_reminder_date=date.today(),
        reminder_note="Pay via NEFT",
    )
    due = svc.list_supplier_reminders(only_due=True)
    assert any(r["supplier_id"] == sup.id and r["is_due"] for r in due)

    # Marking reminded removes it from due table and schedules next cycle
    svc.mark_supplier_reminded(sup.id)
    assert sup.next_reminder_date == date.today() + timedelta(days=5)
    assert all(r["supplier_id"] != sup.id for r in svc.list_supplier_reminders(only_due=True))

    # Comes back on the next due date
    future_due = svc.list_supplier_reminders(as_of_date=date.today() + timedelta(days=5), only_due=True)
    assert any(r["supplier_id"] == sup.id for r in future_due)


def test_custom_category_brand_and_free_unit(db_session):
    svc = BillingService(db_session)
    v = svc.create_product_with_variant(
        name="Bridal Bangle Set",
        category="Jewellery",
        brand="Kalyan",
        fabric="Gold Plated",
        unit_type="BOX",
        gst_rate=Decimal("3.00"),
        sku="JWL-001",
        barcode="899222",
        size="2.4",
        colour="Gold",
        purchase_price=Decimal("400.00"),
        selling_price=Decimal("750.00"),
        stock_qty=Decimal("10.00"),
    )
    assert v.product.category == "Jewellery"
    assert v.product.brand == "Kalyan"
    assert v.product.unit_type == "BOX"


def test_prevent_duplicate_or_excess_sales_return(db_session):
    from app.services.billing_service import ReturnLineInput

    svc = BillingService(db_session)
    cust = svc.create_customer(name="Return Guard Cust", phone="9000099999")
    v = svc.create_product_with_variant(
        name="Silk Scarf",
        category="Accessories",
        brand="FabIndia",
        fabric="Silk",
        unit_type="PCS",
        gst_rate=Decimal("5.00"),
        sku="SCF-01",
        barcode="899333",
        size="Free",
        colour="Pink",
        purchase_price=Decimal("300.00"),
        selling_price=Decimal("500.00"),
        stock_qty=Decimal("5.00"),
    )
    inv = svc.create_pos_invoice(
        lines=[PosLineInput(variant_id=v.id, quantity=Decimal("1.00"))],
        customer_id=cust.id,
        paid_cash=Decimal("525.00"),
    )
    svc.create_sales_return(
        invoice_id=inv.id,
        returned_variant_id=v.id,
        quantity=Decimal("1.00"),
        return_type="RETURN_CREDIT",
    )
    assert svc.get_remaining_return_qty(inv.id, v.id) == Decimal("0.00")
    with pytest.raises(ValueError, match="already been fully returned"):
        svc.create_sales_return(
            invoice_id=inv.id,
            returned_variant_id=v.id,
            quantity=Decimal("1.00"),
            return_type="RETURN_CREDIT",
        )
    with pytest.raises(ValueError, match="already been fully returned"):
        svc.create_multi_sales_return(
            invoice_id=inv.id,
            lines=[ReturnLineInput(returned_variant_id=v.id, quantity=Decimal("1.00"), action_type="RETURN_CREDIT")],
        )


def test_return_reduces_udhaar_balance_and_blocks_repeat_item(db_session):
    svc = BillingService(db_session)
    cust = svc.create_customer(name="Udhaar Return Cust", phone="9000077777")
    v1 = svc.create_product_with_variant(
        name="Product One",
        category="Kurtis",
        brand="Biba",
        fabric="Cotton",
        unit_type="PCS",
        gst_rate=Decimal("0.00"),
        sku="P1-01",
        barcode="899401",
        size="M",
        colour="Blue",
        purchase_price=Decimal("400.00"),
        selling_price=Decimal("600.00"),
        stock_qty=Decimal("5.00"),
    )
    v2 = svc.create_product_with_variant(
        name="Product Two",
        category="Kurtis",
        brand="Biba",
        fabric="Cotton",
        unit_type="PCS",
        gst_rate=Decimal("0.00"),
        sku="P2-01",
        barcode="899402",
        size="L",
        colour="Green",
        purchase_price=Decimal("300.00"),
        selling_price=Decimal("400.00"),
        stock_qty=Decimal("5.00"),
    )
    # Bill total = 1000.00, paid 200.00 => Udhaar = 800.00
    inv = svc.create_pos_invoice(
        lines=[
            PosLineInput(variant_id=v1.id, quantity=Decimal("1.00")),
            PosLineInput(variant_id=v2.id, quantity=Decimal("1.00")),
        ],
        customer_id=cust.id,
        paid_cash=Decimal("200.00"),
    )
    assert cust.udhaar_balance == Decimal("800.00")

    # Return Product One (600.00) with deduct_from_udhaar=True -> Udhaar drops from 800.00 to 200.00
    svc.create_sales_return(
        invoice_id=inv.id,
        returned_variant_id=v1.id,
        quantity=Decimal("1.00"),
        return_type="RETURN_CREDIT",
        deduct_from_udhaar=True,
    )
    assert cust.udhaar_balance == Decimal("200.00")

    # Return Product Two (400.00) with deduct_from_udhaar=False (Full Refund) -> Udhaar stays 200.00
    svc.create_sales_return(
        invoice_id=inv.id,
        returned_variant_id=v2.id,
        quantity=Decimal("1.00"),
        return_type="RETURN_CREDIT",
        deduct_from_udhaar=False,
    )
    assert cust.udhaar_balance == Decimal("200.00")

    # Retrying Product One must fail with clear message
    with pytest.raises(ValueError, match="already been fully returned"):
        svc.create_sales_return(
            invoice_id=inv.id,
            returned_variant_id=v1.id,
            quantity=Decimal("1.00"),
            return_type="RETURN_CREDIT",
        )


def test_exchange_price_difference_deducts_udhaar_or_cash_refund(db_session):
    svc = BillingService(db_session)
    v_100 = svc.create_product_with_variant(
        name="Item 100",
        category="Kurtis",
        brand="Biba",
        fabric="Cotton",
        unit_type="PCS",
        gst_rate=Decimal("0.00"),
        sku="EX-100",
        barcode="899501",
        size="M",
        colour="Red",
        purchase_price=Decimal("60.00"),
        selling_price=Decimal("100.00"),
        stock_qty=Decimal("5.00"),
    )
    v_80 = svc.create_product_with_variant(
        name="Item 80",
        category="Kurtis",
        brand="Biba",
        fabric="Cotton",
        unit_type="PCS",
        gst_rate=Decimal("0.00"),
        sku="EX-80",
        barcode="899502",
        size="M",
        colour="Blue",
        purchase_price=Decimal("50.00"),
        selling_price=Decimal("80.00"),
        stock_qty=Decimal("5.00"),
    )

    # Customer with Rs. 50 Udhaar: exchange Rs. 100 item for Rs. 80 item (diff = Rs. 20)
    cust_udhaar = svc.create_customer(
        name="Exch Udhaar", phone="9000088801", opening_udhaar=Decimal("50.00")
    )
    inv1 = svc.create_pos_invoice(
        lines=[PosLineInput(variant_id=v_100.id, quantity=Decimal("1.00"))],
        customer_id=cust_udhaar.id,
        paid_cash=Decimal("100.00"),
    )
    ret1 = svc.create_sales_return(
        invoice_id=inv1.id,
        returned_variant_id=v_100.id,
        quantity=Decimal("1.00"),
        return_type="EXCHANGE",
        exchange_variant_id=v_80.id,
        deduct_from_udhaar=True,
    )
    assert ret1.refund_credit_amount == Decimal("20.00")
    assert cust_udhaar.udhaar_balance == Decimal("30.00")

    # Customer with Rs. 50 Udhaar choosing Cash Refund (deduct_from_udhaar=False)
    inv2 = svc.create_pos_invoice(
        lines=[PosLineInput(variant_id=v_100.id, quantity=Decimal("1.00"))],
        customer_id=cust_udhaar.id,
        paid_cash=Decimal("100.00"),
    )
    ret2 = svc.create_sales_return(
        invoice_id=inv2.id,
        returned_variant_id=v_100.id,
        quantity=Decimal("1.00"),
        return_type="EXCHANGE",
        exchange_variant_id=v_80.id,
        deduct_from_udhaar=False,
    )
    assert ret2.refund_credit_amount == Decimal("20.00")
    assert cust_udhaar.udhaar_balance == Decimal("30.00")

    # Customer with 0 Udhaar -> automatic full cash refund of Rs. 20
    cust_cash = svc.create_customer(name="Exch Cash", phone="9000088802")
    inv3 = svc.create_pos_invoice(
        lines=[PosLineInput(variant_id=v_100.id, quantity=Decimal("1.00"))],
        customer_id=cust_cash.id,
        paid_cash=Decimal("100.00"),
    )
    ret3 = svc.create_sales_return(
        invoice_id=inv3.id,
        returned_variant_id=v_100.id,
        quantity=Decimal("1.00"),
        return_type="EXCHANGE",
        exchange_variant_id=v_80.id,
        deduct_from_udhaar=True,
    )
    assert ret3.refund_credit_amount == Decimal("20.00")
    assert cust_cash.udhaar_balance == Decimal("0.00")


def test_15_item_30000_bill_partial_and_full_return_udhaar_and_cash_refund(db_session):
    from app.services.billing_service import ReturnLineInput

    svc = BillingService(db_session)
    variants = [
        svc.create_product_with_variant(
            name=f"Item {idx}",
            category="Saree",
            brand="Nalli",
            fabric="Silk",
            unit_type="PCS",
            gst_rate=Decimal("0.00"),
            sku=f"IT-{idx:02d}",
            barcode=f"8996{idx:03d}",
            size="Free",
            colour="Red",
            purchase_price=Decimal("1200.00"),
            selling_price=Decimal("2000.00"),
            stock_qty=Decimal("20.00"),
        )
        for idx in range(1, 16)
    ]

    # Scenario 1: 15 items = 30,000 total; paid 2,000 cash + 28,000 Udhaar; return all 15 -> Udhaar=0, Cash Refund=2,000
    c1 = svc.create_customer(name="Full 15 Return", phone="9000077001")
    inv1 = svc.create_pos_invoice(
        lines=[PosLineInput(variant_id=v.id, quantity=Decimal("1.00")) for v in variants],
        customer_id=c1.id,
        paid_cash=Decimal("2000.00"),
    )
    assert inv1.grand_total == Decimal("30000.00")
    assert c1.udhaar_balance == Decimal("28000.00")
    ret1 = svc.create_multi_sales_return(
        invoice_id=inv1.id,
        lines=[
            ReturnLineInput(returned_variant_id=v.id, quantity=Decimal("1.00"), action_type="RETURN_CREDIT")
            for v in variants
        ],
        deduct_from_udhaar=True,
    )
    assert ret1.refund_credit_amount == Decimal("30000.00")
    assert c1.udhaar_balance == Decimal("0.00")
    assert "Udhaar Deducted: Rs. 28000.00 | Cash Refund: Rs. 2000.00" in (ret1.notes or "")

    # Scenario 2: Partial return (5 items = 10,000) -> Udhaar=18,000, Cash=0; then remaining 10 (20,000) -> Udhaar=0, Cash=2,000
    c2 = svc.create_customer(name="Split 15 Return", phone="9000077002")
    inv2 = svc.create_pos_invoice(
        lines=[PosLineInput(variant_id=v.id, quantity=Decimal("1.00")) for v in variants],
        customer_id=c2.id,
        paid_cash=Decimal("2000.00"),
    )
    ret2a = svc.create_multi_sales_return(
        invoice_id=inv2.id,
        lines=[
            ReturnLineInput(returned_variant_id=v.id, quantity=Decimal("1.00"), action_type="RETURN_CREDIT")
            for v in variants[:5]
        ],
        deduct_from_udhaar=True,
    )
    assert c2.udhaar_balance == Decimal("18000.00")
    assert "Udhaar Deducted: Rs. 10000.00 | Cash Refund: Rs. 0.00" in (ret2a.notes or "")
    ret2b = svc.create_multi_sales_return(
        invoice_id=inv2.id,
        lines=[
            ReturnLineInput(returned_variant_id=v.id, quantity=Decimal("1.00"), action_type="RETURN_CREDIT")
            for v in variants[5:]
        ],
        deduct_from_udhaar=True,
    )
    assert c2.udhaar_balance == Decimal("0.00")
    assert "Udhaar Deducted: Rs. 18000.00 | Cash Refund: Rs. 2000.00" in (ret2b.notes or "")

    # Scenario 3: Customer paid 10,000 Udhaar later (Udhaar=18,000), then returns all 15 -> Udhaar=0, Cash Refund=12,000
    c3 = svc.create_customer(name="PaidThenReturn", phone="9000077003")
    inv3 = svc.create_pos_invoice(
        lines=[PosLineInput(variant_id=v.id, quantity=Decimal("1.00")) for v in variants],
        customer_id=c3.id,
        paid_cash=Decimal("2000.00"),
    )
    svc.record_udhaar_payment(c3.id, Decimal("10000.00"), payment_mode="CASH")
    assert c3.udhaar_balance == Decimal("18000.00")
    ret3 = svc.create_multi_sales_return(
        invoice_id=inv3.id,
        lines=[
            ReturnLineInput(returned_variant_id=v.id, quantity=Decimal("1.00"), action_type="RETURN_CREDIT")
            for v in variants
        ],
        deduct_from_udhaar=True,
    )
    assert c3.udhaar_balance == Decimal("0.00")
    assert "Udhaar Deducted: Rs. 18000.00 | Cash Refund: Rs. 12000.00" in (ret3.notes or "")

    # Scenario 4: Bill with bill_discount=1500 (30,000 - 1,500 = 28,500; paid 2,000 cash + 26,500 Udhaar)
    c4 = svc.create_customer(name="Discounted 15", phone="9000077004")
    inv4 = svc.create_pos_invoice(
        lines=[PosLineInput(variant_id=v.id, quantity=Decimal("1.00")) for v in variants],
        customer_id=c4.id,
        bill_discount=Decimal("1500.00"),
        paid_cash=Decimal("2000.00"),
    )
    assert inv4.grand_total == Decimal("28500.00")
    assert c4.udhaar_balance == Decimal("26500.00")
    ret4 = svc.create_multi_sales_return(
        invoice_id=inv4.id,
        lines=[
            ReturnLineInput(returned_variant_id=v.id, quantity=Decimal("1.00"), action_type="RETURN_CREDIT")
            for v in variants
        ],
        deduct_from_udhaar=True,
    )
    assert ret4.refund_credit_amount == Decimal("28500.00")
    assert c4.udhaar_balance == Decimal("0.00")
    assert "Udhaar Deducted: Rs. 26500.00 | Cash Refund: Rs. 2000.00" in (ret4.notes or "")


def test_duplicate_product_barcode_warning(db_session):
    svc = BillingService(db_session)
    svc.create_product_with_variant(
        name="Paithani Saree",
        category="Saree",
        brand="Yeola",
        fabric="Silk",
        unit_type="PCS",
        gst_rate=Decimal("5.00"),
        sku="PAI-01",
        barcode="PREDEF-99001",
        size="Free",
        colour="Gold",
        purchase_price=Decimal("4000.00"),
        selling_price=Decimal("6500.00"),
        stock_qty=Decimal("3.00"),
    )
    with pytest.raises(ValueError, match="already exists in inventory.*Paithani Saree"):
        svc.create_product_with_variant(
            name="Another Saree",
            category="Saree",
            brand="Yeola",
            fabric="Silk",
            unit_type="PCS",
            gst_rate=Decimal("5.00"),
            sku="PAI-02",
            barcode="PREDEF-99001",
            size="Free",
            colour="Red",
            purchase_price=Decimal("3500.00"),
            selling_price=Decimal("5500.00"),
            stock_qty=Decimal("2.00"),
        )


def test_100_customers_end_to_end_workflow(db_session):
    svc = BillingService(db_session, actor="qa")
    custs = []
    for i in range(1, 101):
        custs.append(
            svc.create_customer(
                name=f"Sample Customer {i:03d}",
                phone=f"98000{i:05d}",
                opening_udhaar=Decimal("500.00") if i % 2 == 0 else Decimal("0.00"),
                udhaar_reminder_enabled=(i % 5 != 0),
                next_reminder_date=date.today() if i % 4 == 0 else None,
            )
        )
    assert len(svc.list_customers()) == 100
    assert len(svc.list_customers("077")) == 1
    target = custs[76]  # Sample Customer 077 (udhaar=0.00)

    v = svc.create_product_with_variant(
        name="Silk Dupatta",
        category="Accessories",
        brand="FabIndia",
        fabric="Silk",
        unit_type="PCS",
        gst_rate=Decimal("0.00"),
        sku="DUP-100",
        barcode="8999777",
        size="Free",
        colour="Ivory",
        purchase_price=Decimal("600.00"),
        selling_price=Decimal("1000.00"),
        stock_qty=Decimal("10.00"),
    )

    # Create bill on Cash + Udhaar, edit to v2, settle Udhaar, then return
    inv = svc.create_pos_invoice(
        customer_id=target.id,
        lines=[PosLineInput(variant_id=v.id, quantity=Decimal("2.00"))],
        paid_cash=Decimal("500.00"),
    )
    assert inv.version == 1
    assert target.udhaar_balance == Decimal("1500.00")

    inv_v2 = svc.update_pos_invoice(
        inv.id,
        customer_id=target.id,
        lines=[PosLineInput(variant_id=v.id, quantity=Decimal("3.00"))],
        paid_cash=Decimal("500.00"),
    )
    assert inv_v2.version == 2
    assert target.udhaar_balance == Decimal("2500.00")

    svc.record_udhaar_payment(target.id, Decimal("1000.00"), payment_mode="UPI")
    assert target.udhaar_balance == Decimal("1500.00")

    ret = svc.create_sales_return(
        invoice_id=inv.id,
        returned_variant_id=v.id,
        quantity=Decimal("2.00"),
        return_type="RETURN_CREDIT",
        deduct_from_udhaar=True,
    )
    assert ret.refund_credit_amount == Decimal("2000.00")
    assert target.udhaar_balance == Decimal("0.00")
    assert "Udhaar Deducted: Rs. 1500.00 | Cash Refund: Rs. 500.00" in (ret.notes or "")

    due = svc.list_udhaar_reminders(only_due=True)
    assert len(due) >= 20

    # Customer with invoices cannot be deleted; standalone customer can be deleted
    with pytest.raises(ValueError, match="Cannot delete customer.*existing invoice"):
        svc.delete_customer(target.id)
    unused_cust = custs[0]  # Sample Customer 001 (no invoices/returns)
    deleted = svc.delete_customer(unused_cust.id)
    assert deleted["phone"] == unused_cust.phone
    assert len(svc.list_customers()) == 99

    # Product variant with invoices cannot be deleted; unused product can be deleted
    with pytest.raises(ValueError, match="Cannot delete.*used in existing"):
        svc.delete_variant(v.id)
    v_unused = svc.create_product_with_variant(
        name="Unused Scarf",
        category="Accessories",
        brand="FabIndia",
        fabric="Cotton",
        unit_type="PCS",
        gst_rate=Decimal("5.00"),
        sku="SCF-DEL-01",
        barcode="8999888",
        size="Free",
        colour="Yellow",
        purchase_price=Decimal("200.00"),
        selling_price=Decimal("350.00"),
        stock_qty=Decimal("5.00"),
    )
    del_v = svc.delete_variant(v_unused.id)
    assert del_v["barcode"] == "8999888"
    assert all(x.id != v_unused.id for x in svc.search_variants(""))

    # Edit existing product variant (name, price, colour, gst)
    updated_v = svc.update_variant(
        v.id,
        name="Silk Dupatta Deluxe",
        category="Accessories",
        brand="FabIndia",
        unit_type="PCS",
        gst_rate=Decimal("12.00"),
        barcode=v.barcode,
        size="Free",
        colour="Gold",
        purchase_price=Decimal("700.00"),
        selling_price=Decimal("1200.00"),
        stock_qty=v.stock_qty,
    )
    assert updated_v.product.name == "Silk Dupatta Deluxe"
    assert updated_v.selling_price == Decimal("1200.00")
    assert updated_v.colour == "Gold"
    assert updated_v.product.gst_rate == Decimal("12.00")


def test_barcode_pdf_multiple_page_sizes(tmp_path):
    from PySide6.QtWidgets import QApplication
    from app.services.barcode_pdf_service import (
        BarcodeLabelItem,
        export_barcode_sheet_pdf,
    )
    from app.ui.barcode_dialog import BarcodeSheetDialog

    app = QApplication.instance() or QApplication([])
    item = BarcodeLabelItem(
        manufacturer="Billing Point",
        product_name="Banarasi Saree",
        variant_info="Free/Red",
        sku="SAR-01",
        barcode="8901000001",
        mrp=2500.0,
        copies=2,
    )
    dlg = BarcodeSheetDialog([item])
    assert dlg.cmb_page_size.count() == 11
    dlg.cmb_page_size.setCurrentText("Custom Paper Size (mm)")
    dlg.spn_page_w.setValue(120.0)
    dlg.spn_page_h.setValue(180.0)
    assert dlg._selected_page_dims() == (120.0, 180.0)
    dlg.cmb_page_size.setCurrentText("A0")
    assert dlg.cmb_cols.currentText().startswith("8 Columns")
    dlg.cmb_label_size.setCurrentText("Standard Retail (50 x 25 mm)")
    assert dlg._selected_label_dims() == (50.0, 25.0)
    dlg.cmb_label_size.setCurrentText("Custom Size (mm)")
    dlg.spn_label_w.setValue(60.0)
    dlg.spn_label_h.setValue(30.0)
    assert dlg._selected_label_dims() == (60.0, 30.0)

    for idx, ps in enumerate(
        [
            "A0",
            "A1",
            "A2",
            "A3",
            "A4",
            "A5",
            "A6",
            "Letter",
            "Thermal Label (50x25mm)",
            "Thermal Label (80x40mm)",
        ]
    ):
        pdf_out = tmp_path / f"barcodes_{idx}.pdf"
        export_barcode_sheet_pdf(str(pdf_out), [item], page_size=ps)
        assert pdf_out.exists() and pdf_out.stat().st_size > 500

    custom_pdf = tmp_path / "barcodes_custom_60x30.pdf"
    export_barcode_sheet_pdf(
        str(custom_pdf),
        [item],
        page_size="A4",
        label_width_mm=60.0,
        label_height_mm=30.0,
    )
    assert custom_pdf.exists() and custom_pdf.stat().st_size > 500

    custom_page_pdf = tmp_path / "barcodes_custom_page_120x180.pdf"
    export_barcode_sheet_pdf(
        str(custom_page_pdf),
        [item],
        page_size="Custom Paper Size (mm)",
        custom_page_width_mm=120.0,
        custom_page_height_mm=180.0,
    )
    assert custom_page_pdf.exists() and custom_page_pdf.stat().st_size > 500


def test_fast_billing_manual_customer_and_manual_items_without_db_entries(db_session):
    from app.services.receipt_service import format_html_invoice, format_thermal_receipt

    svc = BillingService(db_session, actor="fast-cashier")
    assert len(svc.search_variants("")) == 0

    inv = svc.create_pos_invoice(
        customer_id=None,
        manual_customer_name="Ramesh Walkin",
        lines=[
            PosLineInput(
                variant_id=None,
                description="Handloom Saree",
                quantity=Decimal("2.00"),
                unit_price=Decimal("500.00"),
                gst_rate=Decimal("5.00"),
            )
        ],
        paid_cash=Decimal("1050.00"),
    )
    assert inv.grand_total == Decimal("1050.00")
    assert inv.status == "PAID"
    assert inv.display_customer_name == "Ramesh Walkin"
    # No product variants created in inventory
    assert len(svc.search_variants("")) == 0
    # Only the single system Walk-in anchor row exists, not a row for Ramesh Walkin
    assert all(c.name != "Ramesh Walkin" for c in svc.list_customers())
    assert "Ramesh Walkin" in format_html_invoice(inv)
    assert "Ramesh Walkin" in format_thermal_receipt(inv)
    assert "Handloom Saree" in format_thermal_receipt(inv)


def test_export_and_import_product_catalog_modes(db_session):
    svc = BillingService(db_session, actor="catalog")
    svc.create_product_with_variant(
        name="Initial Saree",
        category="Saree",
        brand="Nalli",
        fabric="Silk",
        unit_type="PCS",
        gst_rate=Decimal("5.00"),
        sku="CAT-01",
        barcode="89090001",
        size="Free",
        colour="Red",
        purchase_price=Decimal("1000.00"),
        selling_price=Decimal("1500.00"),
        stock_qty=Decimal("5.00"),
    )
    exported = svc.export_product_catalog_csv()
    assert "Initial Saree" in exported and "89090001" in exported

    # 1. Append: skips existing barcode 89090001, inserts new 89090002
    csv_append = (
        "sku,name,category,brand,fabric,unit_type,gst_rate,barcode,size,colour,purchase_price,selling_price,stock_qty,min_stock_level\n"
        "CAT-01,Initial Saree Changed,Saree,Nalli,,PCS,5.00,89090001,Free,Red,1000.00,1999.00,9.00,5.00\n"
        "CAT-02,Cotton Kurta,Suit,Biba,,PCS,5.00,89090002,M,Blue,500.00,950.00,10.00,3.00\n"
    )
    res_app = svc.import_product_catalog_csv(csv_append, mode="append")
    assert res_app["inserted"] == 1 and res_app["skipped"] == 1
    assert len(svc.search_variants("")) == 2

    # 2. Deduplicate: deduplicates duplicate rows in file & updates existing barcode 89090001
    csv_dedup = (
        "sku,name,category,brand,fabric,unit_type,gst_rate,barcode,size,colour,purchase_price,selling_price,stock_qty,min_stock_level\n"
        "CAT-01,Initial Saree Old,Saree,Nalli,,PCS,5.00,89090001,Free,Red,1000.00,1600.00,6.00,5.00\n"
        "CAT-01,Initial Saree Updated,Saree,Nalli,,PCS,5.00,89090001,Free,Red,1000.00,1800.00,8.00,5.00\n"
        "CAT-03,Denim Jeans,Jeans,Levis,,PCS,12.00,89090003,32,Indigo,900.00,1700.00,7.00,4.00\n"
    )
    res_dedup = svc.import_product_catalog_csv(csv_dedup, mode="deduplicate")
    assert res_dedup["deduped_in_file"] == 1
    assert res_dedup["updated"] == 1 and res_dedup["inserted"] == 1
    assert len(svc.search_variants("")) == 3

    # 3. Full Load: deletes previous 3 unused variants and loads 1 fresh item
    csv_full = (
        "sku,name,category,brand,fabric,unit_type,gst_rate,barcode,size,colour,purchase_price,selling_price,stock_qty,min_stock_level\n"
        "CAT-99,Fresh Catalog Item,Saree,Raymond,,PCS,5.00,89099999,Free,Gold,1200.00,2200.00,15.00,5.00\n"
    )
    res_full = svc.import_product_catalog_csv(csv_full, mode="full_load")
    assert res_full["deleted"] == 3 and res_full["inserted"] == 1
    final_vars = svc.search_variants("")
    assert len(final_vars) == 1 and final_vars[0].barcode == "89099999"


def test_pos_discount_clamping_and_calculation(db_session):
    from app.services.billing_service import calculate_pos_totals

    svc = BillingService(db_session, actor="disc-qa")
    v1 = svc.create_product_with_variant(
        name="Item A",
        category="Saree",
        brand="Nalli",
        fabric="Silk",
        unit_type="PCS",
        gst_rate=Decimal("0.00"),
        sku="D-01",
        barcode="89077001",
        size="Free",
        colour="Red",
        purchase_price=Decimal("50.00"),
        selling_price=Decimal("100.00"),
        stock_qty=Decimal("5.00"),
    )
    v2 = svc.create_product_with_variant(
        name="Item B",
        category="Saree",
        brand="Nalli",
        fabric="Silk",
        unit_type="PCS",
        gst_rate=Decimal("0.00"),
        sku="D-02",
        barcode="89077002",
        size="Free",
        colour="Blue",
        purchase_price=Decimal("200.00"),
        selling_price=Decimal("500.00"),
        stock_qty=Decimal("5.00"),
    )
    # Excess discount on v1 (150 > 100) must clamp to 100 and NOT reduce v2 (500)
    totals = calculate_pos_totals(
        [
            (v1, Decimal("1.00"), Decimal("150.00"), Decimal("100.00")),
            (v2, Decimal("1.00"), Decimal("10.00"), Decimal("500.00")),
        ],
        bill_discount=Decimal("50.00"),
        gst_enabled=False,
    )
    assert totals["item_discount_total"] == Decimal("110.00")
    assert totals["grand_total"] == Decimal("440.00")
    assert totals["items"][0]["discount_amount"] == Decimal("100.00")
    assert totals["items"][0]["line_total"] == Decimal("0.00")
    assert totals["items"][1]["line_total"] == Decimal("490.00")


def test_edit_fast_bill_manual_customer_and_manual_items(db_session):
    svc = BillingService(db_session, actor="fast-edit-qa")
    inv = svc.create_pos_invoice(
        customer_id=None,
        manual_customer_name="Ramesh Walkin",
        lines=[
            PosLineInput(
                variant_id=None,
                quantity=Decimal("1.00"),
                item_discount=Decimal("0.00"),
                unit_price=Decimal("500.00"),
                description="Custom Dupatta",
                unit_type="PCS",
                gst_rate=Decimal("0.00"),
            )
        ],
        paid_cash=Decimal("500.00"),
    )
    assert inv.version == 1
    assert inv.manual_customer_name == "Ramesh Walkin"

    updated = svc.update_pos_invoice(
        inv.id,
        customer_id=None,
        manual_customer_name="Ramesh Updated",
        lines=[
            PosLineInput(
                variant_id=None,
                quantity=Decimal("2.00"),
                item_discount=Decimal("50.00"),
                unit_price=Decimal("500.00"),
                description="Custom Dupatta",
                unit_type="PCS",
                gst_rate=Decimal("0.00"),
            )
        ],
        paid_cash=Decimal("950.00"),
    )
    assert updated.version == 2
    assert updated.manual_customer_name == "Ramesh Updated"
    assert updated.grand_total == Decimal("950.00")
    assert len(updated.items) == 1
    assert updated.items[0].variant_id is None
    assert updated.items[0].description == "Custom Dupatta"

















