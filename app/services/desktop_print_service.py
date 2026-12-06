"""Shared desktop printer discovery and direct QPrinter printing helpers."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QFont, QPageLayout, QPageSize, QTextDocument
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
from PySide6.QtWidgets import QApplication


def list_installed_printers() -> list[str]:
    """Return available system printer names on the desktop computer."""
    try:
        return list(QPrinterInfo.availablePrinterNames())
    except Exception:
        return []


def get_system_default_printer() -> str:
    """Return the OS default printer name if configured."""
    try:
        return QPrinterInfo.defaultPrinterName() or ""
    except Exception:
        return ""


def thermal_font_size(paper_size: str) -> int:
    """Return an appropriate Consolas font size in points for the configured paper width."""
    if "2-inch" in paper_size or "58mm" in paper_size:
        return 6
    if "3-inch" in paper_size or "80mm" in paper_size or "A6" in paper_size:
        return 7
    return 8


def build_printer(
    *,
    paper_size: str,
    copies: int = 1,
    printer_name: str | None = None,
) -> QPrinter:
    """Configure a QPrinter instance with page size, margins, copies, and target printer."""
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    if printer_name and printer_name.strip():
        printer.setPrinterName(printer_name.strip())
    printer.setCopyCount(max(1, int(copies)))
    if "A3" in paper_size:
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A3))
        printer.setPageMargins(QMarginsF(12, 12, 12, 12), QPageLayout.Unit.Millimeter)
    elif "A4" in paper_size:
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        printer.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter)
    elif "A5" in paper_size:
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A5))
        printer.setPageMargins(QMarginsF(7, 7, 7, 7), QPageLayout.Unit.Millimeter)
    elif "A6" in paper_size:
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A6))
        printer.setPageMargins(QMarginsF(3, 3, 3, 3), QPageLayout.Unit.Millimeter)
    elif "3-inch" in paper_size:
        printer.setPageSize(QPageSize(QSizeF(80, 297), QPageSize.Unit.Millimeter))
        printer.setPageMargins(QMarginsF(3, 3, 3, 3), QPageLayout.Unit.Millimeter)
    else:
        printer.setPageSize(QPageSize(QSizeF(58, 297), QPageSize.Unit.Millimeter))
        printer.setPageMargins(QMarginsF(2, 3, 2, 3), QPageLayout.Unit.Millimeter)
    return printer


def print_document_direct(
    *,
    html_content: str = "",
    text_content: str = "",
    paper_size: str = "A4 Standard",
    copies: int = 1,
    printer_name: str | None = None,
) -> str:
    """Print HTML or thermal text directly to the configured desktop printer."""
    app = QApplication.instance()
    created_app = False
    if app is None:
        app = QApplication(["billing-point-print"])
        created_app = True

    printer = build_printer(
        paper_size=paper_size, copies=copies, printer_name=printer_name
    )
    resolved_name = printer.printerName() or get_system_default_printer() or "Default Printer"

    doc = QTextDocument()
    if "A6" in paper_size or "2-inch" in paper_size:
        doc.setDocumentMargin(1)
    doc.setPageSize(printer.pageRect(QPrinter.Unit.Point).size())
    if html_content:
        doc.setHtml(html_content)
    else:
        doc.setDefaultFont(QFont("Consolas", thermal_font_size(paper_size)))
        doc.setPlainText(text_content)
    doc.print_(printer)

    if created_app:
        app.processEvents()
    return resolved_name


def print_via_subprocess(
    *,
    html_content: str = "",
    text_content: str = "",
    paper_size: str = "A4 Standard",
    copies: int = 1,
    printer_name: str | None = None,
) -> str:
    """Run direct printing in a short-lived subprocess (thread-safe for FastAPI)."""
    payload = json.dumps(
        {
            "html_content": html_content,
            "text_content": text_content,
            "paper_size": paper_size,
            "copies": copies,
            "printer_name": printer_name or "",
        }
    )
    root_dir = str(Path(__file__).resolve().parents[2])
    proc = subprocess.run(
        [sys.executable, "-m", "app.services.desktop_print_service"],
        input=payload,
        text=True,
        capture_output=True,
        cwd=root_dir,
        timeout=30,
    )
    if proc.returncode != 0:
        err = proc.stderr.strip() or proc.stdout.strip() or "Desktop printer error"
        raise RuntimeError(err)
    return proc.stdout.strip() or (printer_name or get_system_default_printer() or "Default Printer")


if __name__ == "__main__":
    raw = sys.stdin.read()
    data = json.loads(raw)
    used = print_document_direct(
        html_content=data.get("html_content", ""),
        text_content=data.get("text_content", ""),
        paper_size=data.get("paper_size", "A4 Standard"),
        copies=int(data.get("copies", 1)),
        printer_name=data.get("printer_name") or None,
    )
    print(used)
