"""Dialog for per-product barcode quantities, per-product store details, and A4 PDF."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPageSize
from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.services.barcode_pdf_service import (
    BarcodeLabelItem,
    export_barcode_sheet_pdf,
    render_barcode_sheet,
)


class BarcodeSheetDialog(QDialog):
    """Configure per-product sticker quantities & store details and export/preview A4 PDF."""

    def __init__(
        self,
        items: list[BarcodeLabelItem],
        *,
        store_name: str = "Billing Point Textiles",
        store_sub: str = "",
        store_phone: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Generate Barcode Sticker Sheet (A4 PDF)")
        self.resize(900, 520)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            """
            QDialog { background-color: #FFFFFF; color: #0F172A; font-family: "Segoe UI", sans-serif; font-size: 10pt; }
            QLabel { color: #334155; font-weight: 600; }
            QCheckBox { color: #0F172A; font-weight: 600; spacing: 6px; }
            QCheckBox::indicator { width: 16px; height: 16px; border: 1.5px solid #64748B; border-radius: 4px; background-color: #FFFFFF; }
            QCheckBox::indicator:checked { background-color: #2563EB; border-color: #2563EB; }
            QTableWidget { background-color: #FFFFFF; alternate-background-color: #F8FAFC; color: #0F172A; border: 1px solid #E2E8F0; border-radius: 8px; }
            QTableWidget::item { color: #0F172A; }
            QHeaderView::section { background-color: #F8FAFC; color: #475569; font-weight: 700; padding: 8px; border: none; border-bottom: 1px solid #E2E8F0; }
            QComboBox, QSpinBox { background-color: #F8FAFC; color: #0F172A; border: 1px solid #CBD5E1; border-radius: 7px; padding: 5px 8px; }
            QPushButton { background-color: #F1F5F9; color: #1E293B; border: 1px solid #CBD5E1; border-radius: 7px; padding: 8px 14px; font-weight: 600; }
            QPushButton:hover { background-color: #E2E8F0; }
            """
        )
        self.base_items = items
        self.store_name = store_name
        self.store_sub = store_sub
        self.store_phone = store_phone
        self.row_controls: list[tuple[QSpinBox, QCheckBox, QCheckBox, QCheckBox]] = []

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        info = QLabel(
            "Customize label quantity and which store details appear on each product's barcode stickers:"
        )
        layout.addWidget(info)

        self.table = QTableWidget(len(items), 8, self)
        self.table.setHorizontalHeaderLabels(
            [
                "Product",
                "Size / Colour",
                "Barcode",
                "MRP (Rs.)",
                "Label Qty",
                "Store Name",
                "Sub-heading",
                "Mobile #",
            ]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Interactive
        )
        self.table.setAlternatingRowColors(True)

        for row_idx, item in enumerate(items):
            for col_idx, val in enumerate(
                [
                    item.product_name,
                    item.variant_info,
                    item.barcode,
                    f"{item.mrp:.2f}",
                ]
            ):
                cell = QTableWidgetItem(val)
                cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row_idx, col_idx, cell)

            spn = QSpinBox(self)
            spn.setMinimum(1)
            spn.setMaximum(500)
            spn.setValue(max(1, item.copies))
            spn.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            self.table.setCellWidget(row_idx, 4, spn)

            cb_store = self._centered_checkbox(True)
            cb_sub = self._centered_checkbox(False)
            cb_phone = self._centered_checkbox(False)
            self.table.setCellWidget(row_idx, 5, cb_store[0])
            self.table.setCellWidget(row_idx, 6, cb_sub[0])
            self.table.setCellWidget(row_idx, 7, cb_phone[0])
            self.row_controls.append((spn, cb_store[1], cb_sub[1], cb_phone[1]))

        layout.addWidget(self.table)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Layout:"))
        self.cmb_cols = QComboBox(self)
        self.cmb_cols.addItems(
            [
                "3 Columns (24/page - Large Barcode)",
                "4 Columns (32/page)",
                "2 Columns (16/page - Extra Wide)",
            ]
        )
        controls.addWidget(self.cmb_cols)
        controls.addStretch()

        self.btn_preview = QPushButton("Preview Barcode PDF", self)
        self.btn_save_pdf = QPushButton("Generate & Save PDF", self)
        self.btn_close = QPushButton("Close", self)

        self.btn_preview.clicked.connect(self.on_preview_pdf)
        self.btn_save_pdf.clicked.connect(self.on_save_pdf)
        self.btn_close.clicked.connect(self.reject)

        controls.addWidget(self.btn_preview)
        controls.addWidget(self.btn_save_pdf)
        controls.addWidget(self.btn_close)
        layout.addLayout(controls)

    def _centered_checkbox(self, checked: bool) -> tuple[QWidget, QCheckBox]:
        container = QWidget(self)
        hl = QHBoxLayout(container)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cb = QCheckBox(container)
        cb.setChecked(checked)
        hl.addWidget(cb)
        return container, cb

    def _selected_columns(self) -> int:
        text = self.cmb_cols.currentText()
        if text.startswith("2"):
            return 2
        if text.startswith("4"):
            return 4
        return 3

    def _build_items(self) -> list[BarcodeLabelItem]:
        result: list[BarcodeLabelItem] = []
        for item, (spn, cb_store, cb_sub, cb_phone) in zip(
            self.base_items, self.row_controls
        ):
            result.append(
                BarcodeLabelItem(
                    manufacturer=self.store_name
                    if cb_store.isChecked()
                    else item.manufacturer,
                    product_name=item.product_name,
                    variant_info=item.variant_info,
                    sku=item.sku,
                    barcode=item.barcode,
                    mrp=item.mrp,
                    copies=spn.value(),
                    store_sub=self.store_sub if cb_sub.isChecked() else "",
                    store_phone=self.store_phone if cb_phone.isChecked() else "",
                )
            )
        return result

    def on_preview_pdf(self) -> None:
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        items = self._build_items()
        cols = self._selected_columns()

        preview = QPrintPreviewDialog(printer, self)
        preview.setWindowTitle("Barcode Sticker Sheet Preview (A4)")
        preview.paintRequested.connect(
            lambda p: render_barcode_sheet(p, items, columns=cols)
        )
        preview.exec()

    def on_save_pdf(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save Barcode Sticker Sheet PDF",
            "barcode_stickers.pdf",
            "PDF Files (*.pdf)",
        )
        if not path:
            return
        export_barcode_sheet_pdf(
            path, self._build_items(), columns=self._selected_columns()
        )
        QMessageBox.information(
            self, "PDF Generated", f"Barcode sticker sheet saved to:\n{path}"
        )
