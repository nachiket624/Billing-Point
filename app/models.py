"""SQLAlchemy ORM models for Clothing & Textile Billing Point."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

UNIT_TYPES = ("PCS", "METRE")
INVOICE_STATUSES = ("DRAFT", "PAID", "PARTIAL", "UDHAAR", "CANCELLED")
RETURN_TYPES = ("RETURN_CREDIT", "EXCHANGE", "MIXED")
CHANGE_ACTIONS = ("CREATE", "UPDATE", "STATUS_CHANGE", "DELETE")


class Customer(Base):
    """Customer master record with Udhaar & Store Credit tracking."""

    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    email: Mapped[str | None] = mapped_column(String(180), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    gstin: Mapped[str | None] = mapped_column(String(64), nullable=True)
    udhaar_balance: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    store_credit_balance: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    udhaar_reminder_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    udhaar_reminder_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_reminder_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_reminded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reminder_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    invoices: Mapped[list[Invoice]] = relationship(back_populates="customer")

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "phone": self.phone,
            "email": self.email,
            "address": self.address,
            "gstin": self.gstin,
            "udhaar_balance": float(self.udhaar_balance),
            "store_credit_balance": float(self.store_credit_balance),
            "udhaar_reminder_enabled": bool(self.udhaar_reminder_enabled),
            "udhaar_reminder_days": self.udhaar_reminder_days,
            "next_reminder_date": (
                self.next_reminder_date.isoformat() if self.next_reminder_date else None
            ),
            "last_reminded_at": (
                self.last_reminded_at.isoformat() if self.last_reminded_at else None
            ),
            "reminder_note": self.reminder_note,
        }


class Supplier(Base):
    """Wholesaler / supplier master with payable balance."""

    __tablename__ = "suppliers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    gstin: Mapped[str | None] = mapped_column(String(64), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    balance_owed: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    payment_reminder_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    payment_reminder_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    next_reminder_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_reminded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reminder_note: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "phone": self.phone,
            "gstin": self.gstin,
            "balance_owed": float(self.balance_owed),
            "payment_reminder_enabled": bool(self.payment_reminder_enabled),
            "payment_reminder_days": self.payment_reminder_days,
            "next_reminder_date": (
                self.next_reminder_date.isoformat() if self.next_reminder_date else None
            ),
            "last_reminded_at": (
                self.last_reminded_at.isoformat() if self.last_reminded_at else None
            ),
            "reminder_note": self.reminder_note,
        }


class Product(Base):
    """Clothing/textile product master (category, brand, fabric, unit, GST slab)."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sku: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    brand: Mapped[str | None] = mapped_column(String(80), nullable=True)
    fabric: Mapped[str | None] = mapped_column(String(80), nullable=True)
    unit_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="PCS"
    )
    gst_rate: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("5.00")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    variants: Mapped[list[ProductVariant]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "sku": self.sku,
            "name": self.name,
            "category": self.category,
            "brand": self.brand,
            "fabric": self.fabric,
            "unit_type": self.unit_type,
            "gst_rate": float(self.gst_rate),
            "is_active": bool(self.is_active),
        }


class ProductVariant(Base):
    """Size & colour variant with unique barcode and live stock count."""

    __tablename__ = "product_variants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
    )
    barcode: Mapped[str] = mapped_column(String(80), nullable=False, unique=True, index=True)
    size: Mapped[str] = mapped_column(String(32), nullable=False, default="Free")
    colour: Mapped[str] = mapped_column(String(48), nullable=False, default="Default")
    purchase_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    selling_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    stock_qty: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("0.00")
    )
    min_stock_level: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("5.00")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    product: Mapped[Product] = relationship(back_populates="variants")

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "product_id": self.product_id,
            "barcode": self.barcode,
            "size": self.size,
            "colour": self.colour,
            "purchase_price": float(self.purchase_price),
            "selling_price": float(self.selling_price),
            "stock_qty": float(self.stock_qty),
            "min_stock_level": float(self.min_stock_level),
        }


class Invoice(Base):
    """POS GST invoice with split payments and Udhaar tracking."""

    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    invoice_number: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", onupdate="CASCADE", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        Enum(*INVOICE_STATUSES, name="invoice_status"), nullable=False, default="PAID"
    )
    issue_date: Mapped[date] = mapped_column(Date, nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    item_discount_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    bill_discount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    gst_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    grand_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    paid_cash: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    paid_upi: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    paid_card: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    paid_store_credit: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    udhaar_added: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    manual_customer_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    customer: Mapped[Customer] = relationship(back_populates="invoices")
    items: Mapped[list[InvoiceItem]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )

    @property
    def display_customer_name(self) -> str:
        manual = (self.manual_customer_name or "").strip()
        if manual:
            return manual
        return self.customer.name if self.customer else "Walk-in Customer"

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "invoice_number": self.invoice_number,
            "customer_id": self.customer_id,
            "manual_customer_name": self.manual_customer_name,
            "status": self.status,
            "issue_date": self.issue_date.isoformat() if self.issue_date else None,
            "subtotal": float(self.subtotal),
            "item_discount_total": float(self.item_discount_total),
            "bill_discount": float(self.bill_discount),
            "gst_total": float(self.gst_total),
            "grand_total": float(self.grand_total),
            "paid_cash": float(self.paid_cash),
            "paid_upi": float(self.paid_upi),
            "paid_card": float(self.paid_card),
            "paid_store_credit": float(self.paid_store_credit),
            "udhaar_added": float(self.udhaar_added),
            "version": self.version,
            "items": [item.to_snapshot() for item in self.items],
        }


class InvoiceItem(Base):
    """Line item belonging to a POS invoice."""

    __tablename__ = "invoice_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    invoice_id: Mapped[int] = mapped_column(
        ForeignKey("invoices.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
    )
    variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_variants.id", onupdate="CASCADE", ondelete="SET NULL"),
        nullable=True,
    )
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    unit_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="PCS"
    )
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("1.00")
    )
    unit_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    discount_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    gst_rate: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("5.00")
    )
    gst_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    cost_price: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    line_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )

    invoice: Mapped[Invoice] = relationship(back_populates="items")
    variant: Mapped[ProductVariant | None] = relationship()

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "variant_id": self.variant_id,
            "description": self.description,
            "unit_type": self.unit_type,
            "quantity": float(self.quantity),
            "unit_price": float(self.unit_price),
            "discount_amount": float(self.discount_amount),
            "gst_rate": float(self.gst_rate),
            "gst_amount": float(self.gst_amount),
            "line_total": float(self.line_total),
        }


class Purchase(Base):
    """Supplier purchase entry with input GST credit and payable tracking."""

    __tablename__ = "purchases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    purchase_number: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    supplier_id: Mapped[int] = mapped_column(
        ForeignKey("suppliers.id", onupdate="CASCADE", ondelete="RESTRICT"),
        nullable=False,
    )
    supplier_invoice_no: Mapped[str | None] = mapped_column(String(80), nullable=True)
    purchase_date: Mapped[date] = mapped_column(Date, nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    input_gst_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    grand_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    amount_paid: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    balance_due: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    supplier: Mapped[Supplier] = relationship()
    items: Mapped[list[PurchaseItem]] = relationship(
        back_populates="purchase", cascade="all, delete-orphan"
    )

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "purchase_number": self.purchase_number,
            "supplier_id": self.supplier_id,
            "supplier_invoice_no": self.supplier_invoice_no,
            "purchase_date": self.purchase_date.isoformat(),
            "subtotal": float(self.subtotal),
            "input_gst_total": float(self.input_gst_total),
            "grand_total": float(self.grand_total),
            "amount_paid": float(self.amount_paid),
            "balance_due": float(self.balance_due),
        }


class PurchaseItem(Base):
    """Line item for supplier purchase."""

    __tablename__ = "purchase_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    purchase_id: Mapped[int] = mapped_column(
        ForeignKey("purchases.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
    )
    variant_id: Mapped[int] = mapped_column(
        ForeignKey("product_variants.id", onupdate="CASCADE", ondelete="RESTRICT"),
        nullable=False,
    )
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("1.00")
    )
    unit_cost: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    gst_rate: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("5.00")
    )
    gst_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    line_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )

    purchase: Mapped[Purchase] = relationship(back_populates="items")
    variant: Mapped[ProductVariant] = relationship()


class SalesReturn(Base):
    """Sales return or size/colour exchange with store credit note."""

    __tablename__ = "sales_returns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    return_number: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    invoice_id: Mapped[int] = mapped_column(
        ForeignKey("invoices.id", onupdate="CASCADE", ondelete="RESTRICT"),
        nullable=False,
    )
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", onupdate="CASCADE", ondelete="RESTRICT"),
        nullable=False,
    )
    return_type: Mapped[str] = mapped_column(
        Enum(*RETURN_TYPES, name="return_type"), nullable=False, default="RETURN_CREDIT"
    )
    refund_credit_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    invoice: Mapped[Invoice] = relationship()
    customer: Mapped[Customer] = relationship()
    items: Mapped[list[SalesReturnItem]] = relationship(
        back_populates="sales_return", cascade="all, delete-orphan"
    )

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "return_number": self.return_number,
            "invoice_id": self.invoice_id,
            "customer_id": self.customer_id,
            "return_type": self.return_type,
            "refund_credit_amount": float(self.refund_credit_amount),
            "notes": self.notes,
        }


class SalesReturnItem(Base):
    """Returned or exchanged variant item."""

    __tablename__ = "sales_return_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sales_return_id: Mapped[int] = mapped_column(
        ForeignKey("sales_returns.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
    )
    variant_id: Mapped[int] = mapped_column(
        ForeignKey("product_variants.id", onupdate="CASCADE", ondelete="RESTRICT"),
        nullable=False,
    )
    quantity: Mapped[Decimal] = mapped_column(
        Numeric(10, 2), nullable=False, default=Decimal("1.00")
    )
    action_type: Mapped[str] = mapped_column(
        Enum("RETURN_CREDIT", "EXCHANGE", name="return_item_action"),
        nullable=False,
        default="RETURN_CREDIT",
    )
    exchange_variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_variants.id", onupdate="CASCADE", ondelete="SET NULL"),
        nullable=True,
    )
    refund_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    exchange_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )

    sales_return: Mapped[SalesReturn] = relationship(back_populates="items")
    variant: Mapped[ProductVariant] = relationship(foreign_keys=[variant_id])
    exchange_variant: Mapped[ProductVariant | None] = relationship(
        foreign_keys=[exchange_variant_id]
    )


class UdhaarPayment(Base):
    """Installment payment record for customer Udhaar settlement across dates."""

    __tablename__ = "udhaar_payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receipt_number: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payment_mode: Mapped[str] = mapped_column(
        Enum("CASH", "UPI", "CARD", "BANK", name="udhaar_pay_mode"),
        nullable=False,
        default="CASH",
    )
    balance_after: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    customer: Mapped[Customer] = relationship()

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "receipt_number": self.receipt_number,
            "customer_id": self.customer_id,
            "payment_date": self.payment_date.isoformat(),
            "amount": float(self.amount),
            "payment_mode": self.payment_mode,
            "balance_after": float(self.balance_after),
            "notes": self.notes,
        }


class SupplierPayment(Base):
    """Periodic settlement / payment record for wholesaler balances."""

    __tablename__ = "supplier_payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    voucher_number: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    supplier_id: Mapped[int] = mapped_column(
        ForeignKey("suppliers.id", onupdate="CASCADE", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payment_mode: Mapped[str] = mapped_column(
        Enum("CASH", "UPI", "BANK", "CHEQUE", name="supplier_pay_mode"),
        nullable=False,
        default="BANK",
    )
    reference_no: Mapped[str | None] = mapped_column(String(80), nullable=True)
    balance_after: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    notes: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    supplier: Mapped[Supplier] = relationship()

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "voucher_number": self.voucher_number,
            "supplier_id": self.supplier_id,
            "payment_date": self.payment_date.isoformat(),
            "amount": float(self.amount),
            "payment_mode": self.payment_mode,
            "reference_no": self.reference_no,
            "balance_after": float(self.balance_after),
            "notes": self.notes,
        }


class StoreSettings(Base):
    """Store profile and invoice header/footer configuration."""

    __tablename__ = "store_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    store_name: Mapped[str] = mapped_column(
        String(150), nullable=False, default="Billing Point Textiles"
    )
    tagline: Mapped[str | None] = mapped_column(String(200), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    email: Mapped[str | None] = mapped_column(String(180), nullable=True)
    gstin: Mapped[str | None] = mapped_column(String(64), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    invoice_footer: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default="Exchange within 7 days with original tag & bill.",
    )
    thermal_width: Mapped[int] = mapped_column(Integer, nullable=False, default=32)
    printer_type: Mapped[str] = mapped_column(
        String(40), nullable=False, default="Thermal Printer"
    )
    paper_size: Mapped[str] = mapped_column(
        String(40), nullable=False, default="Thermal 2-inch (58mm)"
    )
    invoice_layout: Mapped[str] = mapped_column(
        String(40), nullable=False, default="Compact POS"
    )
    show_gstin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    show_item_discount: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    print_copies: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    show_udhaar_history: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    udhaar_history_limit: Mapped[int] = mapped_column(
        Integer, nullable=False, default=3
    )
    gst_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    store_credit_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    udhaar_reminder_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    udhaar_reminder_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=7
    )
    udhaar_reminder_min_amount: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    udhaar_reminder_message: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default="Namaste {name}, your pending Udhaar at {store_name} is Rs. {balance}. Please settle at your convenience.",
    )
    supplier_reminder_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    supplier_reminder_days: Mapped[int] = mapped_column(
        Integer, nullable=False, default=7
    )
    default_printer_name: Mapped[str | None] = mapped_column(String(180), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "store_name": self.store_name,
            "tagline": self.tagline,
            "phone": self.phone,
            "email": self.email,
            "gstin": self.gstin,
            "address": self.address,
            "invoice_footer": self.invoice_footer,
            "thermal_width": self.thermal_width,
            "paper_size": self.paper_size,
            "invoice_layout": self.invoice_layout,
            "show_gstin": bool(self.show_gstin),
            "show_item_discount": bool(self.show_item_discount),
            "print_copies": self.print_copies,
            "show_udhaar_history": bool(self.show_udhaar_history),
            "udhaar_history_limit": int(self.udhaar_history_limit),
            "gst_enabled": bool(self.gst_enabled),
            "store_credit_enabled": bool(self.store_credit_enabled),
            "udhaar_reminder_enabled": bool(self.udhaar_reminder_enabled),
            "udhaar_reminder_days": int(self.udhaar_reminder_days),
            "udhaar_reminder_min_amount": float(self.udhaar_reminder_min_amount),
            "udhaar_reminder_message": self.udhaar_reminder_message,
            "supplier_reminder_enabled": bool(self.supplier_reminder_enabled),
            "supplier_reminder_days": int(self.supplier_reminder_days),
            "default_printer_name": self.default_printer_name,
        }


class AppUser(Base):
    """Application & Web POS user account with salted PBKDF2 password hash."""

    __tablename__ = "app_users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False, default="Store Admin")
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="ADMIN")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def to_snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "full_name": self.full_name,
            "role": self.role,
            "is_active": bool(self.is_active),
            "last_login_at": (
                self.last_login_at.strftime("%Y-%m-%d %H:%M")
                if self.last_login_at
                else None
            ),
        }


class DocumentChangeLog(Base):
    """Immutable audit / change-tracking log for all billing & context documents."""

    __tablename__ = "document_change_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    document_ref: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    action: Mapped[str] = mapped_column(
        Enum(*CHANGE_ACTIONS, name="change_action"), nullable=False
    )
    actor: Mapped[str] = mapped_column(String(100), nullable=False, default="system")
    summary: Mapped[str] = mapped_column(String(255), nullable=False)
    diff_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    previous_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    new_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), index=True
    )
