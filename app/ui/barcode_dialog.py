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
    QDoubleSpinBox,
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
    BARCODE_LABEL_PRESETS,
    BarcodeLabelItem,
    export_barcode_sheet_pdf,
    render_barcode_sheet,
    resolve_barcode_page_size,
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
        self.setWindowTitle("Generate Barcode Sticker Sheet (PDF)")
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
        controls.addWidget(QLabel("Page Size:"))
        self.cmb_page_size = QComboBox(self)
        self.cmb_page_size.addItems(
            [
                "A4",
                "A3",
                "A2",
                "A1",
                "A0",
                "A5",
                "A6",
                "Letter",
                "Thermal Label (50x25mm)",
                "Thermal Label (80x40mm)",
                "Custom Paper Size (mm)",
            ]
        )
        controls.addWidget(self.cmb_page_size)

        self.lbl_page_w = QLabel("Paper W (mm):")
        self.spn_page_w = QDoubleSpinBox(self)
        self.spn_page_w.setRange(20.0, 1200.0)
        self.spn_page_w.setDecimals(1)
        self.spn_page_w.setValue(100.0)
        self.lbl_page_h = QLabel("Paper H (mm):")
        self.spn_page_h = QDoubleSpinBox(self)
        self.spn_page_h.setRange(20.0, 1500.0)
        self.spn_page_h.setDecimals(1)
        self.spn_page_h.setValue(150.0)
        controls.addWidget(self.lbl_page_w)
        controls.addWidget(self.spn_page_w)
        controls.addWidget(self.lbl_page_h)
        controls.addWidget(self.spn_page_h)

        controls.addWidget(QLabel("Layout:"))
        self.cmb_cols = QComboBox(self)
        self.cmb_page_size.currentTextChanged.connect(self._on_page_size_changed)
        self.spn_page_w.valueChanged.connect(
            lambda _: self._on_page_size_changed(self.cmb_page_size.currentText())
            if "custom" in self.cmb_page_size.currentText().lower()
            else None
        )
        controls.addWidget(self.cmb_cols)
        controls.addStretch()

        size_row = QHBoxLayout()
        size_row.addWidget(QLabel("Barcode Size:"))
        self.cmb_label_size = QComboBox(self)
        self.cmb_label_size.addItems(list(BARCODE_LABEL_PRESETS.keys()) + ["Custom Size (mm)"])
        size_row.addWidget(self.cmb_label_size)

        size_row.addWidget(QLabel("Width (mm):"))
        self.spn_label_w = QDoubleSpinBox(self)
        self.spn_label_w.setRange(15.0, 200.0)
        self.spn_label_w.setDecimals(1)
        self.spn_label_w.setValue(50.0)
        self.spn_label_w.setEnabled(False)
        size_row.addWidget(self.spn_label_w)

        size_row.addWidget(QLabel("Height (mm):"))
        self.spn_label_h = QDoubleSpinBox(self)
        self.spn_label_h.setRange(12.0, 150.0)
        self.spn_label_h.setDecimals(1)
        self.spn_label_h.setValue(25.0)
        self.spn_label_h.setEnabled(False)
        size_row.addWidget(self.spn_label_h)
        size_row.addStretch()

        self.cmb_label_size.currentTextChanged.connect(self._on_label_size_changed)
        self._on_page_size_changed(self.cmb_page_size.currentText())

        self.btn_preview = QPushButton("Preview Barcode PDF", self)
        self.btn_save_pdf = QPushButton("Generate & Save PDF", self)
        self.btn_close = QPushButton("Close", self)

        self.btn_preview.clicked.connect(self.on_preview_pdf)
        self.btn_save_pdf.clicked.connect(self.on_save_pdf)
        self.btn_close.clicked.connect(self.reject)

        controls.addWidget(self.btn_preview)
        controls.addWidget(self.btn_save_pdf)
        controls.addWidget(self.btn_close)
        layout.addLayout(size_row)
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

    def _selected_page_dims(self) -> tuple[float | None, float | None]:
        if "custom" in self.cmb_page_size.currentText().lower():
            return float(self.spn_page_w.value()), float(self.spn_page_h.value())
        return None, None

    def _on_page_size_changed(self, page_size: str) -> None:
        key = (page_size or "A4").lower()
        is_custom_page = "custom" in key
        for w in (self.lbl_page_w, self.spn_page_w, self.lbl_page_h, self.spn_page_h):
            w.setVisible(is_custom_page)
        pw, ph = self._selected_page_dims()
        _, default_cols, default_rows = resolve_barcode_page_size(
            page_size, custom_width_mm=pw, custom_height_mm=ph
        )
        self.cmb_cols.blockSignals(True)
        self.cmb_cols.clear()
        if is_custom_page:
            opts = [
                f"{default_cols} Columns ({default_cols * default_rows}/page - Auto)",
                f"1 Column ({default_rows}/page - Single Column)",
                f"2 Columns ({2 * default_rows}/page)",
                f"3 Columns ({3 * default_rows}/page)",
                f"4 Columns ({4 * default_rows}/page)",
            ]
            seen_cols: set[str] = set()
            for opt in opts:
                c_prefix = opt.split(" ", 1)[0]
                if c_prefix not in seen_cols:
                    seen_cols.add(c_prefix)
                    self.cmb_cols.addItem(opt)
        elif "thermal" in key or "50x25" in key or "80x40" in key:
            self.cmb_cols.addItems(["1 Column (1/label - Thermal)"])
        elif "a0" in key:
            self.cmb_cols.addItems(
                [
                    f"8 Columns ({8 * default_rows}/page - Standard)",
                    f"6 Columns ({6 * default_rows}/page - Large)",
                    f"10 Columns ({10 * default_rows}/page - Compact)",
                ]
            )
        elif "a1" in key:
            self.cmb_cols.addItems(
                [
                    f"6 Columns ({6 * default_rows}/page - Standard)",
                    f"5 Columns ({5 * default_rows}/page - Large)",
                    f"8 Columns ({8 * default_rows}/page - Compact)",
                ]
            )
        elif "a2" in key:
            self.cmb_cols.addItems(
                [
                    f"5 Columns ({5 * default_rows}/page - Standard)",
                    f"4 Columns ({4 * default_rows}/page - Large)",
                    f"6 Columns ({6 * default_rows}/page - Compact)",
                ]
            )
        elif "a3" in key:
            self.cmb_cols.addItems(
                [
                    f"4 Columns ({4 * default_rows}/page - Standard)",
                    f"3 Columns ({3 * default_rows}/page - Large)",
                    f"5 Columns ({5 * default_rows}/page - Compact)",
                ]
            )
        elif "a5" in key or "a6" in key:
            self.cmb_cols.addItems(
                [
                    f"2 Columns ({2 * default_rows}/page - Standard)",
                    f"1 Column ({default_rows}/page - Extra Wide)",
                    f"3 Columns ({3 * default_rows}/page - Compact)",
                ]
            )
        else:
            self.cmb_cols.addItems(
                [
                    "3 Columns (24/page - Large Barcode)",
                    "4 Columns (32/page)",
                    "2 Columns (16/page - Extra Wide)",
                ]
            )
        prefix = str(default_cols)
        for idx in range(self.cmb_cols.count()):
            if self.cmb_cols.itemText(idx).startswith(prefix):
                self.cmb_cols.setCurrentIndex(idx)
                break
        self.cmb_cols.blockSignals(False)

    def _on_label_size_changed(self, preset_name: str) -> None:
        dims = BARCODE_LABEL_PRESETS.get(preset_name)
        is_custom = preset_name == "Custom Size (mm)"
        self.spn_label_w.setEnabled(is_custom)
        self.spn_label_h.setEnabled(is_custom)
        if dims is not None:
            self.spn_label_w.setValue(dims[0])
            self.spn_label_h.setValue(dims[1])

    def _selected_label_dims(self) -> tuple[float | None, float | None]:
        preset = self.cmb_label_size.currentText()
        if preset == "Auto (Fit Page & Columns)":
            return None, None
        return float(self.spn_label_w.value()), float(self.spn_label_h.value())

    def _selected_columns(self) -> int:
        text = self.cmb_cols.currentText().split(" ", 1)[0]
        return int(text) if text.isdigit() else 3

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
        page_size_name = self.cmb_page_size.currentText()
        pw, ph = self._selected_page_dims()
        q_size, _, default_rows = resolve_barcode_page_size(
            page_size_name, custom_width_mm=pw, custom_height_mm=ph
        )
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPageSize(q_size)
        items = self._build_items()
        cols = self._selected_columns()
        lw, lh = self._selected_label_dims()

        preview = QPrintPreviewDialog(printer, self)
        preview.setWindowTitle(f"Barcode Sticker Sheet Preview ({page_size_name})")
        preview.paintRequested.connect(
            lambda p: render_barcode_sheet(
                p,
                items,
                columns=cols,
                rows_per_page=default_rows,
                label_width_mm=lw,
                label_height_mm=lh,
            )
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
        lw, lh = self._selected_label_dims()
        pw, ph = self._selected_page_dims()
        export_barcode_sheet_pdf(
            path,
            self._build_items(),
            columns=self._selected_columns(),
            page_size=self.cmb_page_size.currentText(),
            label_width_mm=lw,
            label_height_mm=lh,
            custom_page_width_mm=pw,
            custom_page_height_mm=ph,
        )
        QMessageBox.information(
            self, "PDF Generated", f"Barcode sticker sheet saved to:\n{path}"
        )
