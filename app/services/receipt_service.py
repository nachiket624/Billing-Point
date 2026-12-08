"""Thermal/A4/A5 invoice, barcode label, and WhatsApp share formatters."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from html import escape
from types import SimpleNamespace
from urllib.parse import quote

from app.models import Invoice, ProductVariant, SalesReturn, StoreSettings, UdhaarPayment

PAPER_WIDTHS = {
    "Thermal 2-inch (58mm)": 32,
    "Thermal 3-inch (80mm)": 48,
    "A6 Quarter-Page": 48,
    "A5 Half-Page": 64,
    "A4 Standard": 80,
    "A3 Large": 96,
}

PAGE_TYPOGRAPHY: dict[str, dict[str, object]] = {
    "Thermal 2-inch (58mm)": {
        "css_page": "58mm auto",
        "css_margin": "2mm",
        "body_margin": "2px",
        "title_pt": "12px",
        "sub_pt": "8px",
        "body_pt": "8px",
        "table_pt": "8px",
        "cell_pad": "1",
        "sec_gap": "3px",
        "box_pad": "3px",
        "grand_pt": "10px",
        "udhaar_pt": "8px",
        "footer_pt": "8px",
    },
    "Thermal 3-inch (80mm)": {
        "css_page": "80mm auto",
        "css_margin": "2.5mm",
        "body_margin": "3px",
        "title_pt": "14px",
        "sub_pt": "9px",
        "body_pt": "9px",
        "table_pt": "9px",
        "cell_pad": "2",
        "sec_gap": "4px",
        "box_pad": "4px",
        "grand_pt": "11px",
        "udhaar_pt": "8px",
        "footer_pt": "8px",
    },
    "A6 Quarter-Page": {
        "css_page": "A6",
        "css_margin": "2mm",
        "body_margin": "0px",
        "title_pt": "11px",
        "sub_pt": "7px",
        "body_pt": "8px",
        "table_pt": "7px",
        "cell_pad": "1",
        "sec_gap": "2px",
        "box_pad": "2px",
        "grand_pt": "9px",
        "udhaar_pt": "7px",
        "footer_pt": "7px",
    },
    "A5 Half-Page": {
        "css_page": "A5",
        "css_margin": "6mm",
        "body_margin": "4px",
        "title_pt": "15px",
        "sub_pt": "9px",
        "body_pt": "10px",
        "table_pt": "9px",
        "cell_pad": "3",
        "sec_gap": "6px",
        "box_pad": "5px",
        "grand_pt": "11px",
        "udhaar_pt": "8px",
        "footer_pt": "9px",
    },
    "A4 Standard": {
        "css_page": "A4",
        "css_margin": "10mm",
        "body_margin": "8px",
        "title_pt": "18px",
        "sub_pt": "10px",
        "body_pt": "11px",
        "table_pt": "10px",
        "cell_pad": "4",
        "sec_gap": "8px",
        "box_pad": "7px",
        "grand_pt": "13px",
        "udhaar_pt": "10px",
        "footer_pt": "10px",
    },
    "A3 Large": {
        "css_page": "A3",
        "css_margin": "12mm",
        "body_margin": "10px",
        "title_pt": "21px",
        "sub_pt": "11px",
        "body_pt": "12px",
        "table_pt": "11px",
        "cell_pad": "5",
        "sec_gap": "10px",
        "box_pad": "8px",
        "grand_pt": "14px",
        "udhaar_pt": "11px",
        "footer_pt": "11px",
    },
}


def _cust_name_label(invoice: object) -> str:
    manual = getattr(invoice, "manual_customer_name", None)
    if manual and str(manual).strip():
        return str(manual).strip()
    cust = getattr(invoice, "customer", None)
    return cust.name if cust else "Walk-in Customer"


def _cust_phone_suffix(invoice: object) -> str:
    cust = getattr(invoice, "customer", None)
    ph = cust.phone if cust else ""
    if not ph or ph == "0000000000":
        return ""
    return f" ({ph})"


def build_draft_invoice(
    customer: object,
    totals: dict[str, object],
    *,
    paid_cash: Decimal = Decimal("0.00"),
    paid_upi: Decimal = Decimal("0.00"),
    paid_card: Decimal = Decimal("0.00"),
    paid_store_credit: Decimal = Decimal("0.00"),
    invoice_number: str = "DRAFT PREVIEW",
    version: int = 1,
    issue_date: date | None = None,
    manual_customer_name: str | None = None,
) -> SimpleNamespace:
    """Build an in-memory Invoice-like object for live POS draft preview without DB writes."""
    grand = Decimal(str(totals["grand_total"]))
    total_paid = paid_cash + paid_upi + paid_card + paid_store_credit
    udhaar_added = max(Decimal("0.00"), grand - total_paid)
    items = [SimpleNamespace(**dict(row)) for row in totals["items"]]  # type: ignore[arg-type]
    return SimpleNamespace(
        invoice_number=invoice_number,
        version=version,
        issue_date=issue_date or date.today(),
        customer=customer,
        manual_customer_name=manual_customer_name,
        items=items,
        subtotal=Decimal(str(totals["subtotal"])),
        item_discount_total=Decimal(str(totals["item_discount_total"])),
        bill_discount=Decimal(str(totals["bill_discount"])),
        gst_total=Decimal(str(totals["gst_total"])),
        grand_total=grand,
        paid_cash=paid_cash,
        paid_upi=paid_upi,
        paid_card=paid_card,
        paid_store_credit=paid_store_credit,
        udhaar_added=udhaar_added,
        status="DRAFT",
    )


def format_html_invoice(
    invoice: Invoice,
    *,
    store: StoreSettings | None = None,
    udhaar_history: list[UdhaarPayment] | None = None,
    ledger_entries: list[dict[str, str]] | None = None,
    show_udhaar_history: bool | None = None,
) -> str:
    """Render an HTML GST invoice for A4/A3/A5 normal printers & QPrintPreviewDialog."""
    name = store.store_name if store else "Billing Point Textiles"
    tagline = (store.tagline or "") if store else ""
    address = (store.address or "") if store else ""
    phone = (store.phone or "") if store else ""
    email = (store.email or "") if store else ""
    gstin = (store.gstin or "") if store else ""
    gst_enabled = (invoice.gst_total > 0) or (
        bool(getattr(store, "gst_enabled", True)) if store else True
    )
    layout = store.invoice_layout if store else "Compact POS"
    paper = store.paper_size if store else "A4 Standard"
    typo = PAGE_TYPOGRAPHY.get(paper, PAGE_TYPOGRAPHY["A4 Standard"])
    footer = (
        store.invoice_footer
        if store and store.invoice_footer
        else "Thank you for shopping with us!"
    )
    if layout == "Detailed GST Tax Invoice":
        accent = "#1E293B"
        soft_bg = "#F1F5F9"
        row_border = "1px solid #CBD5E1"
        badge_text = "GST TAX INVOICE" if gst_enabled else "RETAIL TAX INVOICE"
    elif layout == "Modern Retail":
        accent = "#4F46E5"
        soft_bg = "#EEF2FF"
        row_border = "1px solid #E2E8F0"
        badge_text = "RETAIL INVOICE"
    else:
        accent = "#2563EB"
        soft_bg = "#EFF6FF"
        row_border = "1px solid #E2E8F0"
        badge_text = "TAX INVOICE" if gst_enabled else "BILL / INVOICE"

    is_compact_page = "A6" in paper or "Thermal" in paper
    rows_html = []
    for idx, item in enumerate(invoice.items, start=1):
        gst_text = (
            f"{item.gst_rate:.0f}%"
            if is_compact_page
            else f"{item.gst_rate:.0f}% (Rs. {item.gst_amount:.2f})"
        )
        gst_cell = (
            f"<td style='text-align:right; border-bottom:{row_border}; white-space:nowrap;'>{gst_text}</td>"
            if gst_enabled
            else ""
        )
        rows_html.append(
            f"<tr>"
            f"<td style='border-bottom:{row_border};'>{idx}</td>"
            f"<td style='border-bottom:{row_border};'>{item.description}</td>"
            f"<td style='text-align:right; border-bottom:{row_border}; white-space:nowrap;'>{item.quantity} {item.unit_type}</td>"
            f"<td style='text-align:right; border-bottom:{row_border}; white-space:nowrap;'>{item.unit_price:.2f}</td>"
            f"<td style='text-align:right; border-bottom:{row_border}; white-space:nowrap;'>{item.discount_amount:.2f}</td>"
            f"{gst_cell}"
            f"<td style='text-align:right; border-bottom:{row_border}; white-space:nowrap;'><b>{item.line_total:.2f}</b></td>"
            f"</tr>"
        )

    show_history = (
        show_udhaar_history
        if show_udhaar_history is not None
        else (bool(getattr(store, "show_udhaar_history", True)) if store else True)
    )
    udhaar_html = (
        _format_udhaar_html_section(
            invoice,
            udhaar_history,
            ledger_entries,
            font_pt=str(typo["udhaar_pt"]),
            box_pad=str(typo["box_pad"]),
            sec_gap=str(typo["sec_gap"]),
        )
        if show_history
        else ""
    )

    meta_parts = [p for p in [address, f"Ph: {phone}" if phone else "", email, (f"GSTIN: {gstin}" if (gst_enabled and gstin) else "")] if p]
    meta_line = " | ".join(meta_parts)

    return f"""
    <html>
    <head>
      <style>
        @page {{ size: {typo['css_page']}; margin: {typo['css_margin']}; }}
        body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #000000; margin: {typo['body_margin']}; font-size: {typo['body_pt']}; line-height: 1.2; }}
        table, td, th {{ font-size: {typo['table_pt']}; }}
      </style>
    </head>
    <body>
      <table width="100%" cellspacing="0" cellpadding="0" style="border-bottom: 1.5px solid {accent}; padding-bottom: {typo['sec_gap']}; margin-bottom: {typo['sec_gap']};">
        <tr>
          <td valign="top">
            <div style="margin: 0; color: {accent}; font-size: {typo['title_pt']}; font-weight: 700;">{name}</div>
            {f'<div style="margin: 1px 0; color: #1E293B; font-size: {typo["sub_pt"]};">{tagline}</div>' if tagline else ''}
            {f'<div style="margin: 1px 0; font-size: {typo["sub_pt"]}; color: #111827;">{meta_line}</div>' if meta_line else ''}
          </td>
          <td valign="top" style="text-align: right;">
            <span style="background:{soft_bg}; color:{accent}; padding:2px 6px; border-radius:4px; font-weight:700; font-size:{typo['sub_pt']};">{badge_text}</span>
          </td>
        </tr>
      </table>
      <table width="100%" cellspacing="0" cellpadding="1" style="margin-bottom: {typo['sec_gap']}; font-size: {typo['body_pt']};">
        <tr>
          <td valign="top">
            <b>Bill To:</b> {_cust_name_label(invoice)}{_cust_phone_suffix(invoice)}
            {('<br/>GSTIN: ' + invoice.customer.gstin) if (gst_enabled and invoice.customer.gstin) else ''}
          </td>
          <td valign="top" style="text-align: right;">
            <b>Invoice #:</b> {invoice.invoice_number} (v{invoice.version})<br/>
            <b>Date:</b> {invoice.issue_date.isoformat()}
          </td>
        </tr>
      </table>
      <table width="100%" cellspacing="0" cellpadding="{typo['cell_pad']}" style="border-collapse: collapse; font-size: {typo['table_pt']};">
        <thead>
          <tr style="background-color: {soft_bg}; border-bottom: 1.5px solid {accent};">
            <th align="left">#</th>
            <th align="left">Item Description</th>
            <th align="right">Qty</th>
            <th align="right">Rate</th>
            <th align="right">Disc</th>
            {'<th align="right">GST</th>' if gst_enabled else ''}
            <th align="right">Amount</th>
          </tr>
        </thead>
        <tbody>{''.join(rows_html)}</tbody>
      </table>
      <table width="100%" cellspacing="0" cellpadding="2" style="margin-top: {typo['sec_gap']}; font-size: {typo['body_pt']};">
        <tr>
          <td width="52%" valign="top" style="font-size: {typo['sub_pt']}; color: #111827; padding-top: 2px;">
            <b>Payment Breakdown:</b><br/>
            Cash: Rs. {invoice.paid_cash:.2f} | UPI: Rs. {invoice.paid_upi:.2f}<br/>
            Card: Rs. {invoice.paid_card:.2f} | Credit: Rs. {invoice.paid_store_credit:.2f}<br/>
            <b>Udhaar Added:</b> Rs. {invoice.udhaar_added:.2f}
          </td>
          <td width="48%" valign="top">
            <table width="100%" cellspacing="0" cellpadding="1" style="font-size: {typo['body_pt']};">
              <tr><td>Subtotal:</td><td align="right">Rs. {invoice.subtotal:.2f}</td></tr>
              <tr><td>Total Discounts:</td><td align="right">- Rs. {(invoice.item_discount_total + invoice.bill_discount):.2f}</td></tr>
              {f'<tr><td>GST Total:</td><td align="right">Rs. {invoice.gst_total:.2f}</td></tr>' if gst_enabled else ''}
              <tr style="background-color: {soft_bg}; font-size: {typo['grand_pt']}; color: {accent};">
                <td><b>Grand Total:</b></td><td align="right"><b>Rs. {invoice.grand_total:.2f}</b></td>
              </tr>
            </table>
          </td>
        </tr>
      </table>
      {udhaar_html}
      <div style="margin-top: {typo['sec_gap']}; border-top: 1px dashed #64748B; padding-top: 3px; text-align: center; font-size: {typo['footer_pt']}; color: #1E293B;">
        {footer}
      </div>
    </body></html>
    """


def _format_udhaar_html_section(
    invoice: Invoice,
    udhaar_history: list[UdhaarPayment] | None,
    ledger_entries: list[dict[str, str]] | None = None,
    *,
    font_pt: str = "8.5pt",
    box_pad: str = "6px",
    sec_gap: str = "8px",
) -> str:
    pending = invoice.customer.udhaar_balance
    if pending <= 0 and not udhaar_history and not ledger_entries:
        return ""

    if ledger_entries:
        hist_rows = "".join(
            f"<tr><td>{e['date']}</td><td>{e['ref']}</td>"
            f"<td style='text-align:right'>{e['bill_total']}</td>"
            f"<td style='text-align:right'>{e['paid']}</td>"
            f"<td style='text-align:right'><b>{e['due_change']}</b></td>"
            f"<td>{e['mode_status']}</td></tr>"
            for e in ledger_entries
        )
        count = len(ledger_entries)
        hist_table = (
            f"<table width='100%' cellspacing='0' cellpadding='1' style='border-collapse:collapse; font-size:{font_pt}; margin-top:3px;'>"
            f"<thead><tr style='background:#FEF3C7;'>"
            f"<th align='left'>Date</th><th align='left'>Transaction / Ref</th>"
            f"<th align='right'>Bill Total</th><th align='right'>Paid</th>"
            f"<th align='right'>Due / Adj</th><th align='left'>Mode / Status</th></tr></thead>"
            f"<tbody>{hist_rows}</tbody></table>"
        )
    else:
        hist = (udhaar_history or [])[:3]
        count = len(hist)
        rows = "".join(
            f"<tr><td>{u.payment_date.isoformat()}</td><td>Payment ({u.receipt_number})</td>"
            f"<td style='text-align:right'>-</td>"
            f"<td style='text-align:right'>Rs. {u.amount:.2f}</td>"
            f"<td style='text-align:right'><b>-Rs. {u.amount:.2f}</b></td>"
            f"<td>{u.payment_mode} (Bal: Rs. {u.balance_after:.2f})</td></tr>"
            for u in hist
        )
        hist_table = (
            f"<table width='100%' cellspacing='0' cellpadding='3' style='border-collapse:collapse; font-size:{font_pt}; margin-top:5px;'>"
            f"<thead><tr style='background:#FEF3C7;'>"
            f"<th align='left'>Date</th><th align='left'>Transaction / Ref</th>"
            f"<th align='right'>Bill Total</th><th align='right'>Paid</th>"
            f"<th align='right'>Due / Adj</th><th align='left'>Mode / Status</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>"
            if rows
            else f"<p style='margin:4px 0 0; font-size:{font_pt}; color:#78350F;'>No prior transactions.</p>"
        )

    return (
        f"<div style='margin-top:{sec_gap}; padding:{box_pad}; border:1px solid #FDE68A; background:#FFFBEB; border-radius:4px;'>"
        f"<div style='font-size:{font_pt}; color:#92400E;'><b>Total Pending Udhaar: Rs. {pending:.2f}</b> "
        f"<span>(Last {count} transactions: Purchases, Returns &amp; Payments)</span></div>"
        f"{hist_table}</div>"
    )


def format_thermal_receipt(
    invoice: Invoice,
    *,
    store: StoreSettings | None = None,
    shop_name: str = "BILLING POINT TEXTILES",
    width: int | None = None,
    udhaar_history: list[UdhaarPayment] | None = None,
    ledger_entries: list[dict[str, str]] | None = None,
    show_udhaar_history: bool | None = None,
) -> str:
    """Format an invoice using configured paper size and invoice layout."""
    paper = store.paper_size if store else "Thermal 2-inch (58mm)"
    resolved_width = width or PAPER_WIDTHS.get(paper, store.thermal_width if store else 32)
    layout = store.invoice_layout if store else "Compact POS"
    gst_enabled = (invoice.gst_total > 0) or (
        bool(getattr(store, "gst_enabled", True)) if store else True
    )
    show_gstin = (store.show_gstin if store else True) and gst_enabled
    show_disc = store.show_item_discount if store else True
    resolved_name = (store.store_name if store else shop_name).upper()
    sep = "=" * resolved_width if layout == "Modern Retail" else "-" * resolved_width

    lines = [resolved_name.center(resolved_width)]
    if store and store.tagline:
        lines.append(store.tagline[:resolved_width].center(resolved_width))
    if store and store.address:
        lines.append(store.address[:resolved_width].center(resolved_width))
    if store and store.phone:
        contact = f"Ph: {store.phone}"
        if layout == "Detailed GST Tax Invoice" and store.email:
            contact = f"{contact} | {store.email}"
        lines.append(contact[:resolved_width].center(resolved_width))
    if show_gstin and store and store.gstin:
        lines.append(f"GSTIN: {store.gstin}".center(resolved_width))

    lines.extend(
        [
            ("GST TAX INVOICE" if gst_enabled else "RETAIL INVOICE").center(resolved_width),
            sep,
            f"Bill: {invoice.invoice_number}  (v{invoice.version})",
            f"Date: {invoice.issue_date.isoformat()}",
            f"Cust: {_cust_name_label(invoice)}{_cust_phone_suffix(invoice)}",
        ]
    )
    if show_gstin and invoice.customer.gstin:
        lines.append(f"Cust GSTIN: {invoice.customer.gstin}")
    lines.append(sep)

    for item in invoice.items:
        lines.append(item.description[:resolved_width])
        qty_str = f"{item.quantity} {item.unit_type} x {item.unit_price}"
        if gst_enabled and layout == "Detailed GST Tax Invoice":
            qty_str += f" (GST {item.gst_rate:.0f}%)"
        amt_str = f"{item.line_total:.2f}"
        pad = max(1, resolved_width - len(qty_str) - len(amt_str))
        lines.append(f"{qty_str}{' ' * pad}{amt_str}")
        if show_disc and item.discount_amount > 0:
            lines.append(f"  Item Disc: -Rs. {item.discount_amount:.2f}")

    footer = (
        store.invoice_footer
        if store and store.invoice_footer
        else "Thank you! Visit again."
    )
    summary_lines = [
        sep,
        f"{'Subtotal:':<18}{invoice.subtotal:>{resolved_width - 18}.2f}",
        f"{'Discounts:':<18}{(invoice.item_discount_total + invoice.bill_discount):>{resolved_width - 18}.2f}",
    ]
    if gst_enabled:
        summary_lines.append(
            f"{'GST Total:':<18}{invoice.gst_total:>{resolved_width - 18}.2f}"
        )
    summary_lines.extend(
        [
            f"{'GRAND TOTAL:':<18}{invoice.grand_total:>{resolved_width - 18}.2f}",
            sep,
            f"Cash: {invoice.paid_cash:.2f} | UPI: {invoice.paid_upi:.2f}",
            f"Card: {invoice.paid_card:.2f} | Credit: {invoice.paid_store_credit:.2f}",
            f"Udhaar Added: {invoice.udhaar_added:.2f}",
        ]
    )
    lines.extend(summary_lines)
    show_history = (
        show_udhaar_history
        if show_udhaar_history is not None
        else (bool(getattr(store, "show_udhaar_history", True)) if store else True)
    )
    if show_history and (invoice.customer.udhaar_balance > 0 or ledger_entries):
        lines.append(f"Total Pending Udhaar: {invoice.customer.udhaar_balance:.2f}")
        if ledger_entries:
            for e in ledger_entries:
                lines.append(
                    f"  {e['date']} {e['ref'][:14]} Pd:{e['paid']} Due:{e['due_change']}"
                )
        else:
            for u in (udhaar_history or [])[:3]:
                lines.append(
                    f"  {u.payment_date.isoformat()} {u.payment_mode} Rs.{u.amount:.2f}"
                )
    lines.extend(
        [
            sep,
            footer[:resolved_width].center(resolved_width),
        ]
    )
    return "\n".join(lines)


def format_barcode_label(
    variant: ProductVariant, store: StoreSettings | None = None
) -> str:
    """Generate a printable price/barcode tag string for a clothing variant."""
    product = variant.product
    header = product.brand or (store.store_name if store else "BILLING POINT")
    return (
        f"================================\n"
        f"  {header} - {product.category}\n"
        f"  {product.name[:28]}\n"
        f"  Size: {variant.size} | Col: {variant.colour}\n"
        f"  MRP: Rs. {variant.selling_price:.2f} (Incl. {product.gst_rate:.0f}% GST)\n"
        f"  ||||| {variant.barcode} |||||\n"
        f"================================\n"
    )


def format_whatsapp_share(
    invoice: Invoice,
    *,
    store: StoreSettings | None = None,
    shop_name: str = "Billing Point Textiles",
) -> tuple[str, str]:
    """Return (message_text, wa_me_url) for sharing the bill on WhatsApp."""
    name = store.store_name if store else shop_name
    header_parts = [f"*{name}* - Tax Invoice"]
    if store and store.gstin:
        header_parts.append(f"GSTIN: {store.gstin}")
    if store and store.phone:
        header_parts.append(f"Contact: {store.phone}")

    footer = (
        store.invoice_footer
        if store and store.invoice_footer
        else "Thank you for shopping with us!"
    )
    msg = (
        "\n".join(header_parts)
        + f"\nBill No: *{invoice.invoice_number}*\n"
        f"Date: {invoice.issue_date.isoformat()}\n"
        f"Customer: {_cust_name_label(invoice)}\n"
        f"Items: {len(invoice.items)}\n"
        f"GST: Rs. {invoice.gst_total:.2f}\n"
        f"*Total: Rs. {invoice.grand_total:.2f}*\n"
        f"Status: {invoice.status}\n"
        f"{footer}"
    )
    digits = "".join(ch for ch in invoice.customer.phone if ch.isdigit())
    if len(digits) == 10:
        digits = f"91{digits}"
    url = f"https://wa.me/{digits}?text={quote(msg)}"
    return msg, url


def format_return_bill_html(
    sales_return: SalesReturn, *, store: StoreSettings | None = None
) -> str:
    """Render an HTML Return & Exchange Credit Note / Bill."""
    name = store.store_name if store else "Billing Point Textiles"
    address = (store.address or "") if store else ""
    phone = (store.phone or "") if store else ""
    gstin = (store.gstin or "") if store else ""

    rows_html = []
    for idx, item in enumerate(sales_return.items, start=1):
        ret_desc = (
            f"{item.variant.product.name} ({item.variant.size}/{item.variant.colour})"
            if item.variant and item.variant.product
            else f"Variant #{item.variant_id}"
        )
        ex_desc = (
            f"{item.exchange_variant.product.name} ({item.exchange_variant.size}/{item.exchange_variant.colour})"
            if item.exchange_variant and item.exchange_variant.product
            else "-"
        )
        rows_html.append(
            f"<tr>"
            f"<td>{idx}</td>"
            f"<td><b>{item.action_type}</b></td>"
            f"<td>{ret_desc}</td>"
            f"<td style='text-align:right'>{item.quantity}</td>"
            f"<td>{ex_desc}</td>"
            f"<td style='text-align:right'>Rs. {item.refund_amount:.2f}</td>"
            f"<td style='text-align:right'>Rs. {item.exchange_amount:.2f}</td>"
            f"</tr>"
        )

    return f"""
    <html><body style="font-family: 'Segoe UI', Arial, sans-serif; color: #0F172A; margin: 16px;">
      <div style="border-bottom: 3px solid #2563EB; padding-bottom: 10px; margin-bottom: 14px;">
        <h1 style="margin: 0; color: #2563EB; font-size: 18pt;">{name}</h1>
        <p style="margin: 2px 0; font-size: 9.5pt; color: #334155;">
          {address} | Ph: {phone} {('| GSTIN: ' + gstin) if gstin else ''}
        </p>
        <h3 style="margin: 6px 0 0; color: #0F172A;">RETURN &amp; EXCHANGE BILL / CREDIT NOTE</h3>
      </div>
      <table width="100%" style="margin-bottom: 12px; font-size: 10pt;">
        <tr>
          <td><b>Customer:</b> {sales_return.customer.name} ({sales_return.customer.phone})</td>
          <td style="text-align: right;">
            <b>Return #:</b> {sales_return.return_number} ({sales_return.return_type})<br/>
            <b>Original Bill:</b> {sales_return.invoice.invoice_number}
          </td>
        </tr>
      </table>
      <table width="100%" cellspacing="0" cellpadding="6" style="border-collapse: collapse; font-size: 9.5pt;">
        <thead>
          <tr style="background-color: #F1F5F9; border-bottom: 2px solid #CBD5E1;">
            <th align="left">#</th>
            <th align="left">Action</th>
            <th align="left">Returned Item</th>
            <th align="right">Qty</th>
            <th align="left">Exchanged With</th>
            <th align="right">Return Value</th>
            <th align="right">Exchange Value</th>
          </tr>
        </thead>
        <tbody>{''.join(rows_html)}</tbody>
      </table>
      <div style="margin-top: 14px; text-align: right; font-size: 11pt;">
        <b>{'Store Credit Issued' if (store and getattr(store, 'store_credit_enabled', False)) else 'Full Refund Given'}: Rs. {sales_return.refund_credit_amount:.2f}</b>
        {f"<div style='margin-top:4px;font-size:9.5pt;color:#334155;'>{escape(sales_return.notes)}</div>" if sales_return.notes else ""}
      </div>
    </body></html>
    """
