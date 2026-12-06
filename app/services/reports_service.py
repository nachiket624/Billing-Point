"""Reporting service: Daily Sales, Velocity, Category/Brand, Profit, GSTR-1 & GSTR-3B."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    Invoice,
    InvoiceItem,
    Product,
    ProductVariant,
    Purchase,
)


class ReportsService:
    """Analytical and GST compliance reports for Clothing & Textile POS."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def daily_sales_summary(self, target_date: date | None = None) -> dict[str, Decimal | int]:
        day = target_date or date.today()
        invoices = list(
            self.session.scalars(
                select(Invoice).where(
                    Invoice.issue_date == day, Invoice.status != "CANCELLED"
                )
            )
        )
        return {
            "invoice_count": len(invoices),
            "total_sales": sum((i.grand_total for i in invoices), Decimal("0.00")),
            "cash_in_hand": sum((i.paid_cash for i in invoices), Decimal("0.00")),
            "upi_total": sum((i.paid_upi for i in invoices), Decimal("0.00")),
            "card_total": sum((i.paid_card for i in invoices), Decimal("0.00")),
            "udhaar_total": sum((i.udhaar_added for i in invoices), Decimal("0.00")),
        }

    def sales_trend_by_day(self, days: int = 7) -> dict[str, Decimal]:
        """Return chronological daily sales totals for the last `days` days."""
        today = date.today()
        start_day = today - timedelta(days=days - 1)
        totals: dict[str, Decimal] = {
            (start_day + timedelta(days=offset)).strftime("%d %b"): Decimal("0.00")
            for offset in range(days)
        }
        invoices = list(
            self.session.scalars(
                select(Invoice).where(
                    Invoice.issue_date >= start_day,
                    Invoice.status != "CANCELLED",
                )
            )
        )
        for inv in invoices:
            key = inv.issue_date.strftime("%d %b")
            if key in totals:
                totals[key] += inv.grand_total
        return totals

    def payment_mode_breakdown(self) -> dict[str, Decimal]:
        """Return total collections split by Cash, UPI, Card, Store Credit, and Udhaar."""
        invoices = list(
            self.session.scalars(
                select(Invoice).where(Invoice.status != "CANCELLED")
            )
        )
        return {
            "Cash": sum((i.paid_cash for i in invoices), Decimal("0.00")),
            "UPI": sum((i.paid_upi for i in invoices), Decimal("0.00")),
            "Card": sum((i.paid_card for i in invoices), Decimal("0.00")),
            "Credit": sum((i.paid_store_credit for i in invoices), Decimal("0.00")),
            "Udhaar": sum((i.udhaar_added for i in invoices), Decimal("0.00")),
        }

    def item_velocity_report(self) -> dict[str, list[dict[str, object]]]:
        """Return top-selling variants and slow-moving/dead stock (0 sales)."""
        sold_rows = self.session.execute(
            select(
                InvoiceItem.variant_id,
                func.sum(InvoiceItem.quantity).label("qty_sold"),
                func.sum(InvoiceItem.line_total).label("revenue"),
            )
            .join(Invoice)
            .where(Invoice.status != "CANCELLED", InvoiceItem.variant_id.is_not(None))
            .group_by(InvoiceItem.variant_id)
        ).all()
        sold_map = {
            row.variant_id: (Decimal(row.qty_sold or 0), Decimal(row.revenue or 0))
            for row in sold_rows
        }

        variants = list(
            self.session.scalars(
                select(ProductVariant).options(selectinload(ProductVariant.product))
            )
        )
        top_selling: list[dict[str, object]] = []
        dead_stock: list[dict[str, object]] = []

        for v in variants:
            qty_sold, revenue = sold_map.get(v.id, (Decimal("0.00"), Decimal("0.00")))
            entry = {
                "barcode": v.barcode,
                "name": f"{v.product.name} ({v.size}/{v.colour})",
                "category": v.product.category,
                "stock_qty": float(v.stock_qty),
                "qty_sold": float(qty_sold),
                "revenue": float(revenue),
            }
            if qty_sold > 0:
                top_selling.append(entry)
            else:
                dead_stock.append(entry)

        top_selling.sort(key=lambda x: float(x["qty_sold"]), reverse=True)
        return {"top_selling": top_selling, "dead_stock": dead_stock}

    def category_brand_sales(self) -> dict[str, dict[str, Decimal]]:
        items = list(
            self.session.scalars(
                select(InvoiceItem)
                .join(Invoice)
                .where(Invoice.status != "CANCELLED")
                .options(
                    selectinload(InvoiceItem.variant).selectinload(ProductVariant.product)
                )
            )
        )
        by_category: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
        by_brand: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))

        for item in items:
            if item.variant and item.variant.product:
                cat = item.variant.product.category
                brand = item.variant.product.brand or "Unbranded"
            else:
                cat = "Other"
                brand = "Unbranded"
            by_category[cat] += item.line_total
            by_brand[brand] += item.line_total

        return {"by_category": dict(by_category), "by_brand": dict(by_brand)}

    def profit_report(self) -> dict[str, Decimal]:
        """Compare net selling revenue against cost price of sold items."""
        items = list(
            self.session.scalars(
                select(InvoiceItem)
                .join(Invoice)
                .where(Invoice.status != "CANCELLED")
            )
        )
        total_revenue = Decimal("0.00")
        total_cost = Decimal("0.00")
        for item in items:
            net_sale = (item.quantity * item.unit_price) - item.discount_amount
            total_revenue += net_sale
            total_cost += item.quantity * item.cost_price

        gross_profit = total_revenue - total_cost
        return {
            "net_revenue": total_revenue,
            "total_cost": total_cost,
            "gross_profit": gross_profit,
        }

    def profit_by_period(self) -> list[dict[str, object]]:
        """Return actual revenue, cost, profit, and margin for Day, Week, Month, and All Time."""
        today = date.today()
        periods = [
            ("Today (1 Day)", today),
            ("This Week (7 Days)", today - timedelta(days=6)),
            ("This Month (30 Days)", today - timedelta(days=29)),
            ("All Time", None),
        ]
        invoices = list(
            self.session.scalars(
                select(Invoice)
                .where(Invoice.status != "CANCELLED")
                .options(selectinload(Invoice.items))
            )
        )
        rows: list[dict[str, object]] = []
        for label, start_day in periods:
            matching = [
                inv
                for inv in invoices
                if start_day is None or inv.issue_date >= start_day
            ]
            net_rev = Decimal("0.00")
            tot_cost = Decimal("0.00")
            for inv in matching:
                for item in inv.items:
                    net_rev += (item.quantity * item.unit_price) - item.discount_amount
                    tot_cost += item.quantity * item.cost_price
                net_rev -= inv.bill_discount
            profit = net_rev - tot_cost
            margin = (
                (profit / net_rev * Decimal("100")).quantize(Decimal("0.01"))
                if net_rev > 0
                else Decimal("0.00")
            )
            rows.append(
                {
                    "period": label,
                    "bill_count": len(matching),
                    "net_revenue": float(net_rev),
                    "total_cost": float(tot_cost),
                    "actual_profit": float(profit),
                    "margin_pct": float(margin),
                }
            )
        return rows

    def profit_trend_by_day(self, days: int = 14) -> list[dict[str, object]]:
        """Return chronological daily net revenue, cost, and actual profit."""
        today = date.today()
        start_day = today - timedelta(days=days - 1)
        buckets: dict[date, dict[str, Decimal]] = {
            start_day + timedelta(days=offset): {
                "revenue": Decimal("0.00"),
                "cost": Decimal("0.00"),
            }
            for offset in range(days)
        }
        invoices = list(
            self.session.scalars(
                select(Invoice)
                .where(Invoice.issue_date >= start_day, Invoice.status != "CANCELLED")
                .options(selectinload(Invoice.items))
            )
        )
        for inv in invoices:
            bucket = buckets.get(inv.issue_date)
            if not bucket:
                continue
            for item in inv.items:
                bucket["revenue"] += (item.quantity * item.unit_price) - item.discount_amount
                bucket["cost"] += item.quantity * item.cost_price
            bucket["revenue"] -= inv.bill_discount

        return [
            {
                "label": day.strftime("%d %b"),
                "revenue": float(vals["revenue"]),
                "cost": float(vals["cost"]),
                "profit": float(vals["revenue"] - vals["cost"]),
            }
            for day, vals in buckets.items()
        ]

    def product_revenue_profit_report(self) -> list[dict[str, object]]:
        """Return per-product/variant cost price, selling price, revenue, and actual profit."""
        items = list(
            self.session.scalars(
                select(InvoiceItem)
                .join(Invoice)
                .where(Invoice.status != "CANCELLED")
                .options(
                    selectinload(InvoiceItem.variant).selectinload(ProductVariant.product)
                )
            )
        )
        agg: dict[str, dict[str, object]] = {}
        for item in items:
            if item.variant and item.variant.product:
                key = f"v:{item.variant_id}"
                barcode = item.variant.barcode
                name = f"{item.variant.product.name} ({item.variant.size}/{item.variant.colour})"
                category = item.variant.product.category
                cost_price = item.variant.purchase_price
                selling_price = item.variant.selling_price
            else:
                key = f"d:{item.description}"
                barcode = "-"
                name = item.description
                category = "Other"
                cost_price = item.cost_price
                selling_price = item.unit_price

            entry = agg.setdefault(
                key,
                {
                    "barcode": barcode,
                    "name": name,
                    "category": category,
                    "cost_price": float(cost_price),
                    "selling_price": float(selling_price),
                    "qty_sold": Decimal("0.00"),
                    "net_revenue": Decimal("0.00"),
                    "total_cost": Decimal("0.00"),
                },
            )
            entry["qty_sold"] = Decimal(entry["qty_sold"]) + item.quantity  # type: ignore[arg-type]
            entry["net_revenue"] = Decimal(entry["net_revenue"]) + (  # type: ignore[arg-type]
                (item.quantity * item.unit_price) - item.discount_amount
            )
            entry["total_cost"] = Decimal(entry["total_cost"]) + (  # type: ignore[arg-type]
                item.quantity * item.cost_price
            )

        rows: list[dict[str, object]] = []
        for entry in agg.values():
            rev = Decimal(entry["net_revenue"])  # type: ignore[arg-type]
            cost = Decimal(entry["total_cost"])  # type: ignore[arg-type]
            profit = rev - cost
            margin = (
                (profit / rev * Decimal("100")).quantize(Decimal("0.01"))
                if rev > 0
                else Decimal("0.00")
            )
            rows.append(
                {
                    "barcode": entry["barcode"],
                    "name": entry["name"],
                    "category": entry["category"],
                    "cost_price": entry["cost_price"],
                    "selling_price": entry["selling_price"],
                    "qty_sold": float(Decimal(entry["qty_sold"])),  # type: ignore[arg-type]
                    "net_revenue": float(rev),
                    "total_cost": float(cost),
                    "actual_profit": float(profit),
                    "margin_pct": float(margin),
                }
            )
        rows.sort(key=lambda r: float(r["actual_profit"]), reverse=True)
        return rows

    def gst_reports(self) -> dict[str, object]:
        """Compute GSTR-1 (Outward by slab) and GSTR-3B (Output vs Input ITC)."""
        items = list(
            self.session.scalars(
                select(InvoiceItem)
                .join(Invoice)
                .where(Invoice.status != "CANCELLED")
            )
        )
        gstr1_slabs: dict[str, dict[str, Decimal]] = defaultdict(
            lambda: {"taxable": Decimal("0.00"), "gst": Decimal("0.00")}
        )
        output_gst = Decimal("0.00")

        for item in items:
            slab_key = f"{item.gst_rate:.0f}%"
            taxable = (item.quantity * item.unit_price) - item.discount_amount
            gstr1_slabs[slab_key]["taxable"] += taxable
            gstr1_slabs[slab_key]["gst"] += item.gst_amount
            output_gst += item.gst_amount

        input_gst = self.session.scalar(
            select(func.coalesce(func.sum(Purchase.input_gst_total), 0))
        ) or Decimal("0.00")
        input_gst_dec = Decimal(str(input_gst))

        return {
            "gstr1_slabs": dict(gstr1_slabs),
            "gstr3b": {
                "output_gst": output_gst,
                "input_gst_credit": input_gst_dec,
                "net_gst_payable": output_gst - input_gst_dec,
            },
        }
