"""Reusable Export Dialog with column, date-range, numeric, and CSV/Excel filters."""

from __future__ import annotations

import csv
import re
from datetime import date
from pathlib import Path

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
)

DATE_PATTERN = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
NUM_PATTERN = re.compile(r"[-+]?\d+(?:\.\d+)?")


class ExportTableDialog(QDialog):
    """Filter any QTableWidget by column, date range, or value range and export."""

    def __init__(
        self,
        table: QTableWidget,
        title: str,
        *,
        skip_columns: set[int] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.table = table
        self.export_title = title
        self.skip_columns = skip_columns or set()
        self.setWindowTitle(f"Export {title}")
        self.resize(600, 410)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            """
            QDialog { background-color: #FFFFFF; color: #0F172A; font-family: "Segoe UI", sans-serif; font-size: 10pt; }
            QLabel { color: #334155; font-weight: 600; }
            QCheckBox { color: #0F172A; font-weight: 600; spacing: 8px; }
            QCheckBox::indicator { width: 16px; height: 16px; border: 1.5px solid #64748B; border-radius: 4px; background-color: #FFFFFF; }
            QCheckBox::indicator:checked { background-color: #2563EB; border-color: #2563EB; }
            QLineEdit, QComboBox, QDateEdit { background-color: #F8FAFC; color: #0F172A; border: 1px solid #CBD5E1; border-radius: 7px; padding: 6px 10px; min-height: 22px; }
            QLineEdit:focus, QComboBox:focus, QDateEdit:focus { border: 1.5px solid #2563EB; background-color: #FFFFFF; }
            QComboBox QAbstractItemView { background-color: #FFFFFF; color: #0F172A; selection-background-color: #DBEAFE; selection-color: #1E3A8A; }
            QPushButton { background-color: #F1F5F9; color: #1E293B; border: 1px solid #CBD5E1; border-radius: 7px; padding: 8px 16px; font-weight: 600; }
            QPushButton:hover { background-color: #E2E8F0; }
            """
        )

        self.all_cols = [
            c for c in range(self.table.columnCount()) if c not in self.skip_columns
        ]
        self.all_headers = [
            self.table.horizontalHeaderItem(c).text()
            if self.table.horizontalHeaderItem(c)
            else f"Col {c + 1}"
            for c in self.all_cols
        ]
        self.date_col_idx = next(
            (
                i
                for i, h in enumerate(self.all_headers)
                if "date" in h.lower() or "time" in h.lower()
            ),
            None,
        )

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(QLabel(f"<b>Export: {title}</b>"))

        grid = QGridLayout()
        grid.setSpacing(8)

        # 1. Column selector + text/ID/action/status match
        grid.addWidget(QLabel("Filter Column:"), 0, 0)
        self.cmb_filter_col = QComboBox(self)
        self.cmb_filter_col.addItem("All Columns", -1)
        for idx, hdr in enumerate(self.all_headers):
            self.cmb_filter_col.addItem(hdr, idx)
        self.cmb_filter_col.currentIndexChanged.connect(self._update_match_count)
        grid.addWidget(self.cmb_filter_col, 0, 1)

        self.txt_filter = QLineEdit(self)
        self.txt_filter.setPlaceholderText("Value (e.g. ID, Action, Status, Name)...")
        self.txt_filter.textChanged.connect(self._update_match_count)
        grid.addWidget(self.txt_filter, 0, 2, 1, 2)

        # 2. Numeric Min / Max (for Stock, ID, Amount, Total)
        grid.addWidget(QLabel("Numeric Range:"), 1, 0)
        self.txt_min = QLineEdit(self)
        self.txt_min.setPlaceholderText("Min (e.g. 0)")
        self.txt_min.textChanged.connect(self._update_match_count)
        grid.addWidget(self.txt_min, 1, 1)

        self.txt_max = QLineEdit(self)
        self.txt_max.setPlaceholderText("Max (e.g. 500)")
        self.txt_max.textChanged.connect(self._update_match_count)
        grid.addWidget(self.txt_max, 1, 2)
        grid.addWidget(QLabel("(applies to selected column)"), 1, 3)

        # 3. Date Range filter
        self.chk_date_range = QCheckBox("Date Range:", self)
        self.chk_date_range.setEnabled(self.date_col_idx is not None)
        self.chk_date_range.toggled.connect(self._update_match_count)
        grid.addWidget(self.chk_date_range, 2, 0)

        self.date_from = QDateEdit(self)
        self.date_from.setCalendarPopup(True)
        self.date_from.setDate(QDate.currentDate().addDays(-30))
        self.date_from.setEnabled(self.date_col_idx is not None)
        self.date_from.dateChanged.connect(self._update_match_count)
        grid.addWidget(self.date_from, 2, 1)

        self.date_to = QDateEdit(self)
        self.date_to.setCalendarPopup(True)
        self.date_to.setDate(QDate.currentDate())
        self.date_to.setEnabled(self.date_col_idx is not None)
        self.date_to.dateChanged.connect(self._update_match_count)
        grid.addWidget(self.date_to, 2, 2)

        # 4. Format selector
        grid.addWidget(QLabel("Export Format:"), 3, 0)
        self.cmb_format = QComboBox(self)
        self.cmb_format.addItems(["Excel Workbook (*.xlsx)", "CSV File (*.csv)"])
        grid.addWidget(self.cmb_format, 3, 1, 1, 2)

        layout.addLayout(grid)

        # 5. Selectable columns to export
        layout.addWidget(QLabel("<b>Columns to Include:</b>"))
        col_grid = QGridLayout()
        self.col_checks: list[QCheckBox] = []
        for idx, hdr in enumerate(self.all_headers):
            cb = QCheckBox(hdr, self)
            cb.setChecked(True)
            cb.toggled.connect(self._update_match_count)
            col_grid.addWidget(cb, idx // 4, idx % 4)
            self.col_checks.append(cb)
        layout.addLayout(col_grid)

        self.lbl_count = QLabel(self)
        self.lbl_count.setStyleSheet("color: #2563EB; font-weight: 600;")
        layout.addWidget(self.lbl_count)

        btns = QHBoxLayout()
        btns.addStretch()
        self.btn_export = QPushButton("Export File", self)
        self.btn_export.setStyleSheet(
            "background-color: #2563EB; color: #FFFFFF; border: none; padding: 8px 16px; border-radius: 7px; font-weight: 600;"
        )
        self.btn_cancel = QPushButton("Cancel", self)
        self.btn_export.clicked.connect(self.on_export)
        self.btn_cancel.clicked.connect(self.reject)
        btns.addWidget(self.btn_export)
        btns.addWidget(self.btn_cancel)
        layout.addLayout(btns)

        self._update_match_count()

    def _row_cell_text(self, row: int, table_col: int) -> str:
        item = self.table.item(row, table_col)
        if item:
            return item.text()
        widget = self.table.cellWidget(row, table_col)
        if widget and hasattr(widget, "value"):
            return str(widget.value())
        return ""

    def _collect_rows(self) -> tuple[list[str], list[list[str]]]:
        selected_indices = [
            i for i, cb in enumerate(self.col_checks) if cb.isChecked()
        ]
        if not selected_indices:
            return [], []

        headers = [self.all_headers[i] for i in selected_indices]
        filter_col_pos = self.cmb_filter_col.currentData()
        q = self.txt_filter.text().strip().lower()

        min_val = float(self.txt_min.text()) if self.txt_min.text().strip() else None
        max_val = float(self.txt_max.text()) if self.txt_max.text().strip() else None

        use_dates = self.chk_date_range.isChecked() and self.date_col_idx is not None
        qf = self.date_from.date()
        qt = self.date_to.date()
        d_from = date(qf.year(), qf.month(), qf.day())
        d_to = date(qt.year(), qt.month(), qt.day())

        rows: list[list[str]] = []
        for r in range(self.table.rowCount()):
            full_row = [self._row_cell_text(r, c) for c in self.all_cols]

            if q:
                target = (
                    full_row[filter_col_pos].lower()
                    if isinstance(filter_col_pos, int) and filter_col_pos >= 0
                    else " ".join(full_row).lower()
                )
                if q not in target:
                    continue

            if (min_val is not None or max_val is not None) and isinstance(
                filter_col_pos, int
            ) and filter_col_pos >= 0:
                m = NUM_PATTERN.search(full_row[filter_col_pos].replace(",", ""))
                if not m:
                    continue
                num = float(m.group(0))
                if min_val is not None and num < min_val:
                    continue
                if max_val is not None and num > max_val:
                    continue

            if use_dates and self.date_col_idx is not None:
                m = DATE_PATTERN.search(full_row[self.date_col_idx])
                if not m:
                    continue
                row_date = date.fromisoformat(m.group(1))
                if not (d_from <= row_date <= d_to):
                    continue

            rows.append([full_row[i] for i in selected_indices])
        return headers, rows

    def _update_match_count(self) -> None:
        try:
            _, rows = self._collect_rows()
            total = self.table.rowCount()
            self.lbl_count.setText(f"Ready to export {len(rows)} of {total} rows")
        except ValueError:
            self.lbl_count.setText("Enter valid numeric Min/Max values")

    def on_export(self) -> None:
        headers, rows = self._collect_rows()
        if not headers:
            QMessageBox.information(
                self, "No Columns", "Select at least one column to export."
            )
            return
        if not rows:
            QMessageBox.information(
                self, "No Rows", "No rows match the current filter."
            )
            return

        is_csv = "CSV" in self.cmb_format.currentText()
        slug = self.export_title.lower().replace(" ", "_").replace("&", "and")
        default_name = f"{slug}.csv" if is_csv else f"{slug}.xlsx"
        file_filter = "CSV File (*.csv)" if is_csv else "Excel Workbook (*.xlsx)"

        path, _ = QFileDialog.getSaveFileName(
            self, f"Save {self.export_title}", default_name, file_filter
        )
        if not path:
            return

        if is_csv or path.lower().endswith(".csv"):
            with Path(path).open("w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(headers)
                writer.writerows(rows)
        else:
            from openpyxl import Workbook
            from openpyxl.styles import Font

            wb = Workbook()
            ws = wb.active
            ws.title = self.export_title[:31]
            ws.append(headers)
            for cell in ws[1]:
                cell.font = Font(bold=True)
            for row_vals in rows:
                ws.append(row_vals)
            wb.save(path)

        QMessageBox.information(
            self,
            "Export Complete",
            f"Exported {len(rows)} rows to:\n{path}",
        )
        self.accept()
