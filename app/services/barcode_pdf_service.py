"""Vector Code-39 barcode renderer and A4 multi-label PDF sheet generator."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPageSize, QPainter, QPen
from PySide6.QtPrintSupport import QPrinter

# Standard Code-39 bar/space width patterns (9 elements: bar, space, bar, ...)
CODE39_TABLE: dict[str, str] = {
    "0": "nnnwwnwnn", "1": "wnnwnnnnw", "2": "nnwwnnnnw", "3": "wnwwnnnnn",
    "4": "nnnwwnnnw", "5": "wnnwwnnnn", "6": "nnwwwnnnn", "7": "nnnwnnwnw",
    "8": "wnnwnnwnn", "9": "nnwwnnwnn", "A": "wnnnnwnnw", "B": "nnwnnwnnw",
    "C": "wnwnnwnnn", "D": "nnnnwwnnw", "E": "wnnnwwnnn", "F": "nnwnwwnnn",
    "G": "nnnnnwwnw", "H": "wnnnnwwnn", "I": "nnwnnwwnn", "J": "nnnnwwwnn",
    "K": "wnnnnnnww", "L": "nnwnnnnww", "M": "wnwnnnnwn", "N": "nnnnwnnww",
    "O": "wnnnwnnwn", "P": "nnwnwnnwn", "Q": "nnnnnnwww", "R": "wnnnnnwwn",
    "S": "nnwnnnwwn", "T": "nnnnwnwwn", "U": "wwnnnnnnw", "V": "nwwnnnnnw",
    "W": "wwwnnnnnn", "X": "nwnnwnnnw", "Y": "wwnnwnnnn", "Z": "nwwnwnnnn",
    "-": "nwnnnnwnw", ".": "wwnnnnwnn", " ": "nwwnnnwnn", "$": "nwnwnwnnn",
    "/": "nwnwnnnwn", "+": "nwnnnwnwn", "%": "nnnwnwnwn", "*": "nwnnwnwnn",
}


@dataclass(frozen=True)
class BarcodeLabelItem:
    """Single barcode sticker specification with per-product display options."""

    manufacturer: str
    product_name: str
    variant_info: str
    sku: str
    barcode: str
    mrp: float
    copies: int
    store_sub: str = ""
    store_phone: str = ""


def encode_code39_modules(text: str) -> list[tuple[bool, int]]:
    """Return list of (is_bar, width_units) for a Code-39 barcode."""
    cleaned = "".join(ch for ch in text.upper() if ch in CODE39_TABLE and ch != "*")
    if not cleaned:
        cleaned = "000000"
    full = f"*{cleaned}*"
    modules: list[tuple[bool, int]] = []
    for idx, ch in enumerate(full):
        pattern = CODE39_TABLE[ch]
        for elem_idx, width_char in enumerate(pattern):
            is_bar = elem_idx % 2 == 0
            units = 3 if width_char == "w" else 1
            modules.append((is_bar, units))
        if idx < len(full) - 1:
            modules.append((False, 1))
    return modules


def draw_code39_barcode(painter: QPainter, rect: QRectF, code: str) -> None:
    """Paint crisp vector Code-39 bars with quiet zones inside `rect`."""
    modules = encode_code39_modules(code)
    total_units = sum(u for _, u in modules)
    if total_units <= 0:
        return
    # Add 6-unit quiet zones on left and right for reliable scanning
    quiet_units = 6
    unit_w = rect.width() / (total_units + 2 * quiet_units)
    x = rect.left() + quiet_units * unit_w
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#000000"))
    for is_bar, units in modules:
        w = units * unit_w
        if is_bar:
            painter.drawRect(QRectF(x, rect.top(), w, rect.height()))
        x += w
    painter.restore()


def _elide(fm: QFontMetrics, text: str, max_px: float) -> str:
    return fm.elidedText(text, Qt.TextElideMode.ElideRight, max(20, int(max_px)))


def render_barcode_sheet(
    printer: QPrinter,
    items: list[BarcodeLabelItem],
    *,
    columns: int = 3,
    rows_per_page: int = 8,
    label_width_mm: float | None = None,
    label_height_mm: float | None = None,
) -> None:
    """Render a barcode sticker sheet with auto-fit or explicit mm sticker dimensions."""
    expanded: list[BarcodeLabelItem] = []
    for item in items:
        for _ in range(max(1, item.copies)):
            expanded.append(item)
    if not expanded:
        return

    painter = QPainter(printer)
    if not painter.isActive():
        return

    try:
        page_rect = printer.pageRect(QPrinter.Unit.DevicePixel)
        margin_x = page_rect.width() * 0.03
        margin_y = page_rect.height() * 0.025
        gap_x = page_rect.width() * 0.015
        gap_y = page_rect.height() * 0.010

        if label_width_mm and label_width_mm > 0:
            px_w = float(label_width_mm) * (printer.logicalDpiX() / 25.4)
            avail_w = max(px_w, page_rect.width() - 2 * margin_x)
            cell_w = min(px_w, avail_w)
            columns = max(1, int((avail_w + gap_x) // (cell_w + gap_x)))
        else:
            usable_w = page_rect.width() - 2 * margin_x - (columns - 1) * gap_x
            cell_w = usable_w / columns

        if label_height_mm and label_height_mm > 0:
            px_h = float(label_height_mm) * (printer.logicalDpiY() / 25.4)
            avail_h = max(px_h, page_rect.height() - 2 * margin_y)
            base_cell_h = min(px_h, avail_h)
        else:
            usable_h = page_rect.height() - 2 * margin_y - (rows_per_page - 1) * gap_y
            base_cell_h = usable_h / rows_per_page
        pad = cell_w * 0.04

        font_hdr = QFont("Segoe UI", 7, QFont.Weight.Bold)
        font_sub = QFont("Segoe UI", 6)
        font_price = QFont("Segoe UI", 9, QFont.Weight.Bold)
        font_code = QFont("Consolas", 6)

        cur_y = margin_y
        for row_start in range(0, len(expanded), columns):
            row_labels = expanded[row_start : row_start + columns]

            # Compute required height for each sticker in this row so none clip
            row_metrics: list[tuple[str, str, str, float, float, float]] = []
            max_row_h = base_cell_h
            for label in row_labels:
                hdr_text = label.manufacturer
                if label.store_sub:
                    hdr_text = f"{hdr_text}\n{label.store_sub}"
                right_info = label.variant_info
                if label.store_phone:
                    right_info = f"{label.variant_info}\nPh: {label.store_phone}"

                painter.setFont(font_hdr)
                fm_h = painter.fontMetrics()
                z1_rect = fm_h.boundingRect(
                    0,
                    0,
                    int(cell_w - 2 * pad),
                    1000,
                    Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                    hdr_text,
                )
                z1_h = max(base_cell_h * 0.22, float(z1_rect.height()) + base_cell_h * 0.08)

                painter.setFont(font_sub)
                fm_s = painter.fontMetrics()
                left_rect = fm_s.boundingRect(
                    0,
                    0,
                    int(cell_w * 0.52),
                    1000,
                    Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
                    label.product_name,
                )
                right_rect = fm_s.boundingRect(
                    0,
                    0,
                    int(cell_w * 0.40),
                    1000,
                    Qt.AlignmentFlag.AlignRight | Qt.TextFlag.TextWordWrap,
                    right_info,
                )
                z2_h = max(
                    base_cell_h * 0.22,
                    float(max(left_rect.height(), right_rect.height())) + base_cell_h * 0.06,
                )
                z3_h = base_cell_h * 0.54
                needed_h = z1_h + z2_h + z3_h + 8
                max_row_h = max(max_row_h, needed_h)
                row_metrics.append((hdr_text, label.product_name, right_info, z1_h, z2_h, z3_h))

            if cur_y + max_row_h > page_rect.height() - margin_y:
                printer.newPage()
                cur_y = margin_y

            for col, (label, (hdr_text, prod_name, right_info, z1_h, z2_h, z3_h)) in enumerate(
                zip(row_labels, row_metrics)
            ):
                x = margin_x + col * (cell_w + gap_x)
                y = cur_y

                painter.setPen(QPen(QColor("#64748B"), max(1.0, base_cell_h * 0.012)))
                painter.setBrush(QColor("#FFFFFF"))
                painter.drawRoundedRect(QRectF(x, y, cell_w, max_row_h), 4, 4)

                # Zone 1: Wrapped Store / Brand Header
                painter.drawLine(x, y + z1_h, x + cell_w, y + z1_h)
                painter.setPen(QColor("#0F172A"))
                painter.setFont(font_hdr)
                painter.drawText(
                    QRectF(x + pad, y + 2, cell_w - 2 * pad, z1_h - 4),
                    Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                    hdr_text,
                )

                # Zone 2: Wrapped Product Name + Variant / Phone
                z2_y = y + z1_h + 2
                painter.setFont(font_sub)
                painter.drawText(
                    QRectF(x + pad, z2_y, cell_w * 0.52, z2_h),
                    Qt.AlignmentFlag.AlignLeft
                    | Qt.AlignmentFlag.AlignVCenter
                    | Qt.TextFlag.TextWordWrap,
                    prod_name,
                )
                painter.drawText(
                    QRectF(x + cell_w * 0.54, z2_y, cell_w * 0.42, z2_h),
                    Qt.AlignmentFlag.AlignRight
                    | Qt.AlignmentFlag.AlignVCenter
                    | Qt.TextFlag.TextWordWrap,
                    right_info,
                )

                # Zone 3: Fixed generous MRP + Vector Barcode
                z3_y = z2_y + z2_h + 2
                avail_z3_h = max(z3_h, max_row_h - z1_h - z2_h - 6)
                painter.setFont(font_price)
                painter.drawText(
                    QRectF(x + pad, z3_y, cell_w * 0.32, avail_z3_h),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    f"Rs.{label.mrp:,.0f}",
                )

                bar_rect = QRectF(
                    x + cell_w * 0.34,
                    z3_y + 2,
                    cell_w * 0.62,
                    avail_z3_h * 0.68,
                )
                draw_code39_barcode(painter, bar_rect, label.barcode)

                painter.setFont(font_code)
                painter.drawText(
                    QRectF(
                        x + cell_w * 0.34,
                        bar_rect.bottom() + 1,
                        cell_w * 0.62,
                        avail_z3_h * 0.28,
                    ),
                    Qt.AlignmentFlag.AlignCenter,
                    label.barcode,
                )

            cur_y += max_row_h + gap_y
    finally:
        painter.end()


BARCODE_LABEL_PRESETS: dict[str, tuple[float, float] | None] = {
    "Auto (Fit Page & Columns)": None,
    "Small Sticker (38 x 25 mm)": (38.0, 25.0),
    "Standard Retail (50 x 25 mm)": (50.0, 25.0),
    "Medium Tag (50 x 38 mm)": (50.0, 38.0),
    "Large Apparel Tag (65 x 35 mm)": (65.0, 35.0),
    "Wide Roll (80 x 40 mm)": (80.0, 40.0),
}


def resolve_barcode_page_size(
    page_size: str = "A4",
    *,
    custom_width_mm: float | None = None,
    custom_height_mm: float | None = None,
) -> tuple[QPageSize, int, int]:
    """Return (QPageSize, default_columns, default_rows_per_page) for a named or custom page size."""
    key = (page_size or "A4").strip().lower()
    if "custom" in key:
        w = max(20.0, float(custom_width_mm or 100.0))
        h = max(20.0, float(custom_height_mm or 150.0))
        cols = max(1, min(8, int(w // 55)))
        rows = max(1, min(18, int(h // 30)))
        return (
            QPageSize(QSizeF(w, h), QPageSize.Unit.Millimeter, f"Custom {w:g}x{h:g}mm"),
            cols,
            rows,
        )
    if "a0" in key:
        return QPageSize(QPageSize.PageSizeId.A0), 8, 18
    if "a1" in key:
        return QPageSize(QPageSize.PageSizeId.A1), 6, 14
    if "a2" in key:
        return QPageSize(QPageSize.PageSizeId.A2), 5, 11
    if "a3" in key:
        return QPageSize(QPageSize.PageSizeId.A3), 4, 10
    if "a5" in key:
        return QPageSize(QPageSize.PageSizeId.A5), 2, 6
    if "a6" in key:
        return QPageSize(QPageSize.PageSizeId.A6), 2, 4
    if "letter" in key:
        return QPageSize(QPageSize.PageSizeId.Letter), 3, 8
    if "50x25" in key:
        return (
            QPageSize(QSizeF(50.0, 25.0), QPageSize.Unit.Millimeter, "Label 50x25mm"),
            1,
            1,
        )
    if "80x40" in key or "thermal" in key:
        return (
            QPageSize(QSizeF(80.0, 40.0), QPageSize.Unit.Millimeter, "Thermal 80x40mm"),
            1,
            1,
        )
    return QPageSize(QPageSize.PageSizeId.A4), 3, 8


def export_barcode_sheet_pdf(
    pdf_path: str,
    items: list[BarcodeLabelItem],
    *,
    columns: int = 3,
    rows_per_page: int | None = None,
    page_size: str = "A4",
    label_width_mm: float | None = None,
    label_height_mm: float | None = None,
    custom_page_width_mm: float | None = None,
    custom_page_height_mm: float | None = None,
) -> None:
    """Write the barcode sticker sheet directly to `pdf_path` using the chosen page & label size."""
    q_size, _, default_rows = resolve_barcode_page_size(
        page_size,
        custom_width_mm=custom_page_width_mm,
        custom_height_mm=custom_page_height_mm,
    )
    effective_rows = rows_per_page if rows_per_page is not None else default_rows
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setPageSize(q_size)
    printer.setOutputFileName(pdf_path)
    render_barcode_sheet(
        printer,
        items,
        columns=columns,
        rows_per_page=max(1, effective_rows),
        label_width_mm=label_width_mm,
        label_height_mm=label_height_mm,
    )
