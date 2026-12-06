"""Core POS, inventory, purchase, return, and Udhaar services with change tracking."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable

from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    Customer,
    DocumentChangeLog,
    Invoice,
    InvoiceItem,
    Product,
    ProductVariant,
    Purchase,
    PurchaseItem,
    SalesReturn,
    SalesReturnItem,
    StoreSettings,
    Supplier,
    SupplierPayment,
    UdhaarPayment,
)
from app.services.change_tracker import record_change

TWO_PLACES = Decimal("0.01")


def _q(value: Decimal | float | int) -> Decimal:
    return Decimal(str(value)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class PosLineInput:
    """Line item payload for POS billing."""

    variant_id: int
    quantity: Decimal
    item_discount: Decimal = Decimal("0.00")
    unit_price: Decimal | None = None


@dataclass(frozen=True)
class PurchaseLineInput:
    """Line item payload for supplier purchase entry."""

    variant_id: int
    quantity: Decimal
    unit_cost: Decimal
    gst_rate: Decimal = Decimal("5.00")


@dataclass(frozen=True)
class ReturnLineInput:
    """Line item payload for single or mixed Return & Exchange."""

    returned_variant_id: int
    quantity: Decimal
    action_type: str = "RETURN_CREDIT"
    exchange_variant_id: int | None = None


def calculate_pos_totals(
    lines: Iterable[tuple[ProductVariant, Decimal, Decimal] | tuple[ProductVariant, Decimal, Decimal, Decimal | None]],
    bill_discount: Decimal = Decimal("0.00"),
    gst_enabled: bool = True,
) -> dict[str, object]:
    """Compute subtotal, discounts, GST, grand_total, and normalized item rows."""
    subtotal = Decimal("0.00")
    item_discount_total = Decimal("0.00")
    gst_total = Decimal("0.00")
    normalized_items: list[dict[str, object]] = []

    for entry in lines:
        if len(entry) == 4:
            variant, raw_qty, raw_disc, custom_price = entry
        else:
            variant, raw_qty, raw_disc = entry
            custom_price = None
        qty = _q(raw_qty)
        price = _q(custom_price if custom_price is not None else variant.selling_price)
        disc = _q(raw_disc)
        gross = _q(qty * price)
        taxable = max(Decimal("0.00"), _q(gross - disc))
        gst_rate = _q(variant.product.gst_rate) if gst_enabled else Decimal("0.00")
        gst_amt = _q(taxable * gst_rate / Decimal("100")) if gst_enabled else Decimal("0.00")
        line_total = _q(taxable + gst_amt)

        subtotal += gross
        item_discount_total += disc
        gst_total += gst_amt
        normalized_items.append(
            {
                "variant_id": variant.id,
                "description": (
                    f"{variant.product.name} ({variant.size}/{variant.colour})"
                ),
                "unit_type": variant.product.unit_type,
                "quantity": qty,
                "unit_price": price,
                "discount_amount": disc,
                "gst_rate": gst_rate,
                "gst_amount": gst_amt,
                "cost_price": _q(variant.purchase_price),
                "line_total": line_total,
            }
        )

    b_disc = _q(bill_discount)
    grand_total = max(
        Decimal("0.00"),
        _q(subtotal - item_discount_total + gst_total - b_disc),
    )
    return {
        "subtotal": _q(subtotal),
        "item_discount_total": _q(item_discount_total),
        "bill_discount": b_disc,
        "gst_total": _q(gst_total),
        "grand_total": grand_total,
        "items": normalized_items,
    }


class BillingService:
    """Unified service layer for Clothing & Textile POS with automatic change tracking."""

    def __init__(self, session: Session, actor: str | None = None) -> None:
        self.session = session
        self.actor = actor

    # --- Customers & Udhaar ---
    def list_customers(self, search: str = "") -> list[Customer]:
        stmt = select(Customer).order_by(Customer.name)
        if search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(Customer.name.ilike(term), Customer.phone.ilike(term))
            )
        return list(self.session.scalars(stmt))

    def get_customer_by_phone(self, phone: str) -> Customer | None:
        return self.session.scalar(
            select(Customer).where(Customer.phone == phone.strip())
        )

    def create_customer(
        self,
        *,
        name: str,
        phone: str,
        email: str | None = None,
        address: str | None = None,
        gstin: str | None = None,
    ) -> Customer:
        customer = Customer(
            name=name.strip(),
            phone=phone.strip(),
            email=email.strip() if email else None,
            address=address.strip() if address else None,
            gstin=gstin.strip() if gstin else None,
        )
        self.session.add(customer)
        self.session.flush()
        record_change(
            self.session,
            entity_type="customer",
            entity_id=customer.id,
            document_ref=f"CUST-{customer.id:04d}",
            version=1,
            action="CREATE",
            summary=f"Created customer '{customer.name}' ({customer.phone})",
            previous_snapshot=None,
            new_snapshot=customer.to_snapshot(),
            actor=self.actor,
        )
        return customer

    def update_customer(
        self,
        customer_id: int,
        *,
        name: str,
        phone: str,
        email: str | None = None,
        address: str | None = None,
        gstin: str | None = None,
    ) -> Customer:
        customer = self.session.get(Customer, customer_id)
        if not customer:
            raise ValueError(f"Customer {customer_id} not found")
        prev = customer.to_snapshot()
        customer.name = name.strip()
        customer.phone = phone.strip()
        if email is not None:
            customer.email = email.strip() if email else None
        if address is not None:
            customer.address = address.strip() if address else None
        customer.gstin = gstin.strip() if gstin else None
        self.session.flush()
        record_change(
            self.session,
            entity_type="customer",
            entity_id=customer.id,
            document_ref=f"CUST-{customer.id:04d}",
            version=self._next_log_version("customer", customer.id),
            action="UPDATE",
            summary=f"Updated customer '{customer.name}' ({customer.phone})",
            previous_snapshot=prev,
            new_snapshot=customer.to_snapshot(),
            actor=self.actor,
        )
        return customer

    def record_udhaar_payment(
        self,
        customer_id: int,
        amount: Decimal,
        *,
        payment_date: date | None = None,
        payment_mode: str = "CASH",
        notes: str | None = None,
    ) -> Customer:
        customer = self.session.get(Customer, customer_id)
        if not customer:
            raise ValueError(f"Customer {customer_id} not found")
        pay = _q(amount)
        if pay <= 0:
            raise ValueError("Payment amount must be positive")
        if customer.udhaar_balance <= 0:
            raise ValueError(f"{customer.name} has no pending Udhaar balance.")
        if pay > customer.udhaar_balance:
            raise ValueError(
                f"Payment Rs. {pay:.2f} exceeds pending Udhaar Rs. {customer.udhaar_balance:.2f}."
            )
        prev = customer.to_snapshot()
        customer.udhaar_balance = max(Decimal("0.00"), _q(customer.udhaar_balance - pay))
        pay_date = payment_date or date.today()

        latest_id = self.session.scalar(
            select(UdhaarPayment.id).order_by(desc(UdhaarPayment.id)).limit(1)
        )
        receipt_no = f"UDH-{pay_date.year}-{(latest_id or 0) + 1:04d}"
        payment_row = UdhaarPayment(
            receipt_number=receipt_no,
            customer_id=customer.id,
            payment_date=pay_date,
            amount=pay,
            payment_mode=payment_mode,
            balance_after=customer.udhaar_balance,
            notes=notes.strip() if notes else None,
        )
        self.session.add(payment_row)
        self.session.flush()
        record_change(
            self.session,
            entity_type="udhaar_payment",
            entity_id=payment_row.id,
            document_ref=receipt_no,
            version=1,
            action="CREATE",
            summary=(
                f"Udhaar installment {receipt_no}: {pay} via {payment_mode} "
                f"on {pay_date.isoformat()} from {customer.name} "
                f"(bal={customer.udhaar_balance})"
            ),
            previous_snapshot=prev,
            new_snapshot=payment_row.to_snapshot(),
            actor=self.actor,
        )
        return customer

    def list_udhaar_payments(
        self, customer_id: int | None = None
    ) -> list[UdhaarPayment]:
        stmt = (
            select(UdhaarPayment)
            .options(selectinload(UdhaarPayment.customer))
            .order_by(desc(UdhaarPayment.payment_date), desc(UdhaarPayment.id))
        )
        if customer_id is not None:
            stmt = stmt.where(UdhaarPayment.customer_id == customer_id)
        return list(self.session.scalars(stmt))

    def get_customer_recent_ledger(
        self, customer_id: int, *, limit: int = 3
    ) -> list[dict[str, str]]:
        """Return merged last N purchases, returns/exchanges, and Udhaar payments for invoice display."""
        if limit <= 0:
            return []
        entries: list[tuple[date, int, int, dict[str, str]]] = []
        for inv in self.customer_purchase_history(customer_id):
            paid_on_bill = _q(
                inv.paid_cash + inv.paid_upi + inv.paid_card + inv.paid_store_credit
            )
            entries.append(
                (
                    inv.issue_date,
                    1,
                    inv.id,
                    {
                        "date": inv.issue_date.isoformat(),
                        "ref": f"Purchase ({inv.invoice_number})",
                        "bill_total": f"Rs. {inv.grand_total:.2f}",
                        "paid": f"Rs. {paid_on_bill:.2f}",
                        "due_change": f"+Rs. {inv.udhaar_added:.2f}"
                        if inv.udhaar_added > 0
                        else "Rs. 0.00",
                        "mode_status": inv.status,
                    },
                )
            )
        ret_stmt = (
            select(SalesReturn)
            .where(SalesReturn.customer_id == customer_id)
            .options(selectinload(SalesReturn.invoice))
            .order_by(desc(SalesReturn.id))
        )
        for ret in self.session.scalars(ret_stmt):
            ret_date = (
                ret.created_at.date()
                if ret.created_at
                else (ret.invoice.issue_date if ret.invoice else date.today())
            )
            label = "Exchange" if ret.return_type == "EXCHANGE" else "Return"
            inv_ref = ret.invoice.invoice_number if ret.invoice else f"#{ret.invoice_id}"
            credit_amt = _q(ret.refund_credit_amount)
            entries.append(
                (
                    ret_date,
                    2,
                    ret.id,
                    {
                        "date": ret_date.isoformat(),
                        "ref": f"{label} ({ret.return_number})",
                        "bill_total": f"Ref {inv_ref}",
                        "paid": f"Rs. {credit_amt:.2f}" if credit_amt > 0 else "-",
                        "due_change": f"-Rs. {credit_amt:.2f}"
                        if credit_amt > 0
                        else "Rs. 0.00",
                        "mode_status": ret.return_type,
                    },
                )
            )
        for pay in self.list_udhaar_payments(customer_id):
            entries.append(
                (
                    pay.payment_date,
                    3,
                    pay.id,
                    {
                        "date": pay.payment_date.isoformat(),
                        "ref": f"Payment ({pay.receipt_number})",
                        "bill_total": "-",
                        "paid": f"Rs. {pay.amount:.2f}",
                        "due_change": f"-Rs. {pay.amount:.2f}",
                        "mode_status": f"{pay.payment_mode} (Bal: Rs. {pay.balance_after:.2f})",
                    },
                )
            )
        entries.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        return [row[3] for row in entries[:limit]]

    def customer_purchase_history(self, customer_id: int) -> list[Invoice]:
        stmt = (
            select(Invoice)
            .where(Invoice.customer_id == customer_id)
            .options(selectinload(Invoice.items))
            .order_by(desc(Invoice.id))
        )
        return list(self.session.scalars(stmt))

    # --- Products & Variants ---
    def list_products(self) -> list[Product]:
        stmt = (
            select(Product)
            .options(selectinload(Product.variants))
            .order_by(Product.name)
        )
        return list(self.session.scalars(stmt))

    def search_variants(self, query: str = "") -> list[ProductVariant]:
        stmt = (
            select(ProductVariant)
            .join(Product)
            .options(selectinload(ProductVariant.product))
            .order_by(Product.name, ProductVariant.size)
        )
        if query.strip():
            term = f"%{query.strip()}%"
            stmt = stmt.where(
                or_(
                    ProductVariant.barcode.ilike(term),
                    Product.sku.ilike(term),
                    Product.name.ilike(term),
                    Product.brand.ilike(term),
                    Product.category.ilike(term),
                )
            )
        return list(self.session.scalars(stmt))

    def get_variant_by_barcode(self, barcode: str) -> ProductVariant | None:
        stmt = (
            select(ProductVariant)
            .where(ProductVariant.barcode == barcode.strip())
            .options(selectinload(ProductVariant.product))
        )
        return self.session.scalar(stmt)

    def list_low_stock_variants(self) -> list[ProductVariant]:
        stmt = (
            select(ProductVariant)
            .where(ProductVariant.stock_qty <= ProductVariant.min_stock_level)
            .options(selectinload(ProductVariant.product))
            .order_by(ProductVariant.stock_qty)
        )
        return list(self.session.scalars(stmt))

    def create_product_with_variant(
        self,
        *,
        sku: str,
        name: str,
        category: str,
        brand: str | None,
        fabric: str | None,
        unit_type: str,
        gst_rate: Decimal,
        barcode: str,
        size: str,
        colour: str,
        purchase_price: Decimal,
        selling_price: Decimal,
        stock_qty: Decimal,
        min_stock_level: Decimal = Decimal("5.00"),
    ) -> ProductVariant:
        if not name.strip():
            raise ValueError("Product Name is required")

        clean_sku = sku.strip() or f"SKU-{abs(hash(name.strip())) % 100000:05d}"
        clean_barcode = barcode.strip()
        if not clean_barcode:
            latest_var_id = self.session.scalar(
                select(ProductVariant.id).order_by(desc(ProductVariant.id)).limit(1)
            )
            clean_barcode = f"890{((latest_var_id or 0) + 1):07d}"

        existing_bc = self.session.scalar(
            select(ProductVariant).where(ProductVariant.barcode == clean_barcode)
        )
        if existing_bc:
            raise ValueError(f"Barcode '{clean_barcode}' already exists")

        product = self.session.scalar(select(Product).where(Product.sku == clean_sku))
        if not product:
            product = Product(
                sku=clean_sku,
                name=name.strip(),
                category=category.strip(),
                brand=brand.strip() if brand else None,
                fabric=fabric.strip() if fabric else None,
                unit_type=unit_type,
                gst_rate=_q(gst_rate),
            )
            self.session.add(product)
            self.session.flush()
            record_change(
                self.session,
                entity_type="product",
                entity_id=product.id,
                document_ref=product.sku,
                version=1,
                action="CREATE",
                summary=f"Created product {product.sku} ({product.name}, {product.unit_type})",
                previous_snapshot=None,
                new_snapshot=product.to_snapshot(),
                actor=self.actor,
            )

        variant = ProductVariant(
            product_id=product.id,
            barcode=clean_barcode,
            size=size.strip() or "Free",
            colour=colour.strip() or "Default",
            purchase_price=_q(purchase_price),
            selling_price=_q(selling_price),
            stock_qty=_q(stock_qty),
            min_stock_level=_q(min_stock_level),
        )
        self.session.add(variant)
        self.session.flush()
        record_change(
            self.session,
            entity_type="variant",
            entity_id=variant.id,
            document_ref=variant.barcode,
            version=1,
            action="CREATE",
            summary=f"Added variant {variant.barcode} ({variant.size}/{variant.colour}) stock={variant.stock_qty}",
            previous_snapshot=None,
            new_snapshot=variant.to_snapshot(),
            actor=self.actor,
        )
        return variant

    def update_variant_stock(
        self,
        variant_id: int,
        *,
        stock_qty: Decimal,
        purchase_price: Decimal | None = None,
        selling_price: Decimal | None = None,
    ) -> ProductVariant:
        variant = self.session.scalar(
            select(ProductVariant)
            .where(ProductVariant.id == variant_id)
            .options(selectinload(ProductVariant.product))
        )
        if not variant:
            raise ValueError(f"Variant {variant_id} not found")
        prev = variant.to_snapshot()
        old_stock = variant.stock_qty
        variant.stock_qty = _q(stock_qty)
        if purchase_price is not None:
            variant.purchase_price = _q(purchase_price)
        if selling_price is not None:
            variant.selling_price = _q(selling_price)
        self.session.flush()
        record_change(
            self.session,
            entity_type="variant",
            entity_id=variant.id,
            document_ref=variant.barcode,
            version=self._next_log_version("variant", variant.id),
            action="UPDATE",
            summary=(
                f"Updated stock for {variant.product.name} ({variant.size}/{variant.colour}): "
                f"{old_stock} -> {variant.stock_qty}"
            ),
            previous_snapshot=prev,
            new_snapshot=variant.to_snapshot(),
            actor=self.actor,
        )
        return variant

    # --- POS Invoices ---
    def next_invoice_number(self) -> str:
        latest_id = self.session.scalar(
            select(Invoice.id).order_by(desc(Invoice.id)).limit(1)
        )
        return f"INV-{date.today().year}-{(latest_id or 0) + 1:04d}"

    def list_invoices(self, search: str = "", status: str = "ALL") -> list[Invoice]:
        stmt = (
            select(Invoice)
            .join(Customer)
            .options(selectinload(Invoice.customer), selectinload(Invoice.items))
            .order_by(desc(Invoice.id))
        )
        if status and status != "ALL":
            stmt = stmt.where(Invoice.status == status)
        if search.strip():
            term = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    Invoice.invoice_number.ilike(term),
                    Customer.name.ilike(term),
                    Customer.phone.ilike(term),
                )
            )
        return list(self.session.scalars(stmt))

    def get_invoice(self, invoice_id: int) -> Invoice | None:
        stmt = (
            select(Invoice)
            .where(Invoice.id == invoice_id)
            .options(
                selectinload(Invoice.customer),
                selectinload(Invoice.items).selectinload(InvoiceItem.variant),
            )
        )
        return self.session.scalar(stmt)

    def create_pos_invoice(
        self,
        *,
        customer_id: int,
        lines: list[PosLineInput],
        bill_discount: Decimal = Decimal("0.00"),
        paid_cash: Decimal = Decimal("0.00"),
        paid_upi: Decimal = Decimal("0.00"),
        paid_card: Decimal = Decimal("0.00"),
        paid_store_credit: Decimal = Decimal("0.00"),
        invoice_number: str | None = None,
        issue_date: date | None = None,
        notes: str | None = None,
    ) -> Invoice:
        if not lines:
            raise ValueError("Cannot create an invoice with no items")

        customer = self.session.get(Customer, customer_id)
        if not customer:
            raise ValueError(f"Customer {customer_id} not found")

        resolved: list[tuple[ProductVariant, Decimal, Decimal]] = []
        for line in lines:
            variant = self.session.scalar(
                select(ProductVariant)
                .where(ProductVariant.id == line.variant_id)
                .options(selectinload(ProductVariant.product))
            )
            if not variant:
                raise ValueError(f"Variant {line.variant_id} not found")
            qty = _q(line.quantity)
            if qty <= 0:
                raise ValueError("Quantity must be greater than zero")
            if variant.stock_qty < qty:
                raise ValueError(
                    f"Insufficient stock for {variant.product.name} ({variant.size}/{variant.colour}): "
                    f"available {variant.stock_qty}, requested {qty}"
                )
            resolved.append((variant, qty, line.item_discount, line.unit_price))

        gst_enabled = bool(self.get_store_settings().gst_enabled)
        totals = calculate_pos_totals(
            resolved, bill_discount=bill_discount, gst_enabled=gst_enabled
        )
        grand_total: Decimal = totals["grand_total"]  # type: ignore[assignment]

        cash = _q(paid_cash)
        upi = _q(paid_upi)
        card = _q(paid_card)
        credit_used = _q(paid_store_credit)
        if credit_used > customer.store_credit_balance:
            raise ValueError(
                f"Insufficient store credit: available {customer.store_credit_balance}"
            )

        total_paid = _q(cash + upi + card + credit_used)
        udhaar_added = max(Decimal("0.00"), _q(grand_total - total_paid))

        if udhaar_added == 0:
            status = "PAID"
        elif total_paid == 0:
            status = "UDHAAR"
        else:
            status = "PARTIAL"

        inv_no = invoice_number.strip() if invoice_number else self.next_invoice_number()
        invoice = Invoice(
            invoice_number=inv_no,
            customer_id=customer_id,
            status=status,
            issue_date=issue_date or date.today(),
            subtotal=totals["subtotal"],  # type: ignore[arg-type]
            item_discount_total=totals["item_discount_total"],  # type: ignore[arg-type]
            bill_discount=totals["bill_discount"],  # type: ignore[arg-type]
            gst_total=totals["gst_total"],  # type: ignore[arg-type]
            grand_total=grand_total,
            paid_cash=cash,
            paid_upi=upi,
            paid_card=card,
            paid_store_credit=credit_used,
            udhaar_added=udhaar_added,
            notes=notes.strip() if notes else None,
            version=1,
        )
        for item_dict in totals["items"]:  # type: ignore[attr-defined]
            invoice.items.append(InvoiceItem(**item_dict))

        self.session.add(invoice)

        # Deduct live stock & update customer Udhaar / Store Credit
        for variant, qty, *_ in resolved:
            variant.stock_qty = _q(variant.stock_qty - qty)

        if credit_used > 0:
            customer.store_credit_balance = _q(customer.store_credit_balance - credit_used)
        if udhaar_added > 0:
            customer.udhaar_balance = _q(customer.udhaar_balance + udhaar_added)

        self.session.flush()
        record_change(
            self.session,
            entity_type="invoice",
            entity_id=invoice.id,
            document_ref=invoice.invoice_number,
            version=invoice.version,
            action="CREATE",
            summary=(
                f"POS Bill {invoice.invoice_number} for {customer.name} "
                f"total={invoice.grand_total} ({invoice.status})"
            ),
            previous_snapshot=None,
            new_snapshot=invoice.to_snapshot(),
            actor=self.actor,
        )
        return invoice

    def update_pos_invoice(
        self,
        invoice_id: int,
        *,
        customer_id: int,
        lines: list[PosLineInput],
        bill_discount: Decimal = Decimal("0.00"),
        paid_cash: Decimal = Decimal("0.00"),
        paid_upi: Decimal = Decimal("0.00"),
        paid_card: Decimal = Decimal("0.00"),
        paid_store_credit: Decimal = Decimal("0.00"),
        notes: str | None = None,
    ) -> Invoice:
        if not lines:
            raise ValueError("Cannot update an invoice with no items")

        invoice = self.get_invoice(invoice_id)
        if not invoice:
            raise ValueError(f"Invoice {invoice_id} not found")

        customer = self.session.get(Customer, customer_id)
        if not customer:
            raise ValueError(f"Customer {customer_id} not found")

        prev_snapshot = invoice.to_snapshot()
        old_customer = invoice.customer

        # Reverse previous stock & customer balance impacts
        for old_item in invoice.items:
            if old_item.variant_id:
                old_var = self.session.get(ProductVariant, old_item.variant_id)
                if old_var:
                    old_var.stock_qty = _q(old_var.stock_qty + old_item.quantity)

        if invoice.paid_store_credit > 0:
            old_customer.store_credit_balance = _q(
                old_customer.store_credit_balance + invoice.paid_store_credit
            )
        if invoice.udhaar_added > 0:
            old_customer.udhaar_balance = max(
                Decimal("0.00"), _q(old_customer.udhaar_balance - invoice.udhaar_added)
            )
        self.session.flush()

        # Resolve and validate new items
        resolved: list[tuple[ProductVariant, Decimal, Decimal]] = []
        for line in lines:
            variant = self.session.scalar(
                select(ProductVariant)
                .where(ProductVariant.id == line.variant_id)
                .options(selectinload(ProductVariant.product))
            )
            if not variant:
                raise ValueError(f"Variant {line.variant_id} not found")
            qty = _q(line.quantity)
            if qty <= 0:
                raise ValueError("Quantity must be greater than zero")
            if variant.stock_qty < qty:
                raise ValueError(
                    f"Insufficient stock for {variant.product.name} ({variant.size}/{variant.colour}): "
                    f"available {variant.stock_qty}, requested {qty}"
                )
            resolved.append((variant, qty, line.item_discount, line.unit_price))

        gst_enabled = bool(self.get_store_settings().gst_enabled)
        totals = calculate_pos_totals(
            resolved, bill_discount=bill_discount, gst_enabled=gst_enabled
        )
        grand_total: Decimal = totals["grand_total"]  # type: ignore[assignment]

        cash = _q(paid_cash)
        upi = _q(paid_upi)
        card = _q(paid_card)
        credit_used = _q(paid_store_credit)
        if credit_used > customer.store_credit_balance:
            raise ValueError(
                f"Insufficient store credit: available {customer.store_credit_balance}"
            )

        total_paid = _q(cash + upi + card + credit_used)
        udhaar_added = max(Decimal("0.00"), _q(grand_total - total_paid))

        if udhaar_added == 0:
            status = "PAID"
        elif total_paid == 0:
            status = "UDHAAR"
        else:
            status = "PARTIAL"

        invoice.customer_id = customer_id
        invoice.status = status
        invoice.subtotal = totals["subtotal"]  # type: ignore[arg-type]
        invoice.item_discount_total = totals["item_discount_total"]  # type: ignore[arg-type]
        invoice.bill_discount = totals["bill_discount"]  # type: ignore[arg-type]
        invoice.gst_total = totals["gst_total"]  # type: ignore[arg-type]
        invoice.grand_total = grand_total
        invoice.paid_cash = cash
        invoice.paid_upi = upi
        invoice.paid_card = card
        invoice.paid_store_credit = credit_used
        invoice.udhaar_added = udhaar_added
        invoice.notes = notes.strip() if notes else None
        invoice.version += 1

        invoice.items.clear()
        for item_dict in totals["items"]:  # type: ignore[attr-defined]
            invoice.items.append(InvoiceItem(**item_dict))

        for variant, qty, *_ in resolved:
            variant.stock_qty = _q(variant.stock_qty - qty)

        if credit_used > 0:
            customer.store_credit_balance = _q(
                customer.store_credit_balance - credit_used
            )
        if udhaar_added > 0:
            customer.udhaar_balance = _q(customer.udhaar_balance + udhaar_added)

        self.session.flush()
        record_change(
            self.session,
            entity_type="invoice",
            entity_id=invoice.id,
            document_ref=invoice.invoice_number,
            version=invoice.version,
            action="UPDATE",
            summary=(
                f"Edited {invoice.invoice_number} (v{invoice.version}) "
                f"for {customer.name} total={invoice.grand_total} ({invoice.status})"
            ),
            previous_snapshot=prev_snapshot,
            new_snapshot=invoice.to_snapshot(),
            actor=self.actor,
        )
        return invoice

    # --- Suppliers & Purchases ---
    def list_suppliers(self) -> list[Supplier]:
        return list(self.session.scalars(select(Supplier).order_by(Supplier.name)))

    def create_supplier(
        self,
        *,
        name: str,
        phone: str | None = None,
        gstin: str | None = None,
        address: str | None = None,
    ) -> Supplier:
        supplier = Supplier(
            name=name.strip(),
            phone=phone.strip() if phone else None,
            gstin=gstin.strip() if gstin else None,
            address=address.strip() if address else None,
        )
        self.session.add(supplier)
        self.session.flush()
        record_change(
            self.session,
            entity_type="supplier",
            entity_id=supplier.id,
            document_ref=f"SUP-{supplier.id:04d}",
            version=1,
            action="CREATE",
            summary=f"Created supplier '{supplier.name}'",
            previous_snapshot=None,
            new_snapshot=supplier.to_snapshot(),
            actor=self.actor,
        )
        return supplier

    def list_purchases(self) -> list[Purchase]:
        stmt = (
            select(Purchase)
            .options(selectinload(Purchase.supplier), selectinload(Purchase.items))
            .order_by(desc(Purchase.id))
        )
        return list(self.session.scalars(stmt))

    def create_purchase(
        self,
        *,
        supplier_id: int,
        lines: list[PurchaseLineInput],
        supplier_invoice_no: str | None = None,
        amount_paid: Decimal = Decimal("0.00"),
        purchase_date: date | None = None,
        notes: str | None = None,
    ) -> Purchase:
        if not lines:
            raise ValueError("Purchase must have at least one item")
        supplier = self.session.get(Supplier, supplier_id)
        if not supplier:
            raise ValueError(f"Supplier {supplier_id} not found")

        latest_id = self.session.scalar(
            select(Purchase.id).order_by(desc(Purchase.id)).limit(1)
        )
        purch_no = f"PUR-{date.today().year}-{(latest_id or 0) + 1:04d}"

        subtotal = Decimal("0.00")
        gst_total = Decimal("0.00")
        items: list[PurchaseItem] = []

        for line in lines:
            variant = self.session.get(ProductVariant, line.variant_id)
            if not variant:
                raise ValueError(f"Variant {line.variant_id} not found")
            qty = _q(line.quantity)
            cost = _q(line.unit_cost)
            gst_rate = _q(line.gst_rate)
            net = _q(qty * cost)
            gst_amt = _q(net * gst_rate / Decimal("100"))
            line_total = _q(net + gst_amt)

            subtotal += net
            gst_total += gst_amt
            items.append(
                PurchaseItem(
                    variant_id=variant.id,
                    quantity=qty,
                    unit_cost=cost,
                    gst_rate=gst_rate,
                    gst_amount=gst_amt,
                    line_total=line_total,
                )
            )
            # Auto-add stock and update latest purchase price
            variant.stock_qty = _q(variant.stock_qty + qty)
            variant.purchase_price = cost

        grand_total = _q(subtotal + gst_total)
        paid = _q(amount_paid)
        balance_due = max(Decimal("0.00"), _q(grand_total - paid))
        supplier.balance_owed = _q(supplier.balance_owed + balance_due)

        purchase = Purchase(
            purchase_number=purch_no,
            supplier_id=supplier_id,
            supplier_invoice_no=supplier_invoice_no.strip() if supplier_invoice_no else None,
            purchase_date=purchase_date or date.today(),
            subtotal=_q(subtotal),
            input_gst_total=_q(gst_total),
            grand_total=grand_total,
            amount_paid=paid,
            balance_due=balance_due,
            notes=notes.strip() if notes else None,
            items=items,
        )
        self.session.add(purchase)
        self.session.flush()
        record_change(
            self.session,
            entity_type="purchase",
            entity_id=purchase.id,
            document_ref=purchase.purchase_number,
            version=1,
            action="CREATE",
            summary=(
                f"Purchase {purchase.purchase_number} from {supplier.name} "
                f"total={purchase.grand_total} (Input GST={purchase.input_gst_total})"
            ),
            previous_snapshot=None,
            new_snapshot=purchase.to_snapshot(),
            actor=self.actor,
        )
        return purchase

    def record_supplier_payment(
        self,
        supplier_id: int,
        amount: Decimal,
        *,
        payment_date: date | None = None,
        payment_mode: str = "BANK",
        reference_no: str | None = None,
        notes: str | None = None,
    ) -> Supplier:
        supplier = self.session.get(Supplier, supplier_id)
        if not supplier:
            raise ValueError(f"Supplier {supplier_id} not found")
        pay = _q(amount)
        if pay <= 0:
            raise ValueError("Payment amount must be positive")
        prev = supplier.to_snapshot()
        supplier.balance_owed = max(Decimal("0.00"), _q(supplier.balance_owed - pay))
        pay_date = payment_date or date.today()

        # Allocate payment FIFO against open Purchase invoices for this supplier
        remaining = pay
        open_purchases = list(
            self.session.scalars(
                select(Purchase)
                .where(
                    Purchase.supplier_id == supplier.id,
                    Purchase.balance_due > Decimal("0.00"),
                )
                .order_by(Purchase.purchase_date, Purchase.id)
            )
        )
        for purch in open_purchases:
            if remaining <= Decimal("0.00"):
                break
            apply_amt = min(remaining, purch.balance_due)
            purch.amount_paid = _q(purch.amount_paid + apply_amt)
            purch.balance_due = _q(purch.balance_due - apply_amt)
            remaining = _q(remaining - apply_amt)

        latest_id = self.session.scalar(
            select(SupplierPayment.id).order_by(desc(SupplierPayment.id)).limit(1)
        )
        voucher_no = f"SUPP-{pay_date.year}-{(latest_id or 0) + 1:04d}"
        row = SupplierPayment(
            voucher_number=voucher_no,
            supplier_id=supplier.id,
            payment_date=pay_date,
            amount=pay,
            payment_mode=payment_mode,
            reference_no=reference_no.strip() if reference_no else None,
            balance_after=supplier.balance_owed,
            notes=notes.strip() if notes else None,
        )
        self.session.add(row)
        self.session.flush()
        record_change(
            self.session,
            entity_type="supplier_payment",
            entity_id=row.id,
            document_ref=voucher_no,
            version=1,
            action="CREATE",
            summary=(
                f"Paid {pay} via {payment_mode} on {pay_date.isoformat()} "
                f"to {supplier.name} (Ref: {row.reference_no or '-'}, bal={supplier.balance_owed})"
            ),
            previous_snapshot=prev,
            new_snapshot=row.to_snapshot(),
            actor=self.actor,
        )
        return supplier

    def list_supplier_payments(
        self, supplier_id: int | None = None
    ) -> list[SupplierPayment]:
        stmt = (
            select(SupplierPayment)
            .options(selectinload(SupplierPayment.supplier))
            .order_by(desc(SupplierPayment.payment_date), desc(SupplierPayment.id))
        )
        if supplier_id is not None:
            stmt = stmt.where(SupplierPayment.supplier_id == supplier_id)
        return list(self.session.scalars(stmt))

    # --- Returns & Exchanges ---
    def list_sales_returns(self) -> list[SalesReturn]:
        stmt = (
            select(SalesReturn)
            .options(
                selectinload(SalesReturn.invoice),
                selectinload(SalesReturn.customer),
                selectinload(SalesReturn.items)
                .selectinload(SalesReturnItem.variant)
                .selectinload(ProductVariant.product),
                selectinload(SalesReturn.items)
                .selectinload(SalesReturnItem.exchange_variant)
                .selectinload(ProductVariant.product),
            )
            .order_by(desc(SalesReturn.id))
        )
        return list(self.session.scalars(stmt))

    def get_sales_return(self, return_id: int) -> SalesReturn | None:
        stmt = (
            select(SalesReturn)
            .where(SalesReturn.id == return_id)
            .options(
                selectinload(SalesReturn.invoice),
                selectinload(SalesReturn.customer),
                selectinload(SalesReturn.items)
                .selectinload(SalesReturnItem.variant)
                .selectinload(ProductVariant.product),
                selectinload(SalesReturn.items)
                .selectinload(SalesReturnItem.exchange_variant)
                .selectinload(ProductVariant.product),
            )
        )
        return self.session.scalar(stmt)

    def create_multi_sales_return(
        self,
        *,
        invoice_id: int,
        lines: list[ReturnLineInput],
        notes: str | None = None,
    ) -> SalesReturn:
        if not lines:
            raise ValueError("Add at least one return or exchange item")
        invoice = self.get_invoice(invoice_id)
        if not invoice:
            raise ValueError(f"Invoice {invoice_id} not found")

        return_items: list[SalesReturnItem] = []
        total_credit = Decimal("0.00")
        actions_used: set[str] = set()

        for line in lines:
            ret_variant = self.session.get(ProductVariant, line.returned_variant_id)
            if not ret_variant:
                raise ValueError(f"Returned variant {line.returned_variant_id} not found")
            qty = _q(line.quantity)
            if qty <= 0:
                raise ValueError("Return quantity must be positive")
            matching_item = next(
                (i for i in invoice.items if i.variant_id == line.returned_variant_id),
                None,
            )
            if not matching_item:
                raise ValueError(
                    f"Variant {ret_variant.barcode} does not belong to {invoice.invoice_number}"
                )

            unit_effective = _q(matching_item.line_total / matching_item.quantity)
            refund_amount = _q(unit_effective * qty)
            ret_variant.stock_qty = _q(ret_variant.stock_qty + qty)

            actions_used.add(line.action_type)
            exchange_amount = Decimal("0.00")
            if line.action_type == "EXCHANGE":
                if not line.exchange_variant_id:
                    raise ValueError("Exchange requires selecting a replacement variant")
                ex_variant = self.session.scalar(
                    select(ProductVariant)
                    .where(ProductVariant.id == line.exchange_variant_id)
                    .options(selectinload(ProductVariant.product))
                )
                if not ex_variant:
                    raise ValueError("Replacement variant not found")
                if ex_variant.stock_qty < qty:
                    raise ValueError(
                        f"Insufficient stock for exchange variant {ex_variant.barcode}"
                    )
                ex_variant.stock_qty = _q(ex_variant.stock_qty - qty)
                ex_gst = _q(
                    ex_variant.selling_price * ex_variant.product.gst_rate / Decimal("100")
                )
                exchange_amount = _q((ex_variant.selling_price + ex_gst) * qty)
                diff = _q(refund_amount - exchange_amount)
                if diff > 0:
                    total_credit = _q(total_credit + diff)
            else:
                total_credit = _q(total_credit + refund_amount)

            return_items.append(
                SalesReturnItem(
                    variant_id=ret_variant.id,
                    quantity=qty,
                    action_type=line.action_type,
                    exchange_variant_id=line.exchange_variant_id
                    if line.action_type == "EXCHANGE"
                    else None,
                    refund_amount=refund_amount,
                    exchange_amount=exchange_amount,
                )
            )

        if total_credit > 0:
            invoice.customer.store_credit_balance = _q(
                invoice.customer.store_credit_balance + total_credit
            )

        overall_type = (
            "MIXED"
            if len(actions_used) > 1
            else next(iter(actions_used), "RETURN_CREDIT")
        )
        latest_id = self.session.scalar(
            select(SalesReturn.id).order_by(desc(SalesReturn.id)).limit(1)
        )
        ret_no = f"RET-{date.today().year}-{(latest_id or 0) + 1:04d}"

        sales_return = SalesReturn(
            return_number=ret_no,
            invoice_id=invoice.id,
            customer_id=invoice.customer_id,
            return_type=overall_type,
            refund_credit_amount=total_credit,
            notes=notes.strip() if notes else None,
            items=return_items,
        )
        self.session.add(sales_return)
        self.session.flush()
        record_change(
            self.session,
            entity_type="sales_return",
            entity_id=sales_return.id,
            document_ref=sales_return.return_number,
            version=1,
            action="CREATE",
            summary=(
                f"{overall_type} {sales_return.return_number} on {invoice.invoice_number} "
                f"({len(return_items)} item(s), credit={total_credit})"
            ),
            previous_snapshot=None,
            new_snapshot=sales_return.to_snapshot(),
            actor=self.actor,
        )
        return sales_return

    def create_sales_return(
        self,
        *,
        invoice_id: int,
        returned_variant_id: int,
        quantity: Decimal,
        return_type: str = "RETURN_CREDIT",
        exchange_variant_id: int | None = None,
        notes: str | None = None,
    ) -> SalesReturn:
        return self.create_multi_sales_return(
            invoice_id=invoice_id,
            lines=[
                ReturnLineInput(
                    returned_variant_id=returned_variant_id,
                    quantity=quantity,
                    action_type=return_type,
                    exchange_variant_id=exchange_variant_id,
                )
            ],
            notes=notes,
        )

    # --- Store Settings ---
    def get_store_settings(self) -> StoreSettings:
        settings_row = self.session.scalar(select(StoreSettings).limit(1))
        if not settings_row:
            settings_row = StoreSettings(
                store_name="Billing Point Textiles",
                tagline="Sarees, Suits, Fabrics & Ready-made",
                phone="+91-9876543210",
                address="Main Market Road",
                invoice_footer="Exchange within 7 days with original tag & bill.",
                thermal_width=32,
            )
            self.session.add(settings_row)
            self.session.flush()
        return settings_row

    def update_store_settings(
        self,
        *,
        store_name: str,
        tagline: str | None = None,
        phone: str | None = None,
        email: str | None = None,
        gstin: str | None = None,
        address: str | None = None,
        invoice_footer: str | None = None,
        thermal_width: int = 32,
        printer_type: str = "Thermal Printer",
        paper_size: str = "Thermal 2-inch (58mm)",
        invoice_layout: str = "Compact POS",
        show_gstin: bool = True,
        show_item_discount: bool = True,
        print_copies: int = 1,
        show_udhaar_history: bool = True,
        udhaar_history_limit: int = 3,
        gst_enabled: bool = True,
        default_printer_name: str | None = None,
    ) -> StoreSettings:
        row = self.get_store_settings()
        prev = row.to_snapshot()
        row.store_name = store_name.strip() or "Billing Point Textiles"
        row.tagline = tagline.strip() if tagline else None
        row.phone = phone.strip() if phone else None
        row.email = email.strip() if email else None
        row.gstin = gstin.strip() if gstin else None
        row.address = address.strip() if address else None
        row.invoice_footer = invoice_footer.strip() if invoice_footer else None
        row.printer_type = printer_type
        row.paper_size = paper_size
        row.invoice_layout = invoice_layout
        row.show_gstin = show_gstin
        row.show_item_discount = show_item_discount
        row.print_copies = max(1, int(print_copies))
        row.show_udhaar_history = bool(show_udhaar_history)
        row.udhaar_history_limit = max(1, min(20, int(udhaar_history_limit)))
        row.gst_enabled = bool(gst_enabled)
        row.default_printer_name = (
            default_printer_name.strip()
            if default_printer_name and default_printer_name.strip()
            else None
        )
        if "3-inch" in paper_size or "A6" in paper_size or int(thermal_width) >= 48:
            row.thermal_width = 48
        elif "A5" in paper_size:
            row.thermal_width = 64
        elif "A4" in paper_size or "A3" in paper_size:
            row.thermal_width = 80
        else:
            row.thermal_width = 32
        self.session.flush()
        record_change(
            self.session,
            entity_type="store_settings",
            entity_id=row.id,
            document_ref="STORE-SETTINGS",
            version=self._next_log_version("store_settings", row.id),
            action="UPDATE",
            summary=f"Updated store settings for '{row.store_name}'",
            previous_snapshot=prev,
            new_snapshot=row.to_snapshot(),
            actor=self.actor,
        )
        return row

    # --- Change Tracking ---
    def list_change_logs(
        self, entity_type: str = "ALL", doc_ref: str = "", limit: int = 200
    ) -> list[DocumentChangeLog]:
        stmt = select(DocumentChangeLog).order_by(
            desc(DocumentChangeLog.created_at), desc(DocumentChangeLog.id)
        )
        if entity_type and entity_type != "ALL":
            stmt = stmt.where(DocumentChangeLog.entity_type == entity_type)
        if doc_ref.strip():
            stmt = stmt.where(
                DocumentChangeLog.document_ref.ilike(f"%{doc_ref.strip()}%")
            )
        return list(self.session.scalars(stmt.limit(limit)))

    def _next_log_version(self, entity_type: str, entity_id: int) -> int:
        latest = self.session.scalar(
            select(DocumentChangeLog.version)
            .where(
                DocumentChangeLog.entity_type == entity_type,
                DocumentChangeLog.entity_id == entity_id,
            )
            .order_by(desc(DocumentChangeLog.version))
            .limit(1)
        )
        return (latest or 0) + 1
