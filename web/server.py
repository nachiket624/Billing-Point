"""FastAPI server exposing Billing Point POS & mobile camera barcode scanning on LAN."""

from __future__ import annotations

import argparse
import socket
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.database import init_db, session_scope
from app.i18n import TRANSLATIONS
from app.models import DocumentChangeLog
from app.services.auth_service import (
    authenticate_user,
    create_session_token,
    verify_session_token,
)
from app.services.system_service import configure_web_logging
from app.services.billing_service import (
    BillingService,
    PosLineInput,
    PurchaseLineInput,
    ReturnLineInput,
    calculate_pos_totals,
)
from app.services.change_tracker import sync_context_document
from app.services.desktop_print_service import (
    list_installed_printers,
    print_via_subprocess,
)
from app.services.receipt_service import (
    build_draft_invoice,
    format_html_invoice,
    format_return_bill_html,
    format_thermal_receipt,
    format_whatsapp_share,
)
from app.services.reports_service import ReportsService

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Billing Point Web POS", version="1.0.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# --- Pydantic Schemas ---
class PosLinePayload(BaseModel):
    variant_id: int | None = None
    quantity: Decimal = Field(gt=0)
    item_discount: Decimal = Field(default=Decimal("0.00"), ge=0)
    unit_price: Decimal | None = None
    description: str = ""
    unit_type: str = "PCS"
    gst_rate: Decimal = Decimal("0.00")


class InvoicePayload(BaseModel):
    customer_id: int | None = None
    manual_customer_name: str | None = None
    lines: list[PosLinePayload]
    bill_discount: Decimal = Decimal("0.00")
    paid_cash: Decimal = Decimal("0.00")
    paid_upi: Decimal = Decimal("0.00")
    paid_card: Decimal = Decimal("0.00")
    paid_store_credit: Decimal = Decimal("0.00")
    notes: str | None = None


class VariantPayload(BaseModel):
    sku: str = ""
    name: str
    category: str = "Saree"
    brand: str | None = None
    fabric: str | None = None
    unit_type: str = "PCS"
    gst_rate: Decimal = Decimal("5.00")
    barcode: str = ""
    size: str = "Free"
    colour: str = "Default"
    purchase_price: Decimal = Decimal("0.00")
    selling_price: Decimal = Decimal("0.00")
    stock_qty: Decimal = Decimal("0.00")


class StockUpdatePayload(BaseModel):
    stock_qty: Decimal
    purchase_price: Decimal | None = None
    selling_price: Decimal | None = None


class CatalogImportPayload(BaseModel):
    csv_text: str
    mode: str = "append"


class CustomerPayload(BaseModel):
    name: str
    phone: str
    gstin: str | None = None
    opening_udhaar: Decimal = Decimal("0.00")
    udhaar_balance: Decimal | None = None
    udhaar_reminder_enabled: bool | None = None
    udhaar_reminder_days: int | None = None
    next_reminder_date: date | None = None
    reminder_note: str | None = None


class CustomerReminderPayload(BaseModel):
    udhaar_reminder_enabled: bool = True
    udhaar_reminder_days: int | None = None
    next_reminder_date: date | None = None
    reminder_note: str | None = None
    clear_next_date: bool = False


class MarkRemindedPayload(BaseModel):
    snooze_days: int | None = None
    next_reminder_date: date | None = None
    reminder_note: str | None = None


class SupplierReminderPayload(BaseModel):
    payment_reminder_enabled: bool = True
    payment_reminder_days: int | None = None
    next_reminder_date: date | None = None
    reminder_note: str | None = None
    clear_next_date: bool = False


class CustomerCsvImportPayload(BaseModel):
    csv_text: str


class UdhaarPaymentPayload(BaseModel):
    amount: Decimal = Field(gt=0)
    payment_date: date | None = None
    payment_mode: str = "CASH"
    notes: str | None = None


class PurchasePayload(BaseModel):
    supplier_id: int
    supplier_invoice_no: str | None = None
    variant_id: int
    quantity: Decimal = Field(gt=0)
    unit_cost: Decimal = Field(ge=0)
    gst_rate: Decimal = Decimal("5.00")
    amount_paid: Decimal = Decimal("0.00")


class SupplierPaymentPayload(BaseModel):
    amount: Decimal = Field(gt=0)
    payment_date: date | None = None
    payment_mode: str = "BANK"
    reference_no: str | None = None
    notes: str | None = None


class ReturnLinePayload(BaseModel):
    returned_variant_id: int
    quantity: Decimal = Field(gt=0)
    action_type: str = "RETURN_CREDIT"
    exchange_variant_id: int | None = None


class ReturnPayload(BaseModel):
    invoice_id: int
    returned_variant_id: int | None = None
    quantity: Decimal = Field(default=Decimal("1"), gt=0)
    return_type: str = "RETURN_CREDIT"
    exchange_variant_id: int | None = None
    lines: list[ReturnLinePayload] | None = None
    notes: str | None = None
    deduct_from_udhaar: bool = True


class StoreSettingsPayload(BaseModel):
    store_name: str
    tagline: str | None = None
    phone: str | None = None
    email: str | None = None
    gstin: str | None = None
    address: str | None = None
    invoice_footer: str | None = None
    printer_type: str = "Normal Printer (A4 / A3 / A5)"
    paper_size: str = "A4 Standard"
    invoice_layout: str = "Detailed GST Tax Invoice"
    print_copies: int = 1
    show_udhaar_history: bool = True
    udhaar_history_limit: int = 3
    gst_enabled: bool = True
    store_credit_enabled: bool = False
    udhaar_reminder_enabled: bool = True
    udhaar_reminder_days: int = 7
    udhaar_reminder_min_amount: float = 0.0
    udhaar_reminder_message: str | None = None
    supplier_reminder_enabled: bool = True
    supplier_reminder_days: int = 7
    default_printer_name: str | None = None


class LoginPayload(BaseModel):
    username: str
    password: str


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    web_logger = configure_web_logging()
    web_logger.info("Billing Point Web POS server started")


@app.middleware("http")
async def log_web_requests(request: Request, call_next):
    t0 = time.perf_counter()
    web_logger = configure_web_logging()
    client_host = request.client.host if request.client else "-"
    path = request.url.path
    if path.startswith("/api/") and path not in (
        "/api/auth/login",
        "/api/auth/logout",
        "/api/i18n",
    ):
        sess = verify_session_token(request.cookies.get("bp_session"))
        if not sess:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            web_logger.warning(
                "%s %s -> 401 (%.1fms) client=%s",
                request.method,
                path,
                elapsed_ms,
                client_host,
            )
            return JSONResponse(
                status_code=401, content={"detail": "Authentication required"}
            )
        request.state.user = sess
    try:
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        web_logger.info(
            "%s %s -> %s (%.1fms) client=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            client_host,
        )
        return response
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        web_logger.exception(
            "%s %s -> ERROR (%.1fms) client=%s: %s",
            request.method,
            request.url.path,
            elapsed_ms,
            client_host,
            exc,
        )
        raise


@app.get("/", response_class=FileResponse)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/i18n")
def get_i18n() -> dict[str, dict[str, str]]:
    return TRANSLATIONS


@app.post("/api/auth/login")
def web_login(payload: LoginPayload) -> JSONResponse:
    with session_scope() as session:
        user = authenticate_user(session, payload.username, payload.password)
        if not user:
            raise HTTPException(
                status_code=401, detail="Invalid username or password"
            )
        token = create_session_token(user)
        resp = JSONResponse(content=user.to_snapshot())
        resp.set_cookie(
            key="bp_session",
            value=token,
            httponly=True,
            samesite="lax",
            max_age=60 * 60 * 24 * 7,
        )
        return resp


@app.post("/api/auth/logout")
def web_logout() -> JSONResponse:
    resp = JSONResponse(content={"status": "logged_out"})
    resp.delete_cookie("bp_session")
    return resp


@app.get("/api/auth/me")
def web_me(request: Request) -> dict[str, Any]:
    return getattr(request.state, "user", {})


@app.get("/api/dashboard")
def get_dashboard() -> dict[str, Any]:
    with session_scope() as session:
        svc = BillingService(session)
        rep = ReportsService(session)
        daily = rep.daily_sales_summary()
        breakdown = rep.payment_mode_breakdown()
        customers = svc.list_customers()
        low_stock = svc.list_low_stock_variants()
        invoices = svc.list_invoices()[:10]
        logs = svc.list_change_logs(limit=10)
        cat_brand = rep.category_brand_sales()
        return {
            "kpis": {
                "today_sales": float(daily["total_sales"]),
                "invoice_count": daily["invoice_count"],
                "cash_in_hand": float(daily["cash_in_hand"]),
                "upi_today": float(daily["upi_total"]),
                "card_today": float(daily["card_total"]),
                "total_cash": float(breakdown["Cash"]),
                "today_collected": float(
                    daily["cash_in_hand"] + daily["upi_total"] + daily["card_total"]
                ),
                "total_udhaar": float(
                    sum((c.udhaar_balance for c in customers), Decimal("0.00"))
                ),
                "low_stock_count": len(low_stock),
            },
            "charts": {
                "daily_7d": {
                    k: float(v) for k, v in rep.sales_trend_by_day(7).items()
                },
                "daily_30d": {
                    k: float(v) for k, v in rep.sales_trend_by_day(30).items()
                },
                "daily_profit_14d": {
                    str(r["label"]): float(r["profit"])
                    for r in rep.profit_trend_by_day(14)
                },
                "top_products": {
                    str(r["name"])[:22]: float(r["net_revenue"])
                    for r in rep.product_revenue_profit_report()[:8]
                },
                "by_category": {
                    k: float(v) for k, v in cat_brand["by_category"].items()
                },
                "by_brand": {k: float(v) for k, v in cat_brand["by_brand"].items()},
                "payment_modes": {
                    k: float(v) for k, v in rep.payment_mode_breakdown().items()
                },
            },
            "recent_invoices": [
                {
                    "id": i.id,
                    "invoice_number": i.invoice_number,
                    "customer_name": i.customer.name,
                    "status": i.status,
                    "grand_total": float(i.grand_total),
                }
                for i in invoices
            ],
            "low_stock": [
                {
                    "id": v.id,
                    "barcode": v.barcode,
                    "name": v.product.name,
                    "variant": f"{v.size}/{v.colour}",
                    "stock_qty": float(v.stock_qty),
                    "unit_type": v.product.unit_type,
                }
                for v in low_stock[:10]
            ],
            "recent_changes": [
                {
                    "timestamp": l.created_at.strftime("%Y-%m-%d %H:%M")
                    if l.created_at
                    else "",
                    "entity_type": l.entity_type,
                    "document_ref": l.document_ref,
                    "action": l.action,
                    "summary": l.summary,
                }
                for l in logs
            ],
            "udhaar_reminders": svc.list_udhaar_reminders(only_due=True),
            "supplier_reminders": svc.list_supplier_reminders(only_due=True),
        }


# --- Variants / Products ---
@app.get("/api/variants")
def list_variants(q: str = Query(default="")) -> list[dict[str, Any]]:
    with session_scope() as session:
        variants = BillingService(session).search_variants(q)
        return [
            {
                "id": v.id,
                "barcode": v.barcode,
                "sku": v.product.sku,
                "name": v.product.name,
                "category": v.product.category,
                "brand": v.product.brand,
                "size": v.size,
                "colour": v.colour,
                "unit_type": v.product.unit_type,
                "gst_rate": float(v.product.gst_rate),
                "purchase_price": float(v.purchase_price),
                "selling_price": float(v.selling_price),
                "stock_qty": float(v.stock_qty),
                "min_stock_level": float(v.min_stock_level),
            }
            for v in variants
        ]


@app.get("/api/variants/export-catalog")
def export_product_catalog() -> Response:
    with session_scope() as session:
        csv_text = BillingService(session).export_product_catalog_csv()
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=product_catalog.csv"},
    )


@app.post("/api/variants/import-catalog")
def import_product_catalog(payload: CatalogImportPayload) -> dict[str, Any]:
    try:
        with session_scope() as session:
            return BillingService(session, actor="web-pos").import_product_catalog_csv(
                payload.csv_text, mode=payload.mode
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/variants")
def create_variant(payload: VariantPayload) -> dict[str, Any]:
    try:
        with session_scope() as session:
            v = BillingService(session, actor="web-pos").create_product_with_variant(
                sku=payload.sku,
                name=payload.name,
                category=payload.category,
                brand=payload.brand,
                fabric=payload.fabric,
                unit_type=payload.unit_type,
                gst_rate=payload.gst_rate,
                barcode=payload.barcode,
                size=payload.size,
                colour=payload.colour,
                purchase_price=payload.purchase_price,
                selling_price=payload.selling_price,
                stock_qty=payload.stock_qty,
            )
            return {"id": v.id, "barcode": v.barcode, "name": v.product.name}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/variants/{variant_id}")
def update_variant(variant_id: int, payload: VariantPayload) -> dict[str, Any]:
    try:
        with session_scope() as session:
            v = BillingService(session, actor="web-pos").update_variant(
                variant_id,
                sku=payload.sku,
                name=payload.name,
                category=payload.category,
                brand=payload.brand,
                fabric=payload.fabric,
                unit_type=payload.unit_type,
                gst_rate=payload.gst_rate,
                barcode=payload.barcode,
                size=payload.size,
                colour=payload.colour,
                purchase_price=payload.purchase_price,
                selling_price=payload.selling_price,
                stock_qty=payload.stock_qty,
            )
            return {"id": v.id, "barcode": v.barcode, "name": v.product.name}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/variants/{variant_id}/stock")
def update_variant_stock(
    variant_id: int, payload: StockUpdatePayload
) -> dict[str, Any]:
    try:
        with session_scope() as session:
            v = BillingService(session, actor="web-pos").update_variant_stock(
                variant_id,
                stock_qty=payload.stock_qty,
                purchase_price=payload.purchase_price,
                selling_price=payload.selling_price,
            )
            return {"id": v.id, "stock_qty": float(v.stock_qty)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/variants/{variant_id}")
def delete_variant(variant_id: int) -> dict[str, Any]:
    try:
        with session_scope() as session:
            deleted = BillingService(session, actor="web-pos").delete_variant(variant_id)
            return {"deleted": deleted}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Customers & Udhaar ---
@app.get("/api/customers")
def list_customers(q: str = Query(default="")) -> list[dict[str, Any]]:
    with session_scope() as session:
        return [
            c.to_snapshot() for c in BillingService(session).list_customers(q)
        ]


@app.post("/api/customers")
def create_customer(payload: CustomerPayload) -> dict[str, Any]:
    with session_scope() as session:
        c = BillingService(session, actor="web-pos").create_customer(
            name=payload.name,
            phone=payload.phone,
            gstin=payload.gstin,
            opening_udhaar=payload.opening_udhaar,
            udhaar_reminder_enabled=(
                True
                if payload.udhaar_reminder_enabled is None
                else payload.udhaar_reminder_enabled
            ),
            udhaar_reminder_days=payload.udhaar_reminder_days,
            next_reminder_date=payload.next_reminder_date,
            reminder_note=payload.reminder_note,
        )
        return c.to_snapshot()


@app.put("/api/customers/{customer_id}")
def update_customer(customer_id: int, payload: CustomerPayload) -> dict[str, Any]:
    try:
        with session_scope() as session:
            c = BillingService(session, actor="web-pos").update_customer(
                customer_id,
                name=payload.name,
                phone=payload.phone,
                gstin=payload.gstin,
                udhaar_balance=payload.udhaar_balance,
                udhaar_reminder_enabled=payload.udhaar_reminder_enabled,
                udhaar_reminder_days=payload.udhaar_reminder_days,
                next_reminder_date=payload.next_reminder_date,
                reminder_note=payload.reminder_note,
            )
            return c.to_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/customers/{customer_id}")
def delete_customer(customer_id: int) -> dict[str, Any]:
    try:
        with session_scope() as session:
            deleted = BillingService(session, actor="web-pos").delete_customer(
                customer_id
            )
            return {"deleted": deleted}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/customers/{customer_id}/reminder")
def update_customer_reminder(
    customer_id: int, payload: CustomerReminderPayload
) -> dict[str, Any]:
    try:
        with session_scope() as session:
            c = BillingService(session, actor="web-pos").update_customer_reminder(
                customer_id,
                udhaar_reminder_enabled=payload.udhaar_reminder_enabled,
                udhaar_reminder_days=payload.udhaar_reminder_days,
                next_reminder_date=payload.next_reminder_date,
                reminder_note=payload.reminder_note,
                clear_next_date=payload.clear_next_date,
            )
            return c.to_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/customers/{customer_id}/mark-reminded")
def mark_customer_reminded(
    customer_id: int, payload: MarkRemindedPayload | None = None
) -> dict[str, Any]:
    try:
        with session_scope() as session:
            c = BillingService(session, actor="web-pos").mark_udhaar_reminded(
                customer_id,
                snooze_days=payload.snooze_days if payload else None,
                next_reminder_date=payload.next_reminder_date if payload else None,
                reminder_note=payload.reminder_note if payload else None,
            )
            return c.to_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/customers/import-template", response_class=HTMLResponse)
def download_customer_csv_template() -> HTMLResponse:
    return HTMLResponse(
        content=BillingService.customer_csv_template(),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="customer_udhaar_template.csv"'
        },
    )


@app.post("/api/customers/import-csv")
def import_customers_csv_endpoint(payload: CustomerCsvImportPayload) -> dict[str, Any]:
    try:
        with session_scope() as session:
            return BillingService(session, actor="web-pos").import_customers_csv(
                payload.csv_text
            )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/udhaar-payments")
def list_udhaar_payments(customer_id: int | None = None) -> list[dict[str, Any]]:
    with session_scope() as session:
        rows = BillingService(session).list_udhaar_payments(customer_id)
        return [
            {**r.to_snapshot(), "customer_name": r.customer.name}
            for r in rows
        ]


@app.post("/api/customers/{customer_id}/udhaar")
def pay_udhaar(customer_id: int, payload: UdhaarPaymentPayload) -> dict[str, Any]:
    try:
        with session_scope() as session:
            c = BillingService(session, actor="web-pos").record_udhaar_payment(
                customer_id,
                payload.amount,
                payment_date=payload.payment_date,
                payment_mode=payload.payment_mode,
                notes=payload.notes,
            )
            return c.to_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- POS Invoices ---
@app.get("/api/invoices")
def list_invoices(q: str = Query(default="")) -> list[dict[str, Any]]:
    with session_scope() as session:
        invoices = BillingService(session).list_invoices(search=q)
        return [
            {
                **inv.to_snapshot(),
                "customer_name": inv.display_customer_name,
                "customer_phone": "" if inv.customer.phone == "0000000000" else inv.customer.phone,
            }
            for inv in invoices
        ]


@app.get("/api/invoices/{invoice_id}")
def get_invoice(
    invoice_id: int,
    show_history: bool | None = None,
    history_limit: int | None = None,
) -> dict[str, Any]:
    with session_scope() as session:
        svc = BillingService(session)
        inv = svc.get_invoice(invoice_id)
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        store = svc.get_store_settings()
        use_history = (
            show_history
            if show_history is not None
            else bool(store.show_udhaar_history)
        )
        limit = (
            max(1, min(20, history_limit))
            if history_limit is not None
            else int(store.udhaar_history_limit)
        )
        ledger = (
            svc.get_customer_recent_ledger(inv.customer_id, limit=limit)
            if use_history
            else []
        )
        wa_msg, wa_url = format_whatsapp_share(inv, store=store)
        return {
            **inv.to_snapshot(),
            "customer_name": inv.display_customer_name,
            "customer_phone": "" if inv.customer.phone == "0000000000" else inv.customer.phone,
            "thermal_text": format_thermal_receipt(
                inv,
                store=store,
                ledger_entries=ledger,
                show_udhaar_history=use_history,
            ),
            "whatsapp_message": wa_msg,
            "whatsapp_url": wa_url,
        }


@app.get("/api/invoices/{invoice_id}/print", response_class=HTMLResponse)
def print_invoice_html(
    invoice_id: int,
    show_history: bool | None = None,
    history_limit: int | None = None,
    preview: bool = False,
) -> HTMLResponse:
    with session_scope() as session:
        svc = BillingService(session)
        inv = svc.get_invoice(invoice_id)
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        store = svc.get_store_settings()
        use_history = (
            show_history
            if show_history is not None
            else bool(store.show_udhaar_history)
        )
        limit = (
            max(1, min(20, history_limit))
            if history_limit is not None
            else int(store.udhaar_history_limit)
        )
        ledger = (
            svc.get_customer_recent_ledger(inv.customer_id, limit=limit)
            if use_history
            else []
        )
        is_normal = "Normal" in store.printer_type or store.paper_size.startswith("A")
        if is_normal:
            html = format_html_invoice(
                inv,
                store=store,
                ledger_entries=ledger,
                show_udhaar_history=use_history,
            )
        else:
            thermal_txt = format_thermal_receipt(
                inv,
                store=store,
                ledger_entries=ledger,
                show_udhaar_history=use_history,
            )
            escaped = (
                thermal_txt.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )
            roll_mm = "80mm" if "3-inch" in store.paper_size else "58mm"
            font_px = "10px" if "3-inch" in store.paper_size else "9px"
            html = (
                f"<html><head><style>@page {{ size: {roll_mm} auto; margin: 2mm; }}</style></head>"
                "<body style='font-family:Consolas,monospace; color:#000; background:#F8FAFC; padding:8px; margin:0;'>"
                f"<pre style='background:#fff; color:#000; padding:8px; border:1px solid #CBD5E1; border-radius:6px; "
                f"display:inline-block; font-size:{font_px}; line-height:1.3; margin:0;'>"
                f"{escaped}</pre></body></html>"
            )
        if not preview:
            html = html.replace(
                "</body>",
                "<script>window.onload = () => window.print();</script></body>",
            )
        return HTMLResponse(
            content=html,
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )


@app.post("/api/invoices/{invoice_id}/print-desktop")
def print_invoice_to_desktop_printer(
    invoice_id: int,
    show_history: bool | None = None,
    history_limit: int | None = None,
) -> dict[str, Any]:
    with session_scope() as session:
        svc = BillingService(session)
        inv = svc.get_invoice(invoice_id)
        if not inv:
            raise HTTPException(status_code=404, detail="Invoice not found")
        store = svc.get_store_settings()
        use_history = (
            show_history
            if show_history is not None
            else bool(store.show_udhaar_history)
        )
        limit = (
            max(1, min(20, history_limit))
            if history_limit is not None
            else int(store.udhaar_history_limit)
        )
        ledger = (
            svc.get_customer_recent_ledger(inv.customer_id, limit=limit)
            if use_history
            else []
        )
        is_normal = "Normal" in store.printer_type or store.paper_size.startswith("A")
        html_content = (
            format_html_invoice(
                inv,
                store=store,
                ledger_entries=ledger,
                show_udhaar_history=use_history,
            )
            if is_normal
            else ""
        )
        text_content = (
            ""
            if is_normal
            else format_thermal_receipt(
                inv,
                store=store,
                ledger_entries=ledger,
                show_udhaar_history=use_history,
            )
        )
        inv_number = inv.invoice_number
        paper_size = store.paper_size
        copies = store.print_copies
        printer_name = store.default_printer_name

    try:
        used_printer = print_via_subprocess(
            html_content=html_content,
            text_content=text_content,
            paper_size=paper_size,
            copies=copies,
            printer_name=printer_name,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Desktop print failed: {exc}") from exc

    return {
        "status": "printed",
        "invoice_number": inv_number,
        "printer": used_printer,
    }


@app.post("/api/invoices/preview", response_class=HTMLResponse)
def preview_draft_invoice_html(
    payload: InvoicePayload,
    show_history: bool | None = None,
    history_limit: int | None = None,
) -> HTMLResponse:
    with session_scope() as session:
        svc = BillingService(session)
        if payload.customer_id is None:
            cust = svc.get_or_create_walkin_customer()
        else:
            cust = next(
                (c for c in svc.list_customers() if c.id == payload.customer_id), None
            )
            if not cust:
                raise HTTPException(status_code=404, detail="Customer not found")
        variants = {v.id: v for v in svc.search_variants("")}
        resolved = []
        for line in payload.lines:
            if line.variant_id is not None:
                v = variants.get(line.variant_id)
                if not v:
                    raise HTTPException(
                        status_code=404, detail=f"Variant {line.variant_id} not found"
                    )
                resolved.append(
                    (
                        v,
                        Decimal(str(line.quantity)),
                        Decimal(str(line.item_discount)),
                        Decimal(str(line.unit_price))
                        if line.unit_price is not None
                        else None,
                    )
                )
            else:
                resolved.append(
                    (
                        None,
                        Decimal(str(line.quantity)),
                        Decimal(str(line.item_discount)),
                        Decimal(str(line.unit_price or 0)),
                        {
                            "description": line.description or "Quick Item",
                            "unit_type": line.unit_type or "PCS",
                            "gst_rate": Decimal(str(line.gst_rate)),
                        },
                    )
                )
        store = svc.get_store_settings()
        totals = calculate_pos_totals(
            resolved,
            bill_discount=Decimal(str(payload.bill_discount)),
            gst_enabled=bool(store.gst_enabled),
        )
        draft = build_draft_invoice(
            cust,
            totals,
            paid_cash=Decimal(str(payload.paid_cash)),
            paid_upi=Decimal(str(payload.paid_upi)),
            paid_card=Decimal(str(payload.paid_card)),
            paid_store_credit=Decimal(str(payload.paid_store_credit)),
            manual_customer_name=payload.manual_customer_name,
        )
        use_history = (
            show_history
            if show_history is not None
            else bool(store.show_udhaar_history)
        )
        limit = (
            max(1, min(20, history_limit))
            if history_limit is not None
            else int(store.udhaar_history_limit)
        )
        ledger = (
            svc.get_customer_recent_ledger(cust.id, limit=limit)
            if use_history
            else []
        )
        is_normal = "Normal" in store.printer_type or store.paper_size.startswith("A")
        if is_normal:
            html = format_html_invoice(
                draft,  # type: ignore[arg-type]
                store=store,
                ledger_entries=ledger,
                show_udhaar_history=use_history,
            )
        else:
            thermal_txt = format_thermal_receipt(
                draft,  # type: ignore[arg-type]
                store=store,
                ledger_entries=ledger,
                show_udhaar_history=use_history,
            )
            escaped = (
                thermal_txt.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )
            roll_mm = "80mm" if "3-inch" in store.paper_size else "58mm"
            font_px = "10px" if "3-inch" in store.paper_size else "9px"
            html = (
                f"<html><head><style>@page {{ size: {roll_mm} auto; margin: 2mm; }}</style></head>"
                "<body style='font-family:Consolas,monospace; color:#000; background:#F8FAFC; padding:8px; margin:0;'>"
                f"<pre style='background:#fff; color:#000; padding:8px; border:1px solid #CBD5E1; border-radius:6px; "
                f"display:inline-block; font-size:{font_px}; line-height:1.3; margin:0;'>"
                f"{escaped}</pre></body></html>"
            )
        return HTMLResponse(
            content=html,
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )


@app.post("/api/invoices")
def create_invoice(payload: InvoicePayload) -> dict[str, Any]:
    try:
        with session_scope() as session:
            svc = BillingService(session, actor="web-pos")
            inv = svc.create_pos_invoice(
                customer_id=payload.customer_id,
                manual_customer_name=payload.manual_customer_name,
                lines=[
                    PosLineInput(
                        variant_id=l.variant_id,
                        quantity=l.quantity,
                        item_discount=l.item_discount,
                        unit_price=l.unit_price,
                        description=l.description,
                        unit_type=l.unit_type,
                        gst_rate=l.gst_rate,
                    )
                    for l in payload.lines
                ],
                bill_discount=payload.bill_discount,
                paid_cash=payload.paid_cash,
                paid_upi=payload.paid_upi,
                paid_card=payload.paid_card,
                paid_store_credit=payload.paid_store_credit,
                issue_date=date.today(),
                notes=payload.notes,
            )
            return inv.to_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/invoices/{invoice_id}")
def update_invoice(invoice_id: int, payload: InvoicePayload) -> dict[str, Any]:
    try:
        with session_scope() as session:
            svc = BillingService(session, actor="web-pos")
            inv = svc.update_pos_invoice(
                invoice_id,
                customer_id=payload.customer_id,
                manual_customer_name=payload.manual_customer_name,
                lines=[
                    PosLineInput(
                        variant_id=l.variant_id,
                        quantity=l.quantity,
                        item_discount=l.item_discount,
                        unit_price=l.unit_price,
                        description=l.description,
                        unit_type=l.unit_type,
                        gst_rate=l.gst_rate,
                    )
                    for l in payload.lines
                ],
                bill_discount=payload.bill_discount,
                paid_cash=payload.paid_cash,
                paid_upi=payload.paid_upi,
                paid_card=payload.paid_card,
                paid_store_credit=payload.paid_store_credit,
                notes=payload.notes,
            )
            return inv.to_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Suppliers, Purchases & Returns ---
@app.get("/api/suppliers")
def list_suppliers() -> list[dict[str, Any]]:
    with session_scope() as session:
        return [s.to_snapshot() for s in BillingService(session).list_suppliers()]


@app.get("/api/purchases")
def list_purchases() -> list[dict[str, Any]]:
    with session_scope() as session:
        return [
            {**p.to_snapshot(), "supplier_name": p.supplier.name}
            for p in BillingService(session).list_purchases()
        ]


@app.post("/api/purchases")
def create_purchase(payload: PurchasePayload) -> dict[str, Any]:
    try:
        with session_scope() as session:
            p = BillingService(session, actor="web-pos").create_purchase(
                supplier_id=payload.supplier_id,
                supplier_invoice_no=payload.supplier_invoice_no,
                lines=[
                    PurchaseLineInput(
                        variant_id=payload.variant_id,
                        quantity=payload.quantity,
                        unit_cost=payload.unit_cost,
                        gst_rate=payload.gst_rate,
                    )
                ],
                amount_paid=payload.amount_paid,
            )
            return p.to_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/supplier-payments")
def list_supplier_payments(supplier_id: int | None = None) -> list[dict[str, Any]]:
    with session_scope() as session:
        rows = BillingService(session).list_supplier_payments(supplier_id)
        return [{**r.to_snapshot(), "supplier_name": r.supplier.name} for r in rows]


@app.post("/api/suppliers/{supplier_id}/payments")
def record_supplier_payment(
    supplier_id: int, payload: SupplierPaymentPayload
) -> dict[str, Any]:
    try:
        with session_scope() as session:
            s = BillingService(session, actor="web-pos").record_supplier_payment(
                supplier_id,
                payload.amount,
                payment_date=payload.payment_date,
                payment_mode=payload.payment_mode,
                reference_no=payload.reference_no,
                notes=payload.notes,
            )
            return s.to_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/suppliers/{supplier_id}/reminder")
def update_supplier_reminder(
    supplier_id: int, payload: SupplierReminderPayload
) -> dict[str, Any]:
    try:
        with session_scope() as session:
            s = BillingService(session, actor="web-pos").update_supplier_reminder(
                supplier_id,
                payment_reminder_enabled=payload.payment_reminder_enabled,
                payment_reminder_days=payload.payment_reminder_days,
                next_reminder_date=payload.next_reminder_date,
                reminder_note=payload.reminder_note,
                clear_next_date=payload.clear_next_date,
            )
            return s.to_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/suppliers/{supplier_id}/mark-reminded")
def mark_supplier_reminded(
    supplier_id: int, payload: MarkRemindedPayload | None = None
) -> dict[str, Any]:
    try:
        with session_scope() as session:
            s = BillingService(session, actor="web-pos").mark_supplier_reminded(
                supplier_id,
                snooze_days=payload.snooze_days if payload else None,
                next_reminder_date=payload.next_reminder_date if payload else None,
                reminder_note=payload.reminder_note if payload else None,
            )
            return s.to_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/returns")
def list_returns() -> list[dict[str, Any]]:
    with session_scope() as session:
        return [
            {
                **r.to_snapshot(),
                "invoice_number": r.invoice.invoice_number,
                "customer_name": r.customer.name,
            }
            for r in BillingService(session).list_sales_returns()
        ]


@app.post("/api/returns")
def create_return(payload: ReturnPayload) -> dict[str, Any]:
    try:
        with session_scope() as session:
            svc = BillingService(session, actor="web-pos")
            if payload.lines:
                r = svc.create_multi_sales_return(
                    invoice_id=payload.invoice_id,
                    lines=[
                        ReturnLineInput(
                            returned_variant_id=l.returned_variant_id,
                            quantity=l.quantity,
                            action_type=l.action_type,
                            exchange_variant_id=l.exchange_variant_id,
                        )
                        for l in payload.lines
                    ],
                    notes=payload.notes,
                    deduct_from_udhaar=payload.deduct_from_udhaar,
                )
            else:
                if not payload.returned_variant_id:
                    raise ValueError("Select a returned item")
                r = svc.create_sales_return(
                    invoice_id=payload.invoice_id,
                    returned_variant_id=payload.returned_variant_id,
                    quantity=payload.quantity,
                    return_type=payload.return_type,
                    exchange_variant_id=payload.exchange_variant_id,
                    notes=payload.notes,
                    deduct_from_udhaar=payload.deduct_from_udhaar,
                )
            return r.to_snapshot()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/returns/{return_id}/print", response_class=HTMLResponse)
def print_return_html(return_id: int) -> HTMLResponse:
    with session_scope() as session:
        svc = BillingService(session)
        r = svc.get_sales_return(return_id)
        if not r:
            raise HTTPException(status_code=404, detail="Return not found")
        store = svc.get_store_settings()
        html = format_return_bill_html(r, store=store)
        html = html.replace(
            "</body>",
            "<script>window.onload = () => window.print();</script></body>",
        )
        return HTMLResponse(
            content=html,
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )


# --- Reports, Change Tracking & Store Settings ---
@app.get("/api/reports")
def get_reports() -> dict[str, Any]:
    with session_scope() as session:
        rep = ReportsService(session)
        return {
            "daily": rep.daily_sales_summary(),
            "profit": rep.profit_report(),
            "period_summary": rep.profit_by_period(),
            "profit_trend": rep.profit_trend_by_day(14),
            "product_profit": rep.product_revenue_profit_report(),
            "gst": rep.gst_reports(),
            "category_brand": rep.category_brand_sales(),
            "velocity": rep.item_velocity_report(),
        }


@app.get("/api/changes")
def list_changes(
    entity_type: str = Query(default="ALL"), q: str = Query(default="")
) -> list[dict[str, Any]]:
    with session_scope() as session:
        logs = BillingService(session).list_change_logs(
            entity_type=entity_type, doc_ref=q
        )
        return [
            {
                "id": l.id,
                "timestamp": l.created_at.strftime("%Y-%m-%d %H:%M:%S")
                if l.created_at
                else "",
                "entity_type": l.entity_type,
                "document_ref": l.document_ref,
                "version": l.version,
                "action": l.action,
                "actor": l.actor,
                "summary": l.summary,
                "diff_json": l.diff_json,
            }
            for l in logs
        ]


@app.post("/api/changes/sync-context")
def sync_context() -> dict[str, str]:
    with session_scope() as session:
        path = sync_context_document(session)
        return {"synced": str(path)}


@app.get("/api/sync-state")
def get_sync_state() -> dict[str, int]:
    with session_scope() as session:
        latest_id = session.scalar(select(func.max(DocumentChangeLog.id))) or 0
        return {"latest_change_id": int(latest_id)}


@app.get("/api/printers")
def get_desktop_printers() -> dict[str, list[str]]:
    return {"printers": list_installed_printers()}


@app.get("/api/settings")
def get_settings() -> dict[str, Any]:
    with session_scope() as session:
        return BillingService(session).get_store_settings().to_snapshot()


@app.put("/api/settings")
def update_settings(payload: StoreSettingsPayload) -> dict[str, Any]:
    with session_scope() as session:
        row = BillingService(session, actor="web-pos").update_store_settings(
            store_name=payload.store_name,
            tagline=payload.tagline,
            phone=payload.phone,
            email=payload.email,
            gstin=payload.gstin,
            address=payload.address,
            invoice_footer=payload.invoice_footer,
            printer_type=payload.printer_type,
            paper_size=payload.paper_size,
            invoice_layout=payload.invoice_layout,
            print_copies=payload.print_copies,
            show_udhaar_history=payload.show_udhaar_history,
            udhaar_history_limit=payload.udhaar_history_limit,
            gst_enabled=payload.gst_enabled,
            store_credit_enabled=payload.store_credit_enabled,
            udhaar_reminder_enabled=payload.udhaar_reminder_enabled,
            udhaar_reminder_days=payload.udhaar_reminder_days,
            udhaar_reminder_min_amount=Decimal(str(payload.udhaar_reminder_min_amount or 0)),
            udhaar_reminder_message=payload.udhaar_reminder_message,
            supplier_reminder_enabled=payload.supplier_reminder_enabled,
            supplier_reminder_days=payload.supplier_reminder_days,
            default_printer_name=payload.default_printer_name,
        )
        return row.to_snapshot()


def _detect_lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def main() -> None:
    parser = argparse.ArgumentParser(description="Billing Point Web POS Server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--ssl-certfile", default=None)
    parser.add_argument("--ssl-keyfile", default=None)
    args = parser.parse_args()

    lan_ip = _detect_lan_ip()
    scheme = "https" if args.ssl_certfile else "http"
    print(f"Billing Point Web POS running on:")
    print(f"  Local : {scheme}://127.0.0.1:{args.port}")
    print(f"  LAN   : {scheme}://{lan_ip}:{args.port}  (open on mobile/tablet)")
    uvicorn.run(
        "web.server:app",
        host=args.host,
        port=args.port,
        ssl_certfile=args.ssl_certfile,
        ssl_keyfile=args.ssl_keyfile,
    )


if __name__ == "__main__":
    main()
