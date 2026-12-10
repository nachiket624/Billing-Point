"""MainWindow controller loading ui/main_window.ui via QUiLoader."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from PySide6.QtCharts import (
    QAreaSeries,
    QBarCategoryAxis,
    QBarSeries,
    QBarSet,
    QChart,
    QChartView,
    QPieSeries,
    QScatterSeries,
    QSplineSeries,
    QValueAxis,
)
from PySide6.QtCore import QDate, QEvent, QFile, QIODevice, QMargins, QObject, QRectF, QSettings, QSize, QSizeF, QStringListModel, QTime, QTimer, Qt
from PySide6.QtGui import QBrush, QColor, QCursor, QFont, QGuiApplication, QIcon, QKeySequence, QLinearGradient, QPageSize, QPainter, QPen, QPixmap, QShortcut, QTextDocument
from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter
from PySide6.QtUiTools import QUiLoader
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QCompleter,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from sqlalchemy import func, select
from app.config import (
    ROOT_DIR,
    build_database_url,
    get_db_config,
    get_logging_backup_config,
    save_db_config_to_env,
    save_logging_backup_config_to_env,
    settings,
)
from app.services.system_service import (
    backup_database_now,
    configure_system_logging,
    configure_web_logging,
    restore_database_backup,
    run_scheduled_backup_if_due,
)
from app.database import init_db, reconfigure_database, session_scope, test_db_connection
from app.i18n import TRANSLATIONS
from app.models import DocumentChangeLog
from app.services.barcode_pdf_service import BarcodeLabelItem
from app.services.desktop_print_service import (
    build_printer,
    list_installed_printers,
    print_document_direct,
    thermal_font_size,
)
from app.services.billing_service import (
    BillingService,
    PosLineInput,
    PurchaseLineInput,
    ReturnLineInput,
    calculate_pos_totals,
)
from app.services.change_tracker import sync_context_document
from app.services.receipt_service import (
    build_draft_invoice,
    format_barcode_label,
    format_html_invoice,
    format_return_bill_html,
    format_thermal_receipt,
    format_whatsapp_share,
)
from app.services.reports_service import ReportsService
from app.ui.barcode_dialog import BarcodeSheetDialog
from app.ui.export_dialog import ExportTableDialog


class _ResizeWatcher(QObject):
    """Auto-collapse sidebar and reflow dashboard cards on narrow windows."""

    def __init__(self, controller: BillingMainWindow) -> None:
        super().__init__(controller.window)
        self.controller = controller

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Resize:
            w = self.controller.window.width()
            if not self.controller.sidebar_manual:
                should_collapse = w < 1050
                if should_collapse != self.controller.sidebar_collapsed:
                    self.controller.set_sidebar_collapsed(should_collapse)
            self.controller._reflow_responsive_layouts(w)
        return False


class BillingMainWindow:
    """Controller wrapping the Qt Designer MainWindow UI."""

    NAV_ITEMS = [
        ("Dashboard", "DB"),
        ("Fast Billing (POS)", "POS"),
        ("Products & Stock", "INV"),
        ("Purchases", "PUR"),
        ("Returns & Exchange", "RET"),
        ("Customers & Udhaar", "CUS"),
        ("Reports & GST", "REP"),
        ("Change Tracking", "LOG"),
        ("Store Settings", "SET"),
    ]

    def __init__(self, current_user: dict | None = None) -> None:
        init_db()
        self.current_user = current_user or {
            "username": "admin",
            "full_name": "Store Admin",
            "role": "ADMIN",
        }
        self._logout_requested = False
        ui_path = ROOT_DIR / "ui" / "main_window.ui"
        ui_file = QFile(str(ui_path))
        if not ui_file.open(QIODevice.OpenModeFlag.ReadOnly):
            raise RuntimeError(f"Cannot open UI file: {ui_path}")
        loader = QUiLoader()
        self.window: QMainWindow = loader.load(ui_file)  # type: ignore[assignment]
        ui_file.close()

        self.cart_lines: list[PosLineInput] = []
        self.return_cart_lines: list[ReturnLineInput] = []
        self.return_multi_mode: bool = False
        self._processing_return: bool = False
        self.last_invoice_id: int | None = None
        self.editing_invoice_id: int | None = None
        self.editing_variant_id: int | None = None
        self.current_grand_total: Decimal = Decimal("0.00")
        self.current_chart_data: dict[str, Decimal] = {}
        self.pos_suggestion_map: dict[str, int] = {}
        self._pos_completer_triggered = False
        self.pos_completer_model = QStringListModel(self.window)
        self.pos_completer = QCompleter(self.pos_completer_model, self.window)
        self.pos_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.pos_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.pos_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.window.txtPosSearch.setCompleter(self.pos_completer)
        self.brand_completer_model = QStringListModel(self.window)
        self.brand_completer = QCompleter(self.brand_completer_model, self.window)
        self.brand_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.brand_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.brand_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.window.txtInvBrand.setCompleter(self.brand_completer)

        self.cust_suggestion_map: dict[str, int] = {}
        self.selected_udhaar_customer_id: int | None = None
        self.editing_customer_id: int | None = None
        self.cust_completer_model = QStringListModel(self.window)
        self.cust_completer = QCompleter(self.cust_completer_model, self.window)
        self.cust_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.cust_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.cust_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.window.txtCustSettleSearch.setCompleter(self.cust_completer)
        self.window.txtCustTableSearch.setCompleter(self.cust_completer)

        self.udhaar_hist_completer_model = QStringListModel(self.window)
        self.udhaar_hist_completer = QCompleter(
            self.udhaar_hist_completer_model, self.window
        )
        self.udhaar_hist_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.udhaar_hist_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.udhaar_hist_completer.setCompletionMode(
            QCompleter.CompletionMode.PopupCompletion
        )
        self.window.txtUdhaarHistSearch.setCompleter(self.udhaar_hist_completer)

        self.sidebar_collapsed = False
        self.sidebar_manual = False
        self.dash_chart_view = QChartView()
        self.dash_chart_view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.dash_chart_view.setBackgroundBrush(QBrush(QColor("#FFFFFF")))
        self.dash_chart_view.setStyleSheet("background: #FFFFFF; border: none;")
        self.window.verticalLayout_dChart.addWidget(self.dash_chart_view)
        self.rep_chart_view = QChartView()
        self.rep_chart_view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.rep_chart_view.setBackgroundBrush(QBrush(QColor("#FFFFFF")))
        self.rep_chart_view.setStyleSheet("background: #FFFFFF; border: none;")
        self.window.verticalLayout_repChart.addWidget(self.rep_chart_view)
        self._apply_modern_theme()
        self._configure_tables()
        self._configure_inputs()
        self._configure_tooltips()
        self._connect_signals()
        self._resize_watcher = _ResizeWatcher(self)
        self.window.installEventFilter(self._resize_watcher)
        self._init_nav_icons()
        self._make_pages_responsive()
        self.set_sidebar_collapsed(False)
        saved_lang = str(QSettings("BillingPoint", "BillingPoint").value("language", "en"))
        self.current_lang = "mr" if saved_lang == "mr" else "en"
        if self.current_lang == "mr":
            self.window.cmbLanguage.setCurrentIndex(1)
            self.on_language_changed(1)
        saved_scale = float(QSettings("BillingPoint", "BillingPoint").value("ui_scale", 1.0))
        self.ui_scale = saved_scale if saved_scale in self.UI_SCALES else 1.0
        self.window.cmbUiScale.blockSignals(True)
        self.window.cmbUiScale.setCurrentIndex(self.UI_SCALES.index(self.ui_scale))
        self.window.cmbUiScale.blockSignals(False)
        self.apply_ui_scale(self.ui_scale)
        self._install_scale_shortcuts()
        self.set_pos_segment("new")
        self.on_toggle_pos_manual_cust(False)
        self._clear_customer_form()
        self._clear_variant_form()
        self.set_customer_segment("add")
        self.set_settings_tab("store")
        self.set_purchase_segment("new")
        self.set_return_segment("single")
        self.window.dateUdhaarPay.setDate(QDate.currentDate())
        self.window.dateSupPay.setDate(QDate.currentDate())
        self._last_seen_change_id: int = 0
        self.refresh_all()
        self._sync_timer = QTimer(self.window)
        self._sync_timer.timeout.connect(self._poll_remote_changes)
        self._sync_timer.start(4000)
        configure_system_logging()
        self._backup_timer = QTimer(self.window)
        self._backup_timer.timeout.connect(self._check_scheduled_backup)
        self._backup_timer.start(60000)

    def _check_scheduled_backup(self) -> None:
        try:
            res = run_scheduled_backup_if_due()
            if res is not None:
                self.refresh_store_settings()
        except Exception as exc:
            configure_system_logging().exception("Scheduled backup failed: %s", exc)

    def _poll_remote_changes(self) -> None:
        try:
            with session_scope() as session:
                latest_id = session.scalar(select(func.max(DocumentChangeLog.id))) or 0
            if latest_id > self._last_seen_change_id:
                self._last_seen_change_id = latest_id
                self.refresh_all()
        except Exception:
            pass

    def _apply_modern_theme(self) -> None:
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setStyle("Fusion")
            pal = app.palette()
            pal.setColor(pal.ColorRole.Window, QColor("#F1F5F9"))
            pal.setColor(pal.ColorRole.WindowText, QColor("#0F172A"))
            pal.setColor(pal.ColorRole.Base, QColor("#FFFFFF"))
            pal.setColor(pal.ColorRole.AlternateBase, QColor("#F8FAFC"))
            pal.setColor(pal.ColorRole.Text, QColor("#0F172A"))
            pal.setColor(pal.ColorRole.Button, QColor("#F1F5F9"))
            pal.setColor(pal.ColorRole.ButtonText, QColor("#0F172A"))
            app.setPalette(pal)
        qss_path = Path(__file__).resolve().parent / "styles.qss"
        if qss_path.exists():
            chevron_url = (
                Path(__file__).resolve().parent / "chevron-down.svg"
            ).as_posix()
            qss = qss_path.read_text(encoding="utf-8").replace(
                "__CHEVRON_DOWN__", chevron_url
            )
            if isinstance(app, QApplication):
                app.setStyleSheet(qss)
            else:
                self.window.setStyleSheet(qss)

    def _configure_tables(self) -> None:
        table_titles = [
            (self.window.tblDashRecentInvoices, "Recent Invoices"),
            (self.window.tblDashLowStock, "Low Stock Variants"),
            (self.window.tblDashRecentChanges, "Recent Changes"),
            (self.window.tblDashUdhaarReminders, "Udhaar Payment Reminders"),
            (self.window.tblDashSupplierReminders, "Purchase / Supplier Payment Reminders"),
            (self.window.tblPosCart, "POS Cart"),
            (self.window.tblVariants, "Products & Stock"),
            (self.window.tblPurchases, "Purchases"),
            (self.window.tblSupplierPayments, "Wholesaler Settlements"),
            (self.window.tblReturns, "Returns & Exchanges"),
            (self.window.tblCustomers, "Customers"),
            (self.window.tblUdhaarHistory, "Udhaar Settlement History"),
            (self.window.tblRepProductProfit, "Product Revenue & Profit"),
            (self.window.tblRepPeriodProfit, "Day / Week / Month Profit"),
            (self.window.tblChangeLogs, "Change Tracking Log"),
        ]
        for tbl, title in table_titles:
            tbl.setAlternatingRowColors(True)
            tbl.setShowGrid(False)
            tbl.verticalHeader().setVisible(False)
            tbl.verticalHeader().setDefaultSectionSize(36)
            tbl.horizontalHeader().setStretchLastSection(True)
            tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            if tbl is not self.window.tblPosCart:
                tbl.setSortingEnabled(True)
                tbl.horizontalHeader().setSortIndicatorShown(True)
            parent_widget = tbl.parentWidget()
            if parent_widget and isinstance(parent_widget.layout(), QVBoxLayout):
                vlay: QVBoxLayout = parent_widget.layout()  # type: ignore[assignment]
                idx = vlay.indexOf(tbl)
                if idx >= 0:
                    bar = QHBoxLayout()
                    bar.setContentsMargins(0, 0, 0, 2)
                    bar.addStretch()
                    btn_max = QPushButton("⤢")
                    btn_max.setFixedSize(28, 26)
                    btn_max.setToolTip(
                        f"Maximize {title}: open full-screen table with live search & export"
                    )
                    btn_max.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_max.setStyleSheet(
                        "QPushButton { padding: 0px; font-size: 11pt; font-weight: 700; "
                        "background: #F1F5F9; color: #1E293B; border: 1px solid #CBD5E1; border-radius: 5px; }"
                        "QPushButton:hover { background: #2563EB; color: #FFFFFF; border-color: #2563EB; }"
                    )
                    btn_max.clicked.connect(
                        lambda _=False, t=tbl, ttl=title: self.open_maximized_table_dialog(t, ttl)
                    )
                    bar.addWidget(btn_max)
                    vlay.insertLayout(idx, bar)

    def open_maximized_table_dialog(
        self, source_table: QTableWidget, title: str
    ) -> None:
        dlg = QDialog(self.window)
        dlg.setWindowTitle(f"{title} — Maximized View")
        dlg.setWindowFlags(
            dlg.windowFlags()
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        dlg.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        dlg.resize(1200, 740)

        root = QVBoxLayout(dlg)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        top = QHBoxLayout()
        lbl = QLabel(title)
        lbl.setStyleSheet("font-size: 13pt; font-weight: 700; color: #0F172A;")
        search = QLineEdit()
        search.setPlaceholderText("🔍 Filter rows in this table...")
        search.setClearButtonEnabled(True)
        btn_exp = QPushButton("Export (CSV/Excel)")
        btn_exp.clicked.connect(lambda: self.open_export_dialog(source_table, title))
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(dlg.close)
        top.addWidget(lbl)
        top.addStretch()
        top.addWidget(search, 1)
        top.addWidget(btn_exp)
        top.addWidget(btn_close)
        root.addLayout(top)

        cloned = QTableWidget(dlg)
        cols = source_table.columnCount()
        rows = source_table.rowCount()
        cloned.setColumnCount(cols)
        cloned.setRowCount(rows)
        headers = [
            source_table.horizontalHeaderItem(c).text()
            if source_table.horizontalHeaderItem(c)
            else f"Col {c + 1}"
            for c in range(cols)
        ]
        cloned.setHorizontalHeaderLabels(headers)
        for r in range(rows):
            for c in range(cols):
                src_item = source_table.item(r, c)
                txt = src_item.text() if src_item else ""
                cloned.setItem(r, c, QTableWidgetItem(txt))
        cloned.setAlternatingRowColors(True)
        cloned.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        cloned.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        cloned.verticalHeader().setVisible(False)
        cloned.verticalHeader().setDefaultSectionSize(34)
        cloned.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        cloned.horizontalHeader().setStretchLastSection(True)
        cloned.setSortingEnabled(True)
        cloned.resizeColumnsToContents()
        root.addWidget(cloned)

        def _filter_rows(query: str) -> None:
            q = query.strip().lower()
            for r in range(cloned.rowCount()):
                if not q:
                    cloned.setRowHidden(r, False)
                    continue
                matched = any(
                    q in (cloned.item(r, c).text().lower() if cloned.item(r, c) else "")
                    for c in range(cloned.columnCount())
                )
                cloned.setRowHidden(r, not matched)

        search.textChanged.connect(_filter_rows)
        dlg.showMaximized()
        dlg.exec()

    def _configure_inputs(self) -> None:
        for spn in self.window.findChildren(QDoubleSpinBox):
            spn.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        for spn in self.window.findChildren(QSpinBox):
            spn.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)

    def _configure_tooltips(self) -> None:
        w = self.window
        tips = {
            w.btnToggleSidebar: "Collapse or expand the left navigation sidebar",
            w.btnDashNewBill: "Start a new POS bill for a customer",
            w.btnDashAddProduct: "Jump to Inventory to add a new product or variant",
            w.btnDashNewPurchase: "Record a new wholesaler purchase entry",
            w.cmbDashChartFilter: "Switch dashboard chart view (Sales, Profit, Top Products, Categories, Brands, Payment Modes)",
            w.btnDashExportChart: "Export the currently displayed chart data to CSV or Excel",
            w.btnPosAddItem: "Add the selected product/variant to the current bill cart",
            w.btnPosRemoveItem: "Remove the selected item from the cart",
            w.btnPosLoadEdit: "Load an existing historical invoice to edit its items or payments",
            w.btnPosAdvancedPrint: "Show or hide per-bill credit/udhaar history print options for this customer",
            w.chkPosShowUdhaarHistory: "Include this customer's pending udhaar and recent transactions on the printed bill",
            w.spnPosUdhaarHistoryLimit: "Number of recent transactions (Purchases, Returns & Payments) to print on this bill",
            w.btnPosCheckout: "Save the bill, update stock & udhaar balance, and record audit log",
            w.btnPosThermal: "Open print preview for the last saved/loaded bill",
            w.btnPosPrintDirect: "Print the last saved/loaded bill directly to the configured Default Printer",
            w.btnPosClear: "Clear the current POS cart and reset payment fields",
            w.btnAddVariant: "Add a new product and variant with barcode, cost price, selling price, and stock",
            w.btnUpdateStock: "Update stock quantity for the selected product variant",
            w.btnGenBarcode: "Generate an A4 printable barcode sticker sheet with per-item store details",
            w.btnPrintLabel: "Print barcode label for the selected product(s)",
            w.btnExportBarcodes: "Export selected product barcodes to Excel",
            w.btnSegRetSingle: "Return or exchange a single item from an invoice",
            w.btnSegRetMulti: "Return and/or exchange multiple items simultaneously in one transaction",
            w.btnPrintReturnBill: "Print the Return & Exchange Credit Note / Bill",
            w.btnRefreshReports: "Recalculate all KPIs, charts, product profit, and GST reports",
            w.chkSetGstEnabled: "Enable or disable GST on all bills (uncheck for small stores without GSTIN)",
            w.chkSetStoreCreditEnabled: "When checked, return/exchange refunds are saved as customer Store Credit; when unchecked (default), a full direct refund is given",
            w.chkSetUdhaarReminderEnabled: "Enable or disable Udhaar payment reminders on the Dashboard",
            w.spnSetUdhaarReminderDays: "Default number of days between Udhaar payment reminders",
            w.spnSetUdhaarReminderMinAmt: "Minimum pending Udhaar balance required to trigger a reminder",
            w.cmbSetDefaultPrinter: "Select the default Windows printer used by both Desktop and Web Print buttons",
            w.chkSetShowUdhaarHistory: "Default setting: print customer credit/udhaar history on invoices",
            w.spnSetUdhaarHistoryLimit: "Default number of recent transactions shown on customer invoices",
            w.btnPreviewInvoice: "Save settings and preview an invoice with the current layout",
            w.btnSaveSettings: "Save all store profile, printer, GST, and invoice history settings",
        }
        for widget, text in tips.items():
            widget.setToolTip(text)

    def on_language_changed(self, idx: int) -> None:
        from PySide6.QtCore import QSettings

        lang = "mr" if idx == 1 else "en"
        self.current_lang = lang
        QSettings("BillingPoint", "BillingPoint").setValue("language", lang)
        app_inst = QApplication.instance()
        if isinstance(app_inst, QApplication):
            from PySide6.QtGui import QFont

            app_inst.setFont(QFont("Nirmala UI" if lang == "mr" else "Segoe UI", 10))
        tr = TRANSLATIONS[lang]
        w = self.window
        nav_keys = [
            "nav_dashboard",
            "nav_pos",
            "nav_inventory",
            "nav_purchases",
            "nav_returns",
            "nav_customers",
            "nav_reports",
            "nav_changes",
            "nav_settings",
        ]
        for row_idx, key in enumerate(nav_keys):
            item = w.navList.item(row_idx)
            if item and not self.sidebar_collapsed:
                item.setText(tr[key])

        page_title_keys = [
            "page_dashboard",
            "page_pos",
            "page_inventory",
            "page_purchases",
            "page_returns",
            "page_customers",
            "page_reports",
            "page_changes",
            "page_settings",
        ]
        for p_idx, p_key in enumerate(page_title_keys):
            page_w = w.stackedPages.widget(p_idx)
            if page_w:
                lbl = page_w.findChild(QLabel, "lblPageTitle")
                if lbl and p_key in tr:
                    lbl.setText(tr[p_key])

        dash_kpi_keys = ["kpi_sales", "kpi_cash", "kpi_udhaar", "kpi_low_stock"]
        for lbl, key in zip(w.pageDashboard.findChildren(QLabel, "lblKpiTitle"), dash_kpi_keys):
            lbl.setText(tr[key])
        rep_kpi_keys = ["kpi_sales", "kpi_cash", "kpi_profit", "kpi_gst"]
        for lbl, key in zip(w.pageReports.findChildren(QLabel, "lblKpiTitle"), rep_kpi_keys):
            lbl.setText(tr[key])

        widget_map = {
            w.btnDashNewBill: "btn_new_bill",
            w.btnDashAddProduct: "btn_add_product",
            w.btnDashNewPurchase: "btn_record_purchase",
            w.lblDashChartTitle: "lbl_sales_analytics",
            w.btnDashExportChart: "btn_export_csv",
            w.lblSectionInv: "lbl_low_stock",
            w.btnExportDashLow: "btn_export",
            w.lblSectionCheckout: "lbl_recent_invoices",
            w.btnExportDashInv: "btn_export",
            w.lblSectionPurch: "lbl_recent_changes",
            w.btnExportDashChg: "btn_export",
            w.btnDashMarkReminded: "btn_mark_reminded",
            w.btnPosAddItem: "btn_add",
            w.btnPosRemoveItem: "btn_remove",
            w.btnSegNewBill: "btn_seg_new_bill",
            w.btnSegEditBill: "btn_seg_edit_bill",
            w.btnPosLoadEdit: "btn_edit_bill",
            w.lblSectionPay: "lbl_pay_section",
            w.btnPosAdvancedPrint: "btn_advanced_print",
            w.chkPosShowUdhaarHistory: "lbl_show_udhaar_hist",
            w.lblPosUdhaarLimit: "lbl_hist_records",
            w.btnPosThermal: "btn_print",
            w.btnPosPrintDirect: "btn_direct_print",
            w.btnPosClear: "btn_clear",
            w.btnGenBarcode: "btn_gen_barcode",
            w.btnAddVariant: "btn_add_product",
            w.btnUpdateStock: "btn_update_stock",
            w.btnPrintLabel: "btn_print_label",
            w.btnExportBarcodes: "btn_export_barcodes",
            w.chkSelectAllVariants: "lbl_select_all",
            w.btnExportVariants: "btn_export_table",
            w.btnSegNewPurch: "btn_seg_new_purch",
            w.btnSegPaySup: "btn_seg_pay_sup",
            w.btnRecordPurchase: "btn_record_purchase",
            w.btnRecordSupPay: "btn_record_sup_pay",
            w.lblPurchTblTitle: "lbl_purch_history",
            w.btnExportPurchases: "btn_export_table",
            w.lblSupPayHistTitle: "lbl_sup_pay_history",
            w.btnExportSupPay: "btn_export_table",
            w.btnSegRetSingle: "btn_seg_ret_single",
            w.btnSegRetMulti: "btn_seg_ret_multi",
            w.btnAddRetLine: "btn_add_ret_line",
            w.btnProcessReturn: "btn_process_return",
            w.lblRetTblTitle: "lbl_ret_history",
            w.btnPrintReturnBill: "btn_print_return_bill",
            w.btnExportReturns: "btn_export_table",
            w.btnSegAddCust: "btn_seg_add_cust",
            w.btnSegSettleUdhaar: "btn_seg_settle_udhaar",
            w.btnAddCustomer: "btn_add_customer",
            w.btnUpdateCustomer: "btn_update_customer",
            w.chkCustReminderEnabled: "lbl_remind_udhaar",
            w.chkCustUseNextDate: "lbl_next_date",
            w.btnSaveCustReminder: "btn_save_cust_reminder",
            w.btnPayUdhaar: "btn_pay_udhaar",
            w.lblCustTblSearch: "lbl_cust_directory",
            w.btnExportCustomers: "btn_export_table",
            w.lblUdhaarHistTitle: "lbl_udhaar_history",
            w.btnExportUdhaarHist: "btn_export_table",
            w.btnRefreshReports: "btn_refresh_reports",
            w.lblKpiTitle5: "kpi_week_profit",
            w.lblKpiTitle6: "kpi_month_profit",
            w.lblKpiTitle7: "kpi_total_rev",
            w.lblKpiTitle8: "kpi_margin",
            w.btnExportRepProducts: "btn_export_table",
            w.btnExportRepPeriods: "btn_export_table",
            w.btnRefreshChanges: "btn_refresh_changes",
            w.btnExportChanges: "btn_export_table",
            w.lblSecStoreTitle: "lbl_sec_store",
            w.lblSecStoreSub: "lbl_sec_store_sub",
            w.lblSetName: "lbl_set_name",
            w.lblSetTagline: "lbl_set_tagline",
            w.lblSetPhone: "lbl_set_phone",
            w.lblSetEmail: "lbl_set_email",
            w.lblSetGstin: "lbl_set_gstin",
            w.lblSetAddress: "lbl_set_address",
            w.lblSecPrintTitle: "lbl_sec_print",
            w.lblSecPrintSub: "lbl_sec_print_sub",
            w.lblSetPrinterType: "lbl_set_printer_type",
            w.lblSetThermal: "lbl_set_paper_size",
            w.lblSetLayout: "lbl_set_layout",
            w.lblSetCopies: "lbl_set_copies",
            w.lblSetFooter: "lbl_set_footer",
            w.chkSetShowUdhaarHistory: "lbl_set_show_udhaar",
            w.lblSetUdhaarLimit: "lbl_set_udhaar_limit",
            w.chkSetGstEnabled: "lbl_set_gst_enabled",
            w.chkSetStoreCreditEnabled: "lbl_set_store_credit",
            w.lblSetDefaultPrinter: "lbl_set_default_printer",
            w.btnPreviewInvoice: "btn_preview_invoice",
            w.btnSaveSettings: "btn_save_settings",
            w.lblSecRemTitle: "lbl_sec_rem",
            w.lblSecRemSub: "lbl_sec_rem_sub",
            w.chkSetUdhaarReminderEnabled: "lbl_set_rem_enabled",
            w.lblSetRemDays: "lbl_set_rem_days",
            w.lblSetRemMinAmt: "lbl_set_rem_min_amt",
            w.btnSaveReminderSettings: "btn_save_reminder_settings",
            w.lblSecDbTitle: "lbl_sec_db",
            w.lblSecDbSub: "lbl_sec_db_sub",
            w.lblSetDbType: "lbl_set_db_type",
            w.lblSetDbHost: "lbl_set_db_host",
            w.lblSetDbPort: "lbl_set_db_port",
            w.lblSetDbName: "lbl_set_db_name",
            w.lblSetDbUser: "lbl_set_db_user",
            w.lblSetDbPassword: "lbl_set_db_pass",
            w.btnTestDbConn: "btn_test_db",
            w.btnSaveDbSettings: "btn_save_db",
            w.lblSecImportTitle: "lbl_sec_import",
            w.lblSecImportSub: "lbl_sec_import_sub",
            w.btnDownloadCustTemplate: "btn_download_tpl",
            w.btnImportCustomersCsv: "btn_import_csv",
        }
        for widget, key in widget_map.items():
            if key in tr:
                widget.setText(tr[key])

        w.btnPosCheckout.setText(
            tr["btn_update_bill"] if self.editing_invoice_id else tr["btn_checkout"]
        )
        w.tblDashRecentInvoices.setHorizontalHeaderLabels(
            [tr["col_invoice_no"], tr["col_customer"], tr["col_status"], tr["col_total"]]
        )
        w.tblDashLowStock.setHorizontalHeaderLabels(
            [tr["col_barcode"], tr["col_product"], "Size / Colour", tr["col_stock"]]
        )
        w.tblDashRecentChanges.setHorizontalHeaderLabels(
            [tr["col_time"], "Entity", tr["col_ref"], tr["col_action"], tr["col_summary"]]
        )
        w.tblDashUdhaarReminders.setHorizontalHeaderLabels(
            [
                "Reminded",
                tr["col_customer"],
                tr["col_phone"],
                tr["col_pending_udhaar"],
                tr["col_due_date"],
                tr["col_status"],
                tr["col_note"],
            ]
        )
        w.tblCustomers.setHorizontalHeaderLabels(
            [
                tr["col_id"],
                tr["col_name"],
                tr["col_mobile"],
                tr["col_udhaar"],
                tr["col_store_credit"],
                tr["col_reminder"],
                tr["col_action"],
            ]
        )

    def on_toggle_sidebar(self) -> None:
        self.sidebar_manual = True
        self.set_sidebar_collapsed(not self.sidebar_collapsed)

    UI_SCALES = [0.8, 0.9, 1.0, 1.1, 1.25, 1.4]

    def _make_pages_responsive(self) -> None:
        self.window.setMinimumSize(820, 560)
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            target_w = min(1360, max(820, int(avail.width() * 0.94)))
            target_h = min(860, max(560, int(avail.height() * 0.92)))
            self.window.resize(target_w, target_h)
        for p_idx in (1, 2, 3, 4, 5, 6, 7):
            page = self.window.stackedPages.widget(p_idx)
            if not page or page.findChild(QScrollArea) is not None:
                continue
            orig_layout = page.layout()
            if orig_layout is None:
                continue
            content = QWidget()
            content.setLayout(orig_layout)
            scroll = QScrollArea(page)
            scroll.setFrameShape(QScrollArea.Shape.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setWidget(content)
            outer = QVBoxLayout(page)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.addWidget(scroll)

    def _reflow_responsive_layouts(self, win_width: int) -> None:
        from PySide6.QtWidgets import QBoxLayout

        direction = (
            QBoxLayout.Direction.TopToBottom
            if win_width < 1080
            else QBoxLayout.Direction.LeftToRight
        )
        for lay in (
            self.window.horizontalLayout_dashMid,
            self.window.horizontalLayout_dashBottom,
        ):
            if lay.direction() != direction:
                lay.setDirection(direction)

    def _install_scale_shortcuts(self) -> None:
        for seq, delta in (
            ("Ctrl++", 0.1),
            ("Ctrl+=", 0.1),
            ("Ctrl+-", -0.1),
        ):
            sc = QShortcut(QKeySequence(seq), self.window)
            sc.activated.connect(lambda d=delta: self.step_ui_scale(d))
        sc_reset = QShortcut(QKeySequence("Ctrl+0"), self.window)
        sc_reset.activated.connect(lambda: self.apply_ui_scale(1.0, sync_combo=True))

    def step_ui_scale(self, delta: float) -> None:
        cur_idx = self.UI_SCALES.index(self.ui_scale) if self.ui_scale in self.UI_SCALES else 2
        nxt_idx = max(0, min(len(self.UI_SCALES) - 1, cur_idx + (1 if delta > 0 else -1)))
        self.apply_ui_scale(self.UI_SCALES[nxt_idx], sync_combo=True)

    def on_ui_scale_changed(self, idx: int) -> None:
        if 0 <= idx < len(self.UI_SCALES):
            self.apply_ui_scale(self.UI_SCALES[idx], sync_combo=False)

    def apply_ui_scale(self, scale: float, *, sync_combo: bool = False) -> None:
        self.ui_scale = float(scale)
        QSettings("BillingPoint", "BillingPoint").setValue("ui_scale", self.ui_scale)
        if sync_combo and self.ui_scale in self.UI_SCALES:
            self.window.cmbUiScale.blockSignals(True)
            self.window.cmbUiScale.setCurrentIndex(self.UI_SCALES.index(self.ui_scale))
            self.window.cmbUiScale.blockSignals(False)
        app_inst = QApplication.instance()
        if isinstance(app_inst, QApplication):
            pt = max(8, min(15, round(10 * self.ui_scale)))
            fam = "Nirmala UI" if getattr(self, "current_lang", "en") == "mr" else "Segoe UI"
            app_inst.setFont(QFont(fam, pt))
        row_h = max(26, int(34 * self.ui_scale))
        for tbl in self.window.findChildren(QTableWidget):
            tbl.verticalHeader().setDefaultSectionSize(row_h)
        self.window.cardDashChart.setMinimumHeight(max(220, int(280 * self.ui_scale)))
        self.set_sidebar_collapsed(self.sidebar_collapsed)

    def _make_nav_icon(self, kind: str, color: str = "#E2E8F0") -> QIcon:
        pm = QPixmap(40, 40)
        pm.setDevicePixelRatio(2.0)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        if kind == "dashboard":
            for x, y in ((3, 3), (11, 3), (3, 11), (11, 11)):
                p.drawRoundedRect(QRectF(x, y, 6, 6), 1.5, 1.5)
        elif kind == "pos":
            p.drawRoundedRect(QRectF(4, 2.5, 12, 15), 2, 2)
            p.drawLine(7, 7, 13, 7)
            p.drawLine(7, 10.5, 13, 10.5)
            p.drawLine(7, 14, 11, 14)
        elif kind == "inventory":
            p.drawRoundedRect(QRectF(3, 5, 14, 12), 2, 2)
            p.drawLine(3, 9, 17, 9)
            p.drawLine(8, 12.5, 12, 12.5)
        elif kind == "purchases":
            p.drawRoundedRect(QRectF(2.5, 5, 10.5, 9), 1.5, 1.5)
            p.drawLine(13, 8, 16.5, 8)
            p.drawLine(16.5, 8, 17.5, 14)
            p.drawLine(13, 14, 17.5, 14)
            p.drawEllipse(QRectF(4.5, 14, 3, 3))
            p.drawEllipse(QRectF(12.5, 14, 3, 3))
        elif kind == "returns":
            p.drawArc(QRectF(4, 5, 12, 11), 20 * 16, 250 * 16)
            p.drawLine(4, 5, 4, 9)
            p.drawLine(4, 5, 8, 5)
        elif kind == "customers":
            p.drawEllipse(QRectF(7, 3, 6, 6))
            p.drawArc(QRectF(3.5, 11, 13, 9), 0, 180 * 16)
        elif kind == "reports":
            p.drawLine(3, 16.5, 17, 16.5)
            p.drawRoundedRect(QRectF(4, 10, 3, 6.5), 0.8, 0.8)
            p.drawRoundedRect(QRectF(8.5, 6, 3, 10.5), 0.8, 0.8)
            p.drawRoundedRect(QRectF(13, 3.5, 3, 13), 0.8, 0.8)
        elif kind == "changes":
            p.drawEllipse(QRectF(3, 3, 14, 14))
            p.drawLine(10, 6, 10, 10.5)
            p.drawLine(10, 10.5, 13.5, 12.5)
        elif kind == "settings":
            p.drawLine(3, 6, 17, 6)
            p.drawLine(3, 10, 17, 10)
            p.drawLine(3, 14, 17, 14)
            p.drawEllipse(QRectF(6, 4.5, 3, 3))
            p.drawEllipse(QRectF(11.5, 8.5, 3, 3))
            p.drawEllipse(QRectF(7, 12.5, 3, 3))
        elif kind == "logout":
            p.drawLine(10, 3.5, 4.5, 3.5)
            p.drawLine(4.5, 3.5, 4.5, 16.5)
            p.drawLine(4.5, 16.5, 10, 16.5)
            p.drawLine(8, 10, 16.5, 10)
            p.drawLine(13.5, 7, 16.5, 10)
            p.drawLine(13.5, 13, 16.5, 10)
        p.end()
        return QIcon(pm)

    def _init_nav_icons(self) -> None:
        w = self.window
        kinds = [
            "dashboard",
            "pos",
            "inventory",
            "purchases",
            "returns",
            "customers",
            "reports",
            "changes",
            "settings",
        ]
        w.navList.setIconSize(QSize(20, 20))
        for idx, kind in enumerate(kinds):
            item = w.navList.item(idx)
            if item:
                item.setIcon(self._make_nav_icon(kind))
        w.btnLogout.setIcon(self._make_nav_icon("logout", "#FCA5A5"))
        w.btnLogout.setIconSize(QSize(18, 18))

    def set_sidebar_collapsed(self, collapsed: bool) -> None:
        self.sidebar_collapsed = collapsed
        w = self.window
        scale = getattr(self, "ui_scale", 1.0)
        target_width = int((68 if collapsed else 240) * scale)
        w.frameSidebar.setMinimumWidth(target_width)
        w.frameSidebar.setMaximumWidth(target_width)
        w.lblBrandTitle.setVisible(not collapsed)
        w.lblBrandSub.setVisible(not collapsed)
        w.lblHeaderBadge.setVisible(not collapsed)
        w.cmbLanguage.setVisible(not collapsed)
        w.cmbUiScale.setVisible(not collapsed)
        w.btnLogout.setText("" if collapsed else "Switch User / Logout")
        w.btnLogout.setToolTip("Switch User / Logout")
        w.navList.setProperty("collapsed", collapsed)
        w.navList.style().unpolish(w.navList)
        w.navList.style().polish(w.navList)
        nav_keys = [
            "nav_dashboard",
            "nav_pos",
            "nav_inventory",
            "nav_purchases",
            "nav_returns",
            "nav_customers",
            "nav_reports",
            "nav_changes",
            "nav_settings",
        ]
        tr = TRANSLATIONS.get(getattr(self, "current_lang", "en"), TRANSLATIONS["en"])
        for idx, (full_label, _short_label) in enumerate(self.NAV_ITEMS):
            item = w.navList.item(idx)
            if item:
                lbl_text = tr.get(nav_keys[idx], full_label)
                item.setText("" if collapsed else lbl_text)
                item.setToolTip(lbl_text)
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignCenter
                    if collapsed
                    else Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
                )

    def open_export_dialog(
        self,
        table: QTableWidget,
        title: str,
        *,
        skip_columns: set[int] | None = None,
    ) -> None:
        dlg = ExportTableDialog(
            table, title, skip_columns=skip_columns, parent=self.window
        )
        dlg.exec()

    def show(self) -> None:
        self.window.show()

    def _connect_signals(self) -> None:
        w = self.window
        w.btnToggleSidebar.clicked.connect(self.on_toggle_sidebar)
        w.cmbLanguage.currentIndexChanged.connect(self.on_language_changed)
        w.cmbUiScale.currentIndexChanged.connect(self.on_ui_scale_changed)
        w.navList.currentRowChanged.connect(w.stackedPages.setCurrentIndex)
        w.btnDashNewBill.clicked.connect(lambda: w.navList.setCurrentRow(1))
        w.btnDashAddProduct.clicked.connect(lambda: w.navList.setCurrentRow(2))
        w.btnDashNewPurchase.clicked.connect(lambda: w.navList.setCurrentRow(3))
        w.cmbDashChartFilter.currentTextChanged.connect(self.refresh_dashboard_chart)
        w.btnDashExportChart.clicked.connect(self.on_export_dashboard_chart)
        w.btnPosAddItem.clicked.connect(self.on_pos_add_item)
        w.btnPosAddManual.clicked.connect(self.on_add_manual_pos_item)
        w.txtPosManualItem.returnPressed.connect(self.on_add_manual_pos_item)
        w.chkPosManualCust.toggled.connect(self.on_toggle_pos_manual_cust)
        w.btnPosRemoveItem.clicked.connect(self.on_pos_remove_item)
        w.txtPosSearch.returnPressed.connect(self.on_pos_add_item)
        self.pos_completer.activated.connect(self.on_pos_suggestion_selected)
        w.spnPosBillDiscount.valueChanged.connect(self.refresh_pos_totals)
        w.spnPayCash.valueChanged.connect(self._update_udhaar_preview)
        w.spnPayUpi.valueChanged.connect(self._update_udhaar_preview)
        w.spnPayCard.valueChanged.connect(self._update_udhaar_preview)
        w.spnPayCredit.valueChanged.connect(self._update_udhaar_preview)
        w.btnPosCheckout.clicked.connect(self.on_pos_checkout)
        w.btnSegNewBill.clicked.connect(lambda: self.set_pos_segment("new"))
        w.btnSegEditBill.clicked.connect(lambda: self.set_pos_segment("edit"))
        w.txtPosCustSearch.textChanged.connect(self.on_pos_customer_search)
        w.btnPosLoadEdit.clicked.connect(self.on_pos_load_for_edit)
        w.tblDashRecentInvoices.cellClicked.connect(self.on_dash_invoice_cell_clicked)
        w.tblDashRecentInvoices.cellDoubleClicked.connect(self.on_dash_invoice_double_click)
        w.btnDashMarkReminded.clicked.connect(self.on_dash_mark_reminded)
        w.btnDashMarkSupReminded.clicked.connect(self.on_dash_mark_supplier_reminded)
        w.btnPosThermal.clicked.connect(self.on_show_thermal_receipt)
        w.btnPosPrintDirect.clicked.connect(self.on_print_direct)
        w.btnPosClear.clicked.connect(self.on_clear_cart)
        w.frmPosAdvancedPrint.setVisible(False)
        w.btnPosAdvancedPrint.toggled.connect(w.frmPosAdvancedPrint.setVisible)
        w.lblPosCostWarning.setVisible(False)

        w.btnAddVariant.clicked.connect(self.on_add_variant)
        w.btnUpdateVariant.clicked.connect(self.on_update_variant)
        w.btnCancelVarEdit.clicked.connect(self._clear_variant_form)
        w.btnUpdateStock.clicked.connect(self.on_update_variant_stock)
        w.btnDeleteVariant.clicked.connect(self.on_delete_variant)
        w.tblVariants.itemSelectionChanged.connect(self.on_select_variant_row)
        w.btnScanInvBarcode.clicked.connect(self.on_scan_inv_barcode)
        w.txtInvBarcode.returnPressed.connect(self.on_inv_barcode_scanned)
        w.txtInvName.textChanged.connect(self.on_inv_name_filter_changed)
        w.btnGenBarcode.clicked.connect(self.on_generate_barcode)
        w.btnPrintLabel.clicked.connect(self.on_print_barcode_label)
        w.btnExportBarcodes.clicked.connect(self.on_export_barcodes_excel)
        w.btnExportCatalog.clicked.connect(self.on_export_product_catalog)
        w.btnImportCatalog.clicked.connect(self.on_import_product_catalog)
        w.chkSelectAllVariants.toggled.connect(self.on_toggle_select_all_variants)

        w.btnRecordPurchase.clicked.connect(self.on_record_purchase)
        w.btnSegNewPurch.clicked.connect(lambda: self.set_purchase_segment("new"))
        w.btnSegPaySup.clicked.connect(lambda: self.set_purchase_segment("pay"))
        w.btnRecordSupPay.clicked.connect(self.on_record_supplier_payment)
        w.cmbSupRemSupplier.currentIndexChanged.connect(self.on_supplier_reminder_selected)
        w.chkSupUseNextDate.toggled.connect(w.dateSupNextReminder.setEnabled)
        w.btnSaveSupReminder.clicked.connect(self.on_save_supplier_reminder)
        w.txtSupPaySearch.textChanged.connect(lambda _: self.refresh_supplier_payments())
        w.btnProcessReturn.clicked.connect(self.on_process_return)
        w.btnSegRetSingle.clicked.connect(lambda: self.set_return_segment("single"))
        w.btnSegRetMulti.clicked.connect(lambda: self.set_return_segment("multi"))
        w.btnAddRetLine.clicked.connect(self.on_add_return_line)
        w.btnPrintReturnBill.clicked.connect(self.on_print_return_bill)
        w.cmbRetInvoice.currentIndexChanged.connect(self.refresh_ret_invoice_variants)

        w.btnAddCustomer.clicked.connect(self.on_add_customer)
        w.btnUpdateCustomer.clicked.connect(self.on_update_customer)
        w.btnDeleteCustomer.clicked.connect(lambda: self.on_delete_customer())
        w.btnCancelCustEdit.clicked.connect(self._clear_customer_form)
        w.chkCustUseNextDate.toggled.connect(w.dateCustNextReminder.setEnabled)
        w.btnSaveCustReminder.clicked.connect(self.on_save_customer_reminder)
        w.btnPayUdhaar.clicked.connect(self.on_pay_udhaar)
        w.btnSegAddCust.clicked.connect(lambda: self.set_customer_segment("add"))
        w.btnSegSettleUdhaar.clicked.connect(lambda: self.set_customer_segment("settle"))
        w.txtCustTableSearch.textChanged.connect(self.refresh_customers)
        w.txtUdhaarHistSearch.textChanged.connect(lambda _: self.refresh_udhaar_history())
        self.cust_completer.activated.connect(self.on_customer_suggestion_selected)
        w.tblCustomers.itemSelectionChanged.connect(self.on_select_customer_row)

        w.btnRefreshReports.clicked.connect(self.refresh_reports)

        w.btnRefreshChanges.clicked.connect(self.refresh_change_logs)
        w.cmbChangeEntity.currentTextChanged.connect(self.refresh_change_logs)
        w.txtChangeDocSearch.textChanged.connect(self.refresh_change_logs)
        w.tblChangeLogs.itemSelectionChanged.connect(self.on_select_change_log)
        w.btnExportDashInv.clicked.connect(
            lambda: self.open_export_dialog(w.tblDashRecentInvoices, "Recent Invoices")
        )
        w.btnExportDashLow.clicked.connect(
            lambda: self.open_export_dialog(w.tblDashLowStock, "Low Stock Variants")
        )
        w.btnExportDashChg.clicked.connect(
            lambda: self.open_export_dialog(w.tblDashRecentChanges, "Recent Changes")
        )
        w.btnExportVariants.clicked.connect(
            lambda: self.open_export_dialog(
                w.tblVariants, "Products and Stock", skip_columns={0}
            )
        )
        w.btnExportPurchases.clicked.connect(
            lambda: self.open_export_dialog(w.tblPurchases, "Purchases")
        )
        w.btnExportSupPay.clicked.connect(
            lambda: self.open_export_dialog(
                w.tblSupplierPayments, "Wholesaler Settlements"
            )
        )
        w.btnExportReturns.clicked.connect(
            lambda: self.open_export_dialog(w.tblReturns, "Returns and Exchanges")
        )
        w.btnExportRepProducts.clicked.connect(
            lambda: self.open_export_dialog(
                w.tblRepProductProfit, "Product Revenue and Profit"
            )
        )
        w.btnExportRepPeriods.clicked.connect(
            lambda: self.open_export_dialog(
                w.tblRepPeriodProfit, "Period Revenue and Profit"
            )
        )
        w.btnExportCustomers.clicked.connect(
            lambda: self.open_export_dialog(
                w.tblCustomers, "Customer Directory", skip_columns={6}
            )
        )
        w.btnExportUdhaarHist.clicked.connect(
            lambda: self.open_export_dialog(
                w.tblUdhaarHistory, "Udhaar Settlement History"
            )
        )
        w.btnExportChanges.clicked.connect(
            lambda: self.open_export_dialog(w.tblChangeLogs, "Change Tracking Log")
        )
        w.btnSaveSettings.clicked.connect(self.on_save_store_settings)
        w.btnSaveReminderSettings.clicked.connect(self.on_save_store_settings)
        w.btnSetTabStore.clicked.connect(lambda: self.set_settings_tab("store"))
        w.btnSetTabReminders.clicked.connect(lambda: self.set_settings_tab("reminders"))
        w.btnSetTabDb.clicked.connect(lambda: self.set_settings_tab("db"))
        w.btnSetTabLogsBackup.clicked.connect(lambda: self.set_settings_tab("logs_backup"))
        w.btnSetTabImport.clicked.connect(lambda: self.set_settings_tab("import"))
        w.btnBrowseSysLogDir.clicked.connect(lambda: self._browse_folder(w.txtSetSysLogDir, "Select System Logs Folder"))
        w.btnBrowseWebLogDir.clicked.connect(lambda: self._browse_folder(w.txtSetWebLogDir, "Select Web Logs Folder"))
        w.btnBrowseBackupDir.clicked.connect(lambda: self._browse_folder(w.txtSetBackupDir, "Select Database Backup Folder"))
        w.btnBackupNow.clicked.connect(self.on_backup_database_now)
        w.btnRestoreBackup.clicked.connect(self.on_restore_database_backup)
        w.btnSaveLogsBackupSettings.clicked.connect(self.on_save_logs_backup_settings)
        w.btnManageUsers.clicked.connect(self.on_manage_users)
        w.btnLogout.clicked.connect(self.on_logout)
        w.btnPreviewInvoice.clicked.connect(self.on_preview_invoice_layout)
        w.btnTestDbConn.clicked.connect(self.on_test_db_connection)
        w.btnSaveDbSettings.clicked.connect(self.on_save_db_settings)
        w.cmbSetDbType.currentTextChanged.connect(self._on_db_type_changed)
        w.btnDownloadCustTemplate.clicked.connect(self.on_download_customer_template)
        w.btnImportCustomersCsv.clicked.connect(self.on_import_customers_csv)

    def refresh_all(self) -> None:
        with session_scope() as session:
            self._last_seen_change_id = (
                session.scalar(select(func.max(DocumentChangeLog.id))) or 0
            )
        self.refresh_store_settings()
        self.refresh_dashboard()
        self.refresh_customers()
        self.refresh_inventory()
        self.refresh_purchases()
        self.refresh_returns()
        self.refresh_reports()
        self.refresh_change_logs()

    def set_settings_tab(self, tab: str) -> None:
        w = self.window
        w.cardSettingsProfile.setVisible(tab == "store")
        w.cardSettingsPrint.setVisible(tab == "store")
        w.cardSettingsReminders.setVisible(tab == "reminders")
        w.cardSettingsDb.setVisible(tab == "db")
        w.cardSettingsLogsBackup.setVisible(tab == "logs_backup")
        w.cardSettingsImport.setVisible(tab == "import")
        tab_btns = {
            "store": w.btnSetTabStore,
            "reminders": w.btnSetTabReminders,
            "db": w.btnSetTabDb,
            "logs_backup": w.btnSetTabLogsBackup,
            "import": w.btnSetTabImport,
        }
        for key, btn in tab_btns.items():
            btn.setProperty("active", key == tab)
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def refresh_store_settings(self) -> None:
        w = self.window
        with session_scope() as session:
            s = BillingService(session).get_store_settings()
            w.txtSetStoreName.setText(s.store_name)
            w.txtSetTagline.setText(s.tagline or "")
            w.txtSetPhone.setText(s.phone or "")
            w.txtSetEmail.setText(s.email or "")
            w.txtSetGstin.setText(s.gstin or "")
            w.txtSetAddress.setText(s.address or "")
            w.txtSetFooter.setText(s.invoice_footer or "")
            printer_idx = w.cmbSetPrinterType.findText(s.printer_type)
            if printer_idx >= 0:
                w.cmbSetPrinterType.setCurrentIndex(printer_idx)
            paper_idx = w.cmbSetThermalWidth.findText(s.paper_size)
            if paper_idx >= 0:
                w.cmbSetThermalWidth.setCurrentIndex(paper_idx)
            layout_idx = w.cmbSetInvoiceLayout.findText(s.invoice_layout)
            if layout_idx >= 0:
                w.cmbSetInvoiceLayout.setCurrentIndex(layout_idx)
            w.spnSetPrintCopies.setValue(s.print_copies)
            w.chkSetShowUdhaarHistory.setChecked(bool(s.show_udhaar_history))
            w.spnSetUdhaarHistoryLimit.setValue(int(s.udhaar_history_limit))
            w.chkSetGstEnabled.setChecked(bool(s.gst_enabled))
            w.chkSetStoreCreditEnabled.setChecked(bool(getattr(s, "store_credit_enabled", False)))
            w.chkSetUdhaarReminderEnabled.setChecked(bool(getattr(s, "udhaar_reminder_enabled", True)))
            w.spnSetUdhaarReminderDays.setValue(int(getattr(s, "udhaar_reminder_days", 7)))
            w.spnSetUdhaarReminderMinAmt.setValue(float(getattr(s, "udhaar_reminder_min_amount", 0) or 0))
            w.chkSetSupplierReminderEnabled.setChecked(bool(getattr(s, "supplier_reminder_enabled", True)))
            w.spnSetSupplierReminderDays.setValue(int(getattr(s, "supplier_reminder_days", 7)))
            w.cmbSetDefaultPrinter.clear()
            w.cmbSetDefaultPrinter.addItem("System Default", "")
            for p_name in list_installed_printers():
                w.cmbSetDefaultPrinter.addItem(p_name, p_name)
            if s.default_printer_name:
                p_idx = w.cmbSetDefaultPrinter.findData(s.default_printer_name)
                if p_idx >= 0:
                    w.cmbSetDefaultPrinter.setCurrentIndex(p_idx)
                else:
                    w.cmbSetDefaultPrinter.addItem(s.default_printer_name, s.default_printer_name)
                    w.cmbSetDefaultPrinter.setCurrentIndex(w.cmbSetDefaultPrinter.count() - 1)
            w.chkPosShowUdhaarHistory.setChecked(bool(s.show_udhaar_history))
            w.spnPosUdhaarHistoryLimit.setValue(int(s.udhaar_history_limit))
            w.lblBrandTitle.setText(s.store_name)
            if s.tagline:
                w.lblBrandSub.setText(s.tagline)
        db_cfg = get_db_config()
        db_idx = w.cmbSetDbType.findText(db_cfg["db_type"])
        if db_idx >= 0:
            w.cmbSetDbType.setCurrentIndex(db_idx)
        w.txtSetDbHost.setText(
            db_cfg["sqlite_path"] if db_cfg["db_type"] == "SQLite" else db_cfg["db_host"]
        )
        w.txtSetDbPort.setText(db_cfg["db_port"])
        w.txtSetDbName.setText(db_cfg["db_name"])
        w.txtSetDbUser.setText(db_cfg["db_user"])
        w.txtSetDbPassword.setText(db_cfg["db_password"])
        self._on_db_type_changed(w.cmbSetDbType.currentText())
        lb_cfg = get_logging_backup_config()
        w.txtSetSysLogDir.setText(lb_cfg["log_dir"])
        w.txtSetWebLogDir.setText(lb_cfg["web_log_dir"])
        lvl_idx = w.cmbSetLogLevel.findText(lb_cfg["log_level"])
        if lvl_idx >= 0:
            w.cmbSetLogLevel.setCurrentIndex(lvl_idx)
        w.txtSetBackupDir.setText(lb_cfg["backup_dir"])
        w.chkSetAutoBackup.setChecked(bool(lb_cfg["backup_enabled"]))
        freq_idx = w.cmbSetBackupFrequency.findText(lb_cfg.get("backup_frequency", "DAILY"))
        if freq_idx >= 0:
            w.cmbSetBackupFrequency.setCurrentIndex(freq_idx)
        parsed_t = QTime.fromString(lb_cfg["backup_time"], "HH:mm")
        if parsed_t.isValid():
            w.timeSetBackupTime.setTime(parsed_t)
        last_b = lb_cfg.get("last_backup_date") or "Never"
        w.lblSetLastBackupStatus.setText(f"Last Backup: {last_b}")

    def _browse_folder(self, line_edit: QLineEdit, title: str) -> None:
        folder = QFileDialog.getExistingDirectory(
            self.window, title, line_edit.text().strip() or str(ROOT_DIR)
        )
        if folder:
            line_edit.setText(folder)

    def on_save_logs_backup_settings(self) -> None:
        w = self.window
        cfg = save_logging_backup_config_to_env(
            log_dir=w.txtSetSysLogDir.text().strip(),
            web_log_dir=w.txtSetWebLogDir.text().strip(),
            log_level=w.cmbSetLogLevel.currentText(),
            backup_dir=w.txtSetBackupDir.text().strip(),
            backup_enabled=w.chkSetAutoBackup.isChecked(),
            backup_frequency=w.cmbSetBackupFrequency.currentText(),
            backup_time=w.timeSetBackupTime.time().toString("HH:mm"),
        )
        sys_logger = configure_system_logging()
        configure_web_logging()
        sys_logger.info(
            "Updated logging & backup settings: log_dir=%s web_log_dir=%s backup_dir=%s time=%s enabled=%s",
            cfg["log_dir"],
            cfg["web_log_dir"],
            cfg["backup_dir"],
            cfg["backup_time"],
            cfg["backup_enabled"],
        )
        self.refresh_store_settings()
        QMessageBox.information(
            self.window,
            "Logging & Backup Saved",
            "System logging, Web logging, and Database backup settings saved to .env and applied.",
        )

    def on_backup_database_now(self) -> None:
        w = self.window
        try:
            dest = backup_database_now(w.txtSetBackupDir.text().strip() or None)
            self.refresh_store_settings()
            QMessageBox.information(
                self.window,
                "Backup Created",
                f"Database backup saved successfully:\n{dest}",
            )
        except Exception as exc:
            configure_system_logging().exception("Manual backup failed: %s", exc)
            QMessageBox.warning(self.window, "Backup Failed", str(exc))

    def on_restore_database_backup(self) -> None:
        start_dir = self.window.txtSetBackupDir.text().strip() or str(ROOT_DIR)
        file_path, _ = QFileDialog.getOpenFileName(
            self.window,
            "Select Backup File to Restore",
            start_dir,
            "Backup Files (*.json *.db);;All Files (*)",
        )
        if not file_path:
            return
        reply = QMessageBox.question(
            self.window,
            "Confirm Restore",
            f"This will replace current database data with:\n{file_path}\n\nContinue?",
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            counts = restore_database_backup(file_path)
            self.refresh_all()
            total_rows = sum(counts.values())
            QMessageBox.information(
                self.window,
                "Restore Complete",
                f"Restored backup successfully ({total_rows} records across {len(counts)} tables).",
            )
        except Exception as exc:
            configure_system_logging().exception("Restore failed: %s", exc)
            QMessageBox.warning(self.window, "Restore Failed", str(exc))

    def _on_db_type_changed(self, db_type: str) -> None:
        w = self.window
        is_mysql = db_type.lower().startswith("mysql")
        w.lblSetDbHost.setText("Host" if is_mysql else "SQLite File Path")
        for widget in (w.txtSetDbPort, w.txtSetDbName, w.txtSetDbUser, w.txtSetDbPassword):
            widget.setEnabled(is_mysql)

    def _collect_db_url_from_ui(self) -> tuple[str, dict[str, str]]:
        w = self.window
        db_type = w.cmbSetDbType.currentText()
        host_or_file = w.txtSetDbHost.text().strip()
        kwargs = {
            "db_type": db_type,
            "db_host": host_or_file or "127.0.0.1",
            "db_port": w.txtSetDbPort.text().strip() or "3306",
            "db_name": w.txtSetDbName.text().strip() or "billing_point",
            "db_user": w.txtSetDbUser.text().strip() or "billing_user",
            "db_password": w.txtSetDbPassword.text(),
            "sqlite_path": host_or_file or "billing_point.db",
        }
        return build_database_url(**kwargs), kwargs

    def on_test_db_connection(self) -> None:
        url, _ = self._collect_db_url_from_ui()
        ok, msg = test_db_connection(url)
        if ok:
            QMessageBox.information(self.window, "Database Test", msg)
        else:
            QMessageBox.warning(self.window, "Database Connection Failed", msg)

    def on_save_db_settings(self) -> None:
        url, kwargs = self._collect_db_url_from_ui()
        ok, msg = test_db_connection(url)
        if not ok:
            QMessageBox.warning(
                self.window,
                "Database Connection Failed",
                f"Could not connect to database:\n{msg}",
            )
            return
        save_db_config_to_env(**kwargs)
        reconfigure_database(url)
        self.refresh_all()
        QMessageBox.information(
            self.window,
            "Database Saved",
            f"Database configuration saved to .env and connected ({kwargs['db_type']}).",
        )

    def on_download_customer_template(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self.window,
            "Save Customer Udhaar CSV Template",
            "customer_udhaar_template.csv",
            "CSV File (*.csv)",
        )
        if not path:
            return
        Path(path).write_text(BillingService.customer_csv_template(), encoding="utf-8-sig")
        QMessageBox.information(
            self.window,
            "Template Saved",
            f"Saved CSV template to:\n{path}\n\nFill in customer rows and click 'Import Customers & Udhaar (CSV)'.",
        )

    def on_import_customers_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self.window,
            "Select Customer & Udhaar CSV File",
            "",
            "CSV File (*.csv)",
        )
        if not path:
            return
        try:
            csv_text = Path(path).read_text(encoding="utf-8-sig")
            with session_scope() as session:
                res = BillingService(session).import_customers_csv(csv_text)
            self.refresh_all()
            msg = (
                f"Import Complete:\n"
                f"• Created: {res['created']}\n"
                f"• Updated: {res['updated']}\n"
                f"• Skipped: {res['skipped']}"
            )
            if res["errors"]:
                msg += "\n\nNotes:\n• " + "\n• ".join(res["errors"])  # type: ignore[arg-type]
            QMessageBox.information(self.window, "Customer Import Complete", msg)
        except Exception as exc:
            QMessageBox.warning(self.window, "Import Failed", str(exc))

    def on_save_store_settings(self) -> None:
        w = self.window
        printer_type = w.cmbSetPrinterType.currentText()
        paper = w.cmbSetThermalWidth.currentText()
        with session_scope() as session:
            BillingService(session).update_store_settings(
                store_name=w.txtSetStoreName.text(),
                tagline=w.txtSetTagline.text(),
                phone=w.txtSetPhone.text(),
                email=w.txtSetEmail.text(),
                gstin=w.txtSetGstin.text(),
                address=w.txtSetAddress.text(),
                invoice_footer=w.txtSetFooter.text(),
                printer_type=printer_type,
                paper_size=paper,
                invoice_layout=w.cmbSetInvoiceLayout.currentText(),
                show_gstin=True,
                show_item_discount=True,
                print_copies=w.spnSetPrintCopies.value(),
                show_udhaar_history=w.chkSetShowUdhaarHistory.isChecked(),
                udhaar_history_limit=w.spnSetUdhaarHistoryLimit.value(),
                gst_enabled=w.chkSetGstEnabled.isChecked(),
                store_credit_enabled=w.chkSetStoreCreditEnabled.isChecked(),
                udhaar_reminder_enabled=w.chkSetUdhaarReminderEnabled.isChecked(),
                udhaar_reminder_days=w.spnSetUdhaarReminderDays.value(),
                udhaar_reminder_min_amount=Decimal(str(w.spnSetUdhaarReminderMinAmt.value())),
                supplier_reminder_enabled=w.chkSetSupplierReminderEnabled.isChecked(),
                supplier_reminder_days=w.spnSetSupplierReminderDays.value(),
                default_printer_name=w.cmbSetDefaultPrinter.currentData() or None,
            )
        self.refresh_all()
        QMessageBox.information(
            self.window,
            "Settings Saved",
            f"Saved Store & Print settings ({printer_type} - {paper}).",
        )

    def _open_print_preview(
        self,
        invoice_id: int,
        *,
        show_history: bool | None = None,
        history_limit: int | None = None,
    ) -> None:
        with session_scope() as session:
            svc = BillingService(session)
            inv = svc.get_invoice(invoice_id)
            if not inv:
                return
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
            paper = store.paper_size
            copies = store.print_copies
            printer_name = store.default_printer_name

        printer = build_printer(
            paper_size=paper, copies=copies, printer_name=printer_name
        )

        doc = QTextDocument()
        if "A6" in paper or "2-inch" in paper:
            doc.setDocumentMargin(1)
        doc.setPageSize(printer.pageRect(QPrinter.Unit.Point).size())
        if html_content:
            doc.setHtml(html_content)
        else:
            doc.setDefaultFont(QFont("Consolas", thermal_font_size(paper)))
            doc.setPlainText(text_content)

        preview_dialog = QPrintPreviewDialog(printer, self.window)
        preview_dialog.setWindowTitle(f"Print Preview - {paper}")
        preview_dialog.paintRequested.connect(doc.print_)
        preview_dialog.exec()

    def on_preview_invoice_layout(self) -> None:
        self.on_save_store_settings()
        with session_scope() as session:
            invoices = BillingService(session).list_invoices()
            if not invoices:
                QMessageBox.information(
                    self.window, "Preview", "Create or seed an invoice first."
                )
                return
            first_id = invoices[0].id
        self._open_print_preview(first_id)

    def refresh_dashboard(self) -> None:
        w = self.window
        with session_scope() as session:
            svc = BillingService(session)
            rep = ReportsService(session)
            daily = rep.daily_sales_summary()
            breakdown = rep.payment_mode_breakdown()
            customers = svc.list_customers()
            total_udhaar = sum((c.udhaar_balance for c in customers), Decimal("0.00"))
            low_stock = svc.list_low_stock_variants()
            invoices = svc.list_invoices()[:15]
            logs = svc.list_change_logs(limit=15)

            w.lblDashSalesVal.setText(f"Rs. {daily['total_sales']:.2f}")
            w.lblDashCashVal.setText(f"Rs. {daily['cash_in_hand']:.2f}")
            w.lblDashUdhaarVal.setText(f"Rs. {total_udhaar:.2f}")
            w.lblDashLowStockVal.setText(f"{len(low_stock)} Items")
            w.lblDashUpiVal.setText(f"Rs. {daily['upi_total']:.2f}")
            w.lblDashCardVal.setText(f"Rs. {daily['card_total']:.2f}")
            w.lblDashTotalCashVal.setText(f"Rs. {breakdown['Cash']:.2f}")
            today_collected = (
                daily["cash_in_hand"] + daily["upi_total"] + daily["card_total"]
            )
            w.lblDashTodayCollectedVal.setText(f"Rs. {today_collected:.2f}")

            w.tblDashRecentInvoices.setSortingEnabled(False)
            w.tblDashRecentInvoices.setRowCount(0)
            for r_idx, inv in enumerate(invoices):
                w.tblDashRecentInvoices.insertRow(r_idx)
                for c_idx, val in enumerate(
                    [
                        inv.invoice_number,
                        inv.customer.name,
                        inv.status,
                        f"Rs. {inv.grand_total:.2f}",
                    ]
                ):
                    cell = QTableWidgetItem(val)
                    if c_idx == 0:
                        cell.setForeground(QColor("#2563EB"))
                        fnt = cell.font()
                        fnt.setUnderline(True)
                        fnt.setBold(True)
                        cell.setFont(fnt)
                        cell.setToolTip("Click invoice number to edit historical bill")
                    w.tblDashRecentInvoices.setItem(r_idx, c_idx, cell)
            w.tblDashRecentInvoices.setSortingEnabled(True)

            w.tblDashLowStock.setSortingEnabled(False)
            w.tblDashLowStock.setRowCount(0)
            for r_idx, v in enumerate(low_stock[:15]):
                w.tblDashLowStock.insertRow(r_idx)
                for c_idx, val in enumerate(
                    [
                        v.barcode,
                        v.product.name,
                        f"{v.size} / {v.colour}",
                        f"{v.stock_qty:.2f} {v.product.unit_type}",
                    ]
                ):
                    w.tblDashLowStock.setItem(r_idx, c_idx, QTableWidgetItem(val))
            w.tblDashLowStock.setSortingEnabled(True)

            w.tblDashRecentChanges.setSortingEnabled(False)
            w.tblDashRecentChanges.setRowCount(0)
            for r_idx, log in enumerate(logs):
                w.tblDashRecentChanges.insertRow(r_idx)
                ts = log.created_at.strftime("%Y-%m-%d %H:%M") if log.created_at else ""
                for c_idx, val in enumerate(
                    [ts, log.entity_type, log.document_ref, log.action, log.summary]
                ):
                    w.tblDashRecentChanges.setItem(r_idx, c_idx, QTableWidgetItem(val))
            w.tblDashRecentChanges.setSortingEnabled(True)

            reminders = svc.list_udhaar_reminders(only_due=True)
            due_cnt = len(reminders)
            w.lblDashUdhaarRemTitle.setText(
                f"Udhaar Payment Reminders ({due_cnt} due)" if due_cnt else "Udhaar Payment Reminders (All caught up)"
            )
            w.tblDashUdhaarReminders.setSortingEnabled(False)
            w.tblDashUdhaarReminders.setRowCount(0)
            for r_idx, rem in enumerate(reminders):
                w.tblDashUdhaarReminders.insertRow(r_idx)
                chk_wrap = QWidget()
                chk_lay = QHBoxLayout(chk_wrap)
                chk_lay.setContentsMargins(0, 0, 0, 0)
                chk_lay.setAlignment(Qt.AlignCenter)
                chk = QCheckBox()
                chk.setToolTip("Click to mark reminded and move to next cycle")
                chk.clicked.connect(
                    lambda _checked=False, cid=rem["customer_id"]: self._on_reminder_checkbox_clicked(cid)
                )
                chk_lay.addWidget(chk)
                w.tblDashUdhaarReminders.setCellWidget(r_idx, 0, chk_wrap)

                vals = [
                    rem["name"],
                    rem["phone"] or "",
                    f"Rs. {rem['udhaar_balance']:.2f}",
                    rem["due_date"],
                    rem["status"],
                    rem["reminder_note"] or "",
                ]
                for offset, val in enumerate(vals):
                    c_idx = offset + 1
                    cell = QTableWidgetItem(val)
                    if c_idx == 1:
                        cell.setData(Qt.UserRole, rem["customer_id"])
                    if rem["is_due"]:
                        cell.setBackground(QColor("#FEF3C7"))
                        if c_idx == 5:
                            cell.setForeground(QColor("#B91C1C"))
                    w.tblDashUdhaarReminders.setItem(r_idx, c_idx, cell)
            w.tblDashUdhaarReminders.setSortingEnabled(True)
            rem_hdr = w.tblDashUdhaarReminders.horizontalHeader()
            rem_hdr.setStretchLastSection(False)
            rem_hdr.setSectionResizeMode(0, rem_hdr.ResizeMode.ResizeToContents)
            rem_hdr.setSectionResizeMode(1, rem_hdr.ResizeMode.Stretch)
            rem_hdr.setSectionResizeMode(6, rem_hdr.ResizeMode.Stretch)
            for col_i in (2, 3, 4, 5):
                rem_hdr.setSectionResizeMode(col_i, rem_hdr.ResizeMode.ResizeToContents)

            inv_hdr = w.tblDashRecentInvoices.horizontalHeader()
            inv_hdr.setStretchLastSection(False)
            inv_hdr.setSectionResizeMode(1, inv_hdr.ResizeMode.Stretch)
            for col_i in (0, 2, 3):
                inv_hdr.setSectionResizeMode(col_i, inv_hdr.ResizeMode.ResizeToContents)

            chg_hdr = w.tblDashRecentChanges.horizontalHeader()
            chg_hdr.setStretchLastSection(False)
            chg_hdr.setSectionResizeMode(4, chg_hdr.ResizeMode.Stretch)
            for col_i in (0, 1, 2, 3):
                chg_hdr.setSectionResizeMode(col_i, chg_hdr.ResizeMode.ResizeToContents)

            sup_reminders = svc.list_supplier_reminders(only_due=True)
            sup_due_cnt = len(sup_reminders)
            w.lblDashSupRemTitle.setText(
                f"Purchase / Supplier Payment Reminders ({sup_due_cnt} due)"
                if sup_due_cnt
                else "Purchase / Supplier Payment Reminders (All caught up)"
            )
            w.tblDashSupplierReminders.setSortingEnabled(False)
            w.tblDashSupplierReminders.setRowCount(0)
            for r_idx, rem in enumerate(sup_reminders):
                w.tblDashSupplierReminders.insertRow(r_idx)
                chk_wrap = QWidget()
                chk_lay = QHBoxLayout(chk_wrap)
                chk_lay.setContentsMargins(0, 0, 0, 0)
                chk_lay.setAlignment(Qt.AlignCenter)
                chk = QCheckBox()
                chk.setToolTip("Click to mark reminded and move to next cycle")
                chk.clicked.connect(
                    lambda _checked=False, sid=rem["supplier_id"]: self._on_supplier_reminder_checkbox_clicked(sid)
                )
                chk_lay.addWidget(chk)
                w.tblDashSupplierReminders.setCellWidget(r_idx, 0, chk_wrap)
                vals = [
                    rem["name"],
                    rem["phone"] or "",
                    f"Rs. {rem['balance_owed']:.2f}",
                    rem["due_date"],
                    rem["status"],
                    rem["reminder_note"] or "",
                ]
                for offset, val in enumerate(vals):
                    c_idx = offset + 1
                    cell = QTableWidgetItem(val)
                    if c_idx == 1:
                        cell.setData(Qt.UserRole, rem["supplier_id"])
                    if rem["is_due"]:
                        cell.setBackground(QColor("#FEF3C7"))
                        if c_idx == 5:
                            cell.setForeground(QColor("#B91C1C"))
                    w.tblDashSupplierReminders.setItem(r_idx, c_idx, cell)
            w.tblDashSupplierReminders.setSortingEnabled(True)
            sup_hdr = w.tblDashSupplierReminders.horizontalHeader()
            sup_hdr.setStretchLastSection(False)
            sup_hdr.setSectionResizeMode(0, sup_hdr.ResizeMode.ResizeToContents)
            sup_hdr.setSectionResizeMode(1, sup_hdr.ResizeMode.Stretch)
            sup_hdr.setSectionResizeMode(6, sup_hdr.ResizeMode.Stretch)
            for col_i in (2, 3, 4, 5):
                sup_hdr.setSectionResizeMode(col_i, sup_hdr.ResizeMode.ResizeToContents)

            self.refresh_dashboard_chart()

    def _on_reminder_checkbox_clicked(self, customer_id: int) -> None:
        with session_scope() as session:
            BillingService(session).mark_udhaar_reminded(int(customer_id))
        self.refresh_all()

    def on_dash_mark_reminded(self) -> None:
        row = self.window.tblDashUdhaarReminders.currentRow()
        if row < 0:
            QMessageBox.information(self.window, "Select Customer", "Please select a reminder row first.")
            return
        item = self.window.tblDashUdhaarReminders.item(row, 1)
        cust_id = item.data(Qt.UserRole) if item else None
        if not cust_id:
            return
        with session_scope() as session:
            svc = BillingService(session)
            svc.mark_udhaar_reminded(int(cust_id))
        self.refresh_all()

    def _on_supplier_reminder_checkbox_clicked(self, supplier_id: int) -> None:
        with session_scope() as session:
            BillingService(session).mark_supplier_reminded(int(supplier_id))
        self.refresh_all()

    def on_dash_mark_supplier_reminded(self) -> None:
        row = self.window.tblDashSupplierReminders.currentRow()
        if row < 0:
            QMessageBox.information(self.window, "Select Supplier", "Please select a supplier reminder row first.")
            return
        item = self.window.tblDashSupplierReminders.item(row, 1)
        sup_id = item.data(Qt.UserRole) if item else None
        if not sup_id:
            return
        with session_scope() as session:
            BillingService(session).mark_supplier_reminded(int(sup_id))
        self.refresh_all()

    def refresh_dashboard_chart(self) -> None:
        filter_name = self.window.cmbDashChartFilter.currentText()
        with session_scope() as session:
            rep = ReportsService(session)
            if filter_name == "Daily Sales (7 Days)":
                data = rep.sales_trend_by_day(7)
            elif filter_name == "Daily Sales (30 Days)":
                data = rep.sales_trend_by_day(30)
            elif filter_name == "Daily Profit (14 Days)":
                data = {
                    str(r["label"]): Decimal(str(r["profit"]))
                    for r in rep.profit_trend_by_day(14)
                }
            elif filter_name == "Top Selling Products":
                prod_rows = rep.product_revenue_profit_report()[:8]
                data = {
                    str(r["name"])[:18]: Decimal(str(r["net_revenue"]))
                    for r in prod_rows
                }
            elif filter_name == "Brand Sales":
                data = rep.category_brand_sales()["by_brand"]
            elif filter_name == "Payment Modes":
                data = rep.payment_mode_breakdown()
            else:
                data = rep.category_brand_sales()["by_category"]

        self.current_chart_data = data
        self._update_dashboard_chart(filter_name, data)

    def _update_dashboard_chart(
        self, title: str, data: dict[str, Decimal]
    ) -> None:
        chart = QChart()
        chart.setTheme(QChart.ChartTheme.ChartThemeLight)
        chart.setAnimationOptions(QChart.AnimationOption.SeriesAnimations)
        chart.setBackgroundVisible(True)
        chart.setBackgroundBrush(QBrush(QColor("#FFFFFF")))
        chart.setPlotAreaBackgroundVisible(True)
        chart.setPlotAreaBackgroundBrush(QBrush(QColor("#FFFFFF")))
        chart.setMargins(QMargins(6, 10, 6, 6))

        axis_font = QFont("Segoe UI", 9)
        labels = list(data.keys()) or ["No Data"]
        values = [float(v) for v in data.values()] if data else [0.0]

        if title == "Payment Modes":
            chart.legend().setVisible(True)
            chart.legend().setAlignment(Qt.AlignmentFlag.AlignBottom)
            chart.legend().setFont(axis_font)
            chart.legend().setLabelColor(QColor("#334155"))
            pie = QPieSeries(chart)
            pie.setHoleSize(0.55)
            pie.setPieSize(0.76)
            palette = ["#10B981", "#2563EB", "#8B5CF6", "#06B6D4", "#F59E0B"]
            for idx, (label, val) in enumerate(zip(labels, values)):
                if val <= 0:
                    continue
                sl = pie.append(f"{label}: Rs.{val:,.0f}", val)
                sl.setColor(QColor(palette[idx % len(palette)]))
                sl.setBorderColor(QColor("#FFFFFF"))
                sl.setBorderWidth(2)
                sl.setLabelVisible(False)
                sl.hovered.connect(
                    lambda state, s=sl, lb=label, v=val: (
                        s.setExploded(state),
                        QToolTip.showText(QCursor.pos(), f"{lb}: Rs. {v:,.2f}")
                        if state
                        else QToolTip.hideText(),
                    )
                )
            if pie.count() == 0:
                pie.append("No Payments", 1.0).setColor(QColor("#CBD5E1"))
            chart.addSeries(pie)
        elif title in ("Daily Sales (7 Days)", "Daily Sales (30 Days)", "Daily Profit (14 Days)"):
            chart.legend().setVisible(False)
            is_profit = "Profit" in title
            line_hex = "#10B981" if is_profit else "#2563EB"
            fill_rgb = (16, 185, 129) if is_profit else (37, 99, 235)
            upper = QSplineSeries(chart)
            dots = QScatterSeries(chart)
            dots.setMarkerSize(9.0)
            dots.setColor(QColor("#FFFFFF"))
            dots.setBorderColor(QColor(line_hex))
            for idx, val in enumerate(values):
                upper.append(float(idx), val)
                dots.append(float(idx), val)
            area = QAreaSeries(upper)
            area.setParent(chart)
            pen = QPen(QColor(line_hex))
            pen.setWidth(3)
            area.setPen(pen)

            grad = QLinearGradient(0, 0, 0, 1)
            grad.setCoordinateMode(QLinearGradient.CoordinateMode.ObjectBoundingMode)
            grad.setColorAt(0.0, QColor(*fill_rgb, 80))
            grad.setColorAt(1.0, QColor(*fill_rgb, 6))
            area.setBrush(grad)
            chart.addSeries(area)
            chart.addSeries(dots)

            dots.hovered.connect(
                lambda pt, state, lbs=labels, vals=values: QToolTip.showText(
                    QCursor.pos(),
                    f"{lbs[max(0, min(len(lbs) - 1, round(pt.x())))]}: Rs. {vals[max(0, min(len(vals) - 1, round(pt.x())))]:,.2f}",
                )
                if state and lbs
                else QToolTip.hideText()
            )

            axis_x = QBarCategoryAxis(chart)
            axis_x.append(labels)
            axis_x.setLabelsFont(axis_font)
            axis_x.setLabelsColor(QColor("#64748B"))
            axis_x.setLineVisible(False)
            axis_x.setGridLineVisible(False)
            chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
            area.attachAxis(axis_x)
            dots.attachAxis(axis_x)

            axis_y = QValueAxis(chart)
            axis_y.setLabelsFont(axis_font)
            axis_y.setLabelsColor(QColor("#64748B"))
            axis_y.setLineVisible(False)
            axis_y.setGridLineColor(QColor("#E2E8F0"))
            axis_y.setTickCount(5)
            axis_y.setLabelFormat("Rs.%.0f")
            min_y = min(0.0, min(values) * 1.15)
            max_y = max(100.0, max(values) * 1.2)
            axis_y.setRange(min_y, max_y)
            chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
            area.attachAxis(axis_y)
            dots.attachAxis(axis_y)
        else:
            chart.legend().setVisible(False)
            bar_color = "#8B5CF6" if title == "Top Selling Products" else "#2563EB"
            bar_set = QBarSet("Sales")
            bar_set.setColor(QColor(bar_color))
            bar_set.setBorderColor(QColor(bar_color))
            bar_set.append(values)
            bar_set.hovered.connect(
                lambda status, index, lbs=labels, vals=values: QToolTip.showText(
                    QCursor.pos(),
                    f"{lbs[index]}: Rs. {vals[index]:,.2f}",
                )
                if status and 0 <= index < len(lbs)
                else QToolTip.hideText()
            )

            series = QBarSeries(chart)
            bar_set.setParent(series)
            series.setBarWidth(0.5)
            series.append(bar_set)
            chart.addSeries(series)

            axis_x = QBarCategoryAxis(chart)
            axis_x.append(labels)
            axis_x.setLabelsFont(axis_font)
            axis_x.setLabelsColor(QColor("#64748B"))
            axis_x.setLineVisible(False)
            axis_x.setGridLineVisible(False)
            chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
            series.attachAxis(axis_x)

            axis_y = QValueAxis(chart)
            axis_y.setLabelsFont(axis_font)
            axis_y.setLabelsColor(QColor("#64748B"))
            axis_y.setLineVisible(False)
            axis_y.setGridLineColor(QColor("#E2E8F0"))
            axis_y.setTickCount(5)
            axis_y.setLabelFormat("Rs.%.0f")
            axis_y.setRange(0.0, max(100.0, max(values) * 1.2))
            chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
            series.attachAxis(axis_y)

        self.dash_chart_view.setChart(chart)

    def on_export_dashboard_chart(self) -> None:
        filter_name = self.window.cmbDashChartFilter.currentText()
        default_name = (
            filter_name.lower().replace(" ", "_").replace("(", "").replace(")", "")
            + "_data.xlsx"
        )
        path, selected_filter = QFileDialog.getSaveFileName(
            self.window,
            "Export Chart Data",
            default_name,
            "Excel Workbook (*.xlsx);;CSV File (*.csv)",
        )
        if not path:
            return

        if path.lower().endswith(".csv") or "CSV" in selected_filter:
            lines = [f'"Filter: {filter_name}"', "Label,Amount_INR"]
            for k, v in self.current_chart_data.items():
                lines.append(f'"{k}",{v:.2f}')
            total = sum(self.current_chart_data.values(), Decimal("0.00"))
            lines.append(f'"Total",{total:.2f}')
            Path(path).write_text("\n".join(lines), encoding="utf-8")
        else:
            from openpyxl import Workbook
            from openpyxl.styles import Font

            wb = Workbook()
            ws = wb.active
            ws.title = "Sales Data"
            ws.append([filter_name, "Amount (INR)"])
            ws["A1"].font = Font(bold=True)
            ws["B1"].font = Font(bold=True)
            for k, v in self.current_chart_data.items():
                ws.append([k, float(v)])
            total = sum(self.current_chart_data.values(), Decimal("0.00"))
            ws.append(["Total", float(total)])
            ws[f"A{ws.max_row}"].font = Font(bold=True)
            ws[f"B{ws.max_row}"].font = Font(bold=True)
            wb.save(path)

        QMessageBox.information(
            self.window, "Export Complete", f"Saved chart data to:\n{path}"
        )

    # --- POS Billing ---
    def _reset_completer_guard(self) -> None:
        self._pos_completer_triggered = False

    def on_pos_suggestion_selected(self, text: str) -> None:
        if self._pos_completer_triggered:
            return
        variant_id = self.pos_suggestion_map.get(text)
        if not variant_id:
            return
        self._pos_completer_triggered = True
        QTimer.singleShot(350, self._reset_completer_guard)
        qty = Decimal(str(int(self.window.spnPosQty.value())))
        disc = Decimal(str(self.window.spnPosItemDisc.value()))
        self.cart_lines.append(
            PosLineInput(variant_id=variant_id, quantity=qty, item_discount=disc)
        )
        QTimer.singleShot(0, self.window.txtPosSearch.clear)
        self.refresh_pos_cart()

    def on_pos_add_item(self) -> None:
        if self._pos_completer_triggered:
            return
        query = self.window.txtPosSearch.text().strip()
        if not query:
            return
        if query in self.pos_suggestion_map:
            self.on_pos_suggestion_selected(query)
            return
        with session_scope() as session:
            svc = BillingService(session)
            variant = svc.get_variant_by_barcode(query)
            if not variant:
                matches = svc.search_variants(query)
                if not matches:
                    QMessageBox.warning(
                        self.window, "Not Found", f"No item/barcode matching '{query}'"
                    )
                    return
                variant = matches[0]

            qty = Decimal(str(self.window.spnPosQty.value()))
            disc = Decimal(str(self.window.spnPosItemDisc.value()))
            self.cart_lines.append(
                PosLineInput(variant_id=variant.id, quantity=qty, item_discount=disc)
            )

        self.window.txtPosSearch.clear()
        self.refresh_pos_cart()

    def on_toggle_pos_manual_cust(self, checked: bool) -> None:
        w = self.window
        w.txtPosManualCust.setVisible(checked)
        w.txtPosCustSearch.setVisible(not checked)
        w.cmbPosCustomer.setVisible(not checked)
        if checked:
            w.txtPosManualCust.setFocus()

    def on_add_manual_pos_item(self) -> None:
        w = self.window
        desc = w.txtPosManualItem.text().strip()
        if not desc:
            QMessageBox.warning(w, "Manual Item", "Please enter a product name.")
            w.txtPosManualItem.setFocus()
            return
        qty = Decimal(str(max(1, int(w.spnPosQty.value()))))
        rate = Decimal(str(w.spnPosManualRate.value()))
        disc = Decimal(str(w.spnPosItemDisc.value()))
        gst_txt = (
            w.cmbPosManualGst.currentText()
            .replace("GST:", "")
            .replace("%", "")
            .strip()
            or "0"
        )
        self.cart_lines.append(
            PosLineInput(
                variant_id=None,
                quantity=qty,
                item_discount=disc,
                unit_price=rate,
                description=desc,
                unit_type="PCS",
                gst_rate=Decimal(gst_txt),
            )
        )
        w.txtPosManualItem.clear()
        w.spnPosManualRate.setValue(0.0)
        w.spnPosQty.setValue(1.0)
        w.spnPosItemDisc.setValue(0.0)
        self.refresh_pos_cart()
        w.txtPosManualItem.setFocus()

    def _resolve_desktop_cart_tuples(self, all_vars: dict) -> list[tuple]:
        resolved = []
        for l in self.cart_lines:
            if l.variant_id is not None and l.variant_id in all_vars:
                resolved.append((all_vars[l.variant_id], l.quantity, l.item_discount, l.unit_price))
            elif l.variant_id is None:
                resolved.append(
                    (
                        None,
                        l.quantity,
                        l.item_discount,
                        l.unit_price,
                        {
                            "description": l.description,
                            "unit_type": l.unit_type,
                            "gst_rate": l.gst_rate,
                        },
                    )
                )
        return resolved

    def refresh_pos_cart(self) -> None:
        tbl = self.window.tblPosCart
        tbl.setRowCount(0)
        with session_scope() as session:
            svc = BillingService(session)
            all_vars = {v.id: v for v in svc.search_variants("")}
            resolved = self._resolve_desktop_cart_tuples(all_vars)

            gst_enabled = bool(BillingService(session).get_store_settings().gst_enabled)
            totals = calculate_pos_totals(
                resolved,
                bill_discount=Decimal(str(self.window.spnPosBillDiscount.value())),
                gst_enabled=gst_enabled,
            )
            for row_idx, item in enumerate(totals["items"]):  # type: ignore[arg-type]
                tbl.insertRow(row_idx)
                tbl.setItem(
                    row_idx,
                    0,
                    QTableWidgetItem(
                        str(item["variant_id"]) if item["variant_id"] is not None else "MANUAL"
                    ),
                )
                tbl.setItem(row_idx, 1, QTableWidgetItem(str(item["description"])))
                tbl.setItem(row_idx, 2, QTableWidgetItem(str(item["unit_type"])))

                spn_qty = QSpinBox()
                spn_qty.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
                spn_qty.setMinimum(1)
                spn_qty.setMaximum(9999)
                spn_qty.setValue(max(1, int(item["quantity"])))
                spn_qty.valueChanged.connect(
                    lambda val, r=row_idx: self._on_cart_row_edited(r, qty=val)
                )
                tbl.setCellWidget(row_idx, 3, spn_qty)

                spn_rate = QDoubleSpinBox()
                spn_rate.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
                spn_rate.setMinimum(0.0)
                spn_rate.setMaximum(999999.0)
                spn_rate.setValue(float(item["unit_price"]))
                spn_rate.valueChanged.connect(
                    lambda val, r=row_idx: self._on_cart_row_edited(r, rate=val)
                )
                tbl.setCellWidget(row_idx, 4, spn_rate)

                spn_disc = QDoubleSpinBox()
                spn_disc.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
                spn_disc.setPrefix("Rs. ")
                spn_disc.setMinimum(0.0)
                spn_disc.setMaximum(999999.0)
                spn_disc.setValue(float(item["discount_amount"]))
                spn_disc.valueChanged.connect(
                    lambda val, r=row_idx: self._on_cart_row_edited(r, disc=val)
                )
                tbl.setCellWidget(row_idx, 5, spn_disc)

                tbl.setItem(row_idx, 6, QTableWidgetItem(f"{item['gst_rate']:.0f}%"))
                tbl.setItem(row_idx, 7, QTableWidgetItem(f"{item['line_total']:.2f}"))

            self.current_grand_total = Decimal(str(totals["grand_total"]))
            gst_label = (
                f"GST Included: Rs. {totals['gst_total']:.2f}"
                if gst_enabled
                else "GST: Disabled (0%)"
            )
            self.window.lblPosGrandTotal.setText(
                f"Grand Total: Rs. {totals['grand_total']:.2f}\n"
                f"{gst_label}"
            )
            self._update_cost_warning(all_vars)
            self._update_udhaar_preview()

    def _on_cart_row_edited(
        self,
        row_idx: int,
        *,
        qty: int | None = None,
        rate: float | None = None,
        disc: float | None = None,
    ) -> None:
        if not (0 <= row_idx < len(self.cart_lines)):
            return
        old = self.cart_lines[row_idx]
        self.cart_lines[row_idx] = PosLineInput(
            variant_id=old.variant_id,
            quantity=Decimal(str(qty)) if qty is not None else old.quantity,
            item_discount=Decimal(str(disc)) if disc is not None else old.item_discount,
            unit_price=Decimal(str(rate)) if rate is not None else old.unit_price,
            description=old.description,
            unit_type=old.unit_type,
            gst_rate=old.gst_rate,
        )
        self._recalculate_cart_totals_only()

    def _recalculate_cart_totals_only(self) -> None:
        tbl = self.window.tblPosCart
        with session_scope() as session:
            all_vars = {v.id: v for v in BillingService(session).search_variants("")}
            resolved = self._resolve_desktop_cart_tuples(all_vars)
            gst_enabled = bool(BillingService(session).get_store_settings().gst_enabled)
            totals = calculate_pos_totals(
                resolved,
                bill_discount=Decimal(str(self.window.spnPosBillDiscount.value())),
                gst_enabled=gst_enabled,
            )
            for row_idx, item in enumerate(totals["items"]):  # type: ignore[arg-type]
                tbl.setItem(row_idx, 7, QTableWidgetItem(f"{item['line_total']:.2f}"))
            self.current_grand_total = Decimal(str(totals["grand_total"]))
            gst_label = (
                f"GST Included: Rs. {totals['gst_total']:.2f}"
                if gst_enabled
                else "GST: Disabled (0%)"
            )
            self.window.lblPosGrandTotal.setText(
                f"Grand Total: Rs. {totals['grand_total']:.2f}\n"
                f"{gst_label}"
            )
            self._update_cost_warning(all_vars)
            self._update_udhaar_preview()

    def _below_cost_items(self, all_vars: dict[int, object]) -> list[str]:
        warnings: list[str] = []
        for line in self.cart_lines:
            v = all_vars.get(line.variant_id)
            if not v or line.quantity <= 0:
                continue
            rate = line.unit_price if line.unit_price is not None else v.selling_price  # type: ignore[attr-defined]
            net_unit = rate - (line.item_discount / line.quantity)
            cost = v.purchase_price  # type: ignore[attr-defined]
            if net_unit < cost:
                warnings.append(
                    f"{v.product.name} ({v.size}/{v.colour}): "  # type: ignore[attr-defined]
                    f"Sale Rs. {net_unit:.2f} < Cost Rs. {cost:.2f}"
                )
        return warnings

    def _update_cost_warning(self, all_vars: dict[int, object]) -> None:
        warnings = self._below_cost_items(all_vars)
        lbl = self.window.lblPosCostWarning
        if warnings:
            lbl.setText("⚠ Below Cost Price Warning:\n• " + "\n• ".join(warnings))
            lbl.setVisible(True)
        else:
            lbl.clear()
            lbl.setVisible(False)

    def _update_udhaar_preview(self) -> None:
        w = self.window
        paid = (
            Decimal(str(w.spnPayCash.value()))
            + Decimal(str(w.spnPayUpi.value()))
            + Decimal(str(w.spnPayCard.value()))
            + Decimal(str(w.spnPayCredit.value()))
        )
        due = max(Decimal("0.00"), self.current_grand_total - paid)
        w.lblPosUdhaarPreview.setText(f"Udhaar / Balance Due: Rs. {due:.2f}")

    def on_pos_remove_item(self) -> None:
        row = self.window.tblPosCart.currentRow()
        if 0 <= row < len(self.cart_lines):
            self.cart_lines.pop(row)
            self.refresh_pos_cart()

    def refresh_pos_totals(self) -> None:
        self.refresh_pos_cart()

    def on_clear_cart(self) -> None:
        self.cart_lines.clear()
        self.editing_invoice_id = None
        self.window.btnPosCheckout.setText("Complete Bill & Save")
        self.window.spnPosBillDiscount.setValue(0.0)
        self.window.spnPayCash.setValue(0.0)
        self.window.spnPayUpi.setValue(0.0)
        self.window.spnPayCard.setValue(0.0)
        self.window.spnPayCredit.setValue(0.0)
        self.refresh_pos_cart()

    def set_pos_segment(self, mode: str) -> None:
        w = self.window
        is_edit = mode == "edit"
        w.frameEditBillRow.setVisible(is_edit)
        w.btnSegNewBill.setProperty("active", not is_edit)
        w.btnSegEditBill.setProperty("active", is_edit)
        w.btnSegNewBill.style().unpolish(w.btnSegNewBill)
        w.btnSegNewBill.style().polish(w.btnSegNewBill)
        w.btnSegEditBill.style().unpolish(w.btnSegEditBill)
        w.btnSegEditBill.style().polish(w.btnSegEditBill)
        if not is_edit and self.editing_invoice_id is not None:
            self.on_clear_cart()

    def on_pos_customer_search(self, query: str) -> None:
        w = self.window
        w.cmbPosCustomer.clear()
        with session_scope() as session:
            for c in BillingService(session).list_customers(query):
                w.cmbPosCustomer.addItem(f"{c.name} ({c.phone})", c.id)

    def on_dash_invoice_cell_clicked(self, row: int, col: int) -> None:
        if col == 0:
            self.on_dash_invoice_double_click(row, col)

    def on_dash_invoice_double_click(self, row: int, _col: int) -> None:
        item = self.window.tblDashRecentInvoices.item(row, 0)
        if not item:
            return
        inv_no = item.text()
        cmb = self.window.cmbPosEditInvoice
        for idx in range(cmb.count()):
            if inv_no in cmb.itemText(idx):
                self.set_pos_segment("edit")
                cmb.setCurrentIndex(idx)
                self.on_pos_load_for_edit()
                self.window.navList.setCurrentRow(1)
                return

    def on_pos_load_for_edit(self) -> None:
        inv_id = self.window.cmbPosEditInvoice.currentData()
        if not inv_id:
            return
        with session_scope() as session:
            inv = BillingService(session).get_invoice(int(inv_id))
            if not inv:
                return
            self.editing_invoice_id = inv.id
            self.last_invoice_id = inv.id
            self.cart_lines = [
                PosLineInput(
                    variant_id=item.variant_id,
                    quantity=item.quantity,
                    item_discount=item.discount_amount,
                    unit_price=item.unit_price,
                    description=item.description if item.variant_id is None else None,
                    unit_type=item.unit_type or "PCS",
                    gst_rate=item.gst_rate,
                )
                for item in inv.items
            ]
            w = self.window
            if inv.manual_customer_name:
                w.chkPosManualCust.setChecked(True)
                w.txtPosManualCust.setText(inv.manual_customer_name)
            else:
                w.chkPosManualCust.setChecked(False)
                w.txtPosManualCust.clear()
                cust_idx = w.cmbPosCustomer.findData(inv.customer_id)
                if cust_idx >= 0:
                    w.cmbPosCustomer.setCurrentIndex(cust_idx)
            w.spnPosBillDiscount.setValue(float(inv.bill_discount))
            w.spnPayCash.setValue(float(inv.paid_cash))
            w.spnPayUpi.setValue(float(inv.paid_upi))
            w.spnPayCard.setValue(float(inv.paid_card))
            w.spnPayCredit.setValue(float(inv.paid_store_credit))
            w.btnPosCheckout.setText(f"Update Bill ({inv.invoice_number})")
        self.refresh_pos_cart()

    def _save_current_cart_invoice(
        self, *, show_popup: bool = True
    ) -> tuple[int, str, Decimal] | None:
        if not self.cart_lines:
            QMessageBox.warning(self.window, "Empty Cart", "Add items before billing.")
            return None
        is_manual_cust = self.window.chkPosManualCust.isChecked()
        customer_id = None if is_manual_cust else self.window.cmbPosCustomer.currentData()
        manual_cust_name = (
            (self.window.txtPosManualCust.text().strip() or "Walk-in Customer")
            if is_manual_cust
            else None
        )
        if not is_manual_cust and not customer_id:
            QMessageBox.warning(
                self.window,
                "Customer",
                "Select a customer or enable 'Fast Bill: Manual Customer'.",
            )
            return None
        try:
            with session_scope() as session:
                svc = BillingService(session)
                all_vars = {v.id: v for v in svc.search_variants("")}
                cost_warnings = self._below_cost_items(all_vars)
                if cost_warnings:
                    ans = QMessageBox.warning(
                        self.window,
                        "Selling Below Cost Price",
                        "Warning: You are selling the following item(s) below Cost Price:\n\n• "
                        + "\n• ".join(cost_warnings)
                        + "\n\nDo you still want to complete this bill?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    if ans != QMessageBox.StandardButton.Yes:
                        return None
                if self.editing_invoice_id:
                    invoice = svc.update_pos_invoice(
                        self.editing_invoice_id,
                        customer_id=int(customer_id) if customer_id is not None else None,
                        manual_customer_name=manual_cust_name,
                        lines=self.cart_lines,
                        bill_discount=Decimal(str(self.window.spnPosBillDiscount.value())),
                        paid_cash=Decimal(str(self.window.spnPayCash.value())),
                        paid_upi=Decimal(str(self.window.spnPayUpi.value())),
                        paid_card=Decimal(str(self.window.spnPayCard.value())),
                        paid_store_credit=Decimal(str(self.window.spnPayCredit.value())),
                    )
                    title = "Bill Updated"
                else:
                    invoice = svc.create_pos_invoice(
                        customer_id=int(customer_id) if customer_id is not None else None,
                        manual_customer_name=manual_cust_name,
                        lines=self.cart_lines,
                        bill_discount=Decimal(str(self.window.spnPosBillDiscount.value())),
                        paid_cash=Decimal(str(self.window.spnPayCash.value())),
                        paid_upi=Decimal(str(self.window.spnPayUpi.value())),
                        paid_card=Decimal(str(self.window.spnPayCard.value())),
                        paid_store_credit=Decimal(str(self.window.spnPayCredit.value())),
                    )
                    title = "Bill Saved"
                self.last_invoice_id = invoice.id
                inv_id = invoice.id
                inv_no = invoice.invoice_number
                grand = invoice.grand_total
                msg = (
                    f"{title}: {invoice.invoice_number} (v{invoice.version})\n"
                    f"Total: Rs. {invoice.grand_total:.2f}\n"
                    f"Status: {invoice.status} | Udhaar Added: Rs. {invoice.udhaar_added:.2f}"
                )
            self.on_clear_cart()
            self.refresh_all()
            if show_popup:
                QMessageBox.information(self.window, title, msg)
            return inv_id, inv_no, grand
        except Exception as exc:
            QMessageBox.critical(self.window, "Billing Error", str(exc))
            return None

    def on_pos_checkout(self) -> None:
        self._save_current_cart_invoice(show_popup=True)

    def on_show_thermal_receipt(self) -> None:
        show_history = self.window.chkPosShowUdhaarHistory.isChecked()
        history_limit = self.window.spnPosUdhaarHistoryLimit.value()
        if self.cart_lines:
            is_manual_cust = self.window.chkPosManualCust.isChecked()
            customer_id = None if is_manual_cust else self.window.cmbPosCustomer.currentData()
            manual_cust_name = (
                (self.window.txtPosManualCust.text().strip() or "Walk-in Customer")
                if is_manual_cust
                else None
            )
            if not is_manual_cust and not customer_id:
                QMessageBox.warning(self.window, "Customer", "Select a customer.")
                return
            with session_scope() as session:
                svc = BillingService(session)
                if is_manual_cust:
                    cust = svc.get_or_create_walkin_customer()
                else:
                    cust = next(
                        (c for c in svc.list_customers() if c.id == int(customer_id)),
                        None,
                    )
                    if not cust:
                        return
                all_vars = {v.id: v for v in svc.search_variants("")}
                resolved = self._resolve_desktop_cart_tuples(all_vars)
                store = svc.get_store_settings()
                totals = calculate_pos_totals(
                    resolved,
                    bill_discount=Decimal(str(self.window.spnPosBillDiscount.value())),
                    gst_enabled=bool(store.gst_enabled),
                )
                draft = build_draft_invoice(
                    cust,
                    totals,
                    paid_cash=Decimal(str(self.window.spnPayCash.value())),
                    paid_upi=Decimal(str(self.window.spnPayUpi.value())),
                    paid_card=Decimal(str(self.window.spnPayCard.value())),
                    paid_store_credit=Decimal(str(self.window.spnPayCredit.value())),
                )
                ledger = (
                    svc.get_customer_recent_ledger(cust.id, limit=history_limit)
                    if show_history
                    else []
                )
                is_normal = "Normal" in store.printer_type or store.paper_size.startswith("A")
                html_content = (
                    format_html_invoice(
                        draft,  # type: ignore[arg-type]
                        store=store,
                        ledger_entries=ledger,
                        show_udhaar_history=show_history,
                    )
                    if is_normal
                    else ""
                )
                text_content = (
                    ""
                    if is_normal
                    else format_thermal_receipt(
                        draft,  # type: ignore[arg-type]
                        store=store,
                        ledger_entries=ledger,
                        show_udhaar_history=show_history,
                    )
                )
                paper = store.paper_size
                copies = store.print_copies
                printer_name = store.default_printer_name

            printer = build_printer(
                paper_size=paper, copies=copies, printer_name=printer_name
            )
            doc = QTextDocument()
            doc.setPageSize(printer.pageRect(QPrinter.Unit.Point).size())
            if html_content:
                doc.setHtml(html_content)
            else:
                doc.setDefaultFont(QFont("Consolas", 9))
                doc.setPlainText(text_content)
            preview_dialog = QPrintPreviewDialog(printer, self.window)
            preview_dialog.setWindowTitle(f"Draft Bill Preview - {paper}")
            preview_dialog.paintRequested.connect(doc.print_)
            preview_dialog.exec()
            return

        if not self.last_invoice_id:
            QMessageBox.information(self.window, "Preview", "Add items to cart or load a bill first.")
            return
        self._open_print_preview(
            self.last_invoice_id,
            show_history=show_history,
            history_limit=history_limit,
        )

    def on_print_direct(self) -> None:
        saved_new = False
        if self.cart_lines:
            res = self._save_current_cart_invoice(show_popup=False)
            if not res:
                return
            saved_new = True
        if not self.last_invoice_id:
            QMessageBox.information(self.window, "Print", "Add items to cart or load a bill first.")
            return
        show_history = self.window.chkPosShowUdhaarHistory.isChecked()
        history_limit = self.window.spnPosUdhaarHistoryLimit.value()
        with session_scope() as session:
            svc = BillingService(session)
            inv = svc.get_invoice(self.last_invoice_id)
            if not inv:
                return
            store = svc.get_store_settings()
            ledger = (
                svc.get_customer_recent_ledger(inv.customer_id, limit=history_limit)
                if show_history
                else []
            )
            is_normal = "Normal" in store.printer_type or store.paper_size.startswith("A")
            html_content = (
                format_html_invoice(
                    inv,
                    store=store,
                    ledger_entries=ledger,
                    show_udhaar_history=show_history,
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
                    show_udhaar_history=show_history,
                )
            )
            inv_no = inv.invoice_number
            grand = inv.grand_total
            used_printer = print_document_direct(
                html_content=html_content,
                text_content=text_content,
                paper_size=store.paper_size,
                copies=store.print_copies,
                printer_name=store.default_printer_name,
            )
        if saved_new:
            QMessageBox.information(
                self.window,
                "Bill Saved & Printing",
                f"Bill {inv_no} (Rs. {grand:.2f}) is saved and printing to:\n{used_printer}",
            )
        else:
            QMessageBox.information(
                self.window,
                "Printed",
                f"Sent {inv_no} to printer:\n{used_printer}",
            )

    # --- Inventory & Variants ---
    def refresh_inventory(self) -> None:
        tbl = self.window.tblVariants
        tbl.setSortingEnabled(False)
        tbl.setRowCount(0)
        self.window.cmbPurchVariant.clear()
        self.window.cmbExchVariant.clear()

        with session_scope() as session:
            svc = BillingService(session)
            variants = svc.search_variants("")
            low_stock = svc.list_low_stock_variants()
            default_cats = [
                "Saree",
                "Suit",
                "Shirt",
                "Jeans",
                "Kids Wear",
                "Fabric",
                "Jewellery",
                "Makeup",
                "Cosmetics",
                "Bangles",
                "Accessories",
                "Footwear",
            ]
            seen_cats = list(default_cats)
            seen_brands: list[str] = []
            for v in variants:
                c_name = (v.product.category or "").strip()
                if c_name and c_name not in seen_cats:
                    seen_cats.append(c_name)
                b_name = (v.product.brand or "").strip()
                if b_name and b_name not in seen_brands:
                    seen_brands.append(b_name)
            cur_cat = self.window.cmbInvCategory.currentText()
            self.window.cmbInvCategory.blockSignals(True)
            self.window.cmbInvCategory.clear()
            self.window.cmbInvCategory.addItems(seen_cats)
            if cur_cat:
                self.window.cmbInvCategory.setCurrentText(cur_cat)
            self.window.cmbInvCategory.blockSignals(False)
            self.brand_completer_model.setStringList(sorted(seen_brands))
            self.pos_suggestion_map.clear()
            suggestions: list[str] = []
            for row_idx, v in enumerate(variants):
                tbl.insertRow(row_idx)
                chk_item = QTableWidgetItem()
                chk_item.setFlags(
                    Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled
                )
                chk_item.setCheckState(Qt.CheckState.Unchecked)
                tbl.setItem(row_idx, 0, chk_item)

                stock_disp = (
                    str(int(v.stock_qty))
                    if v.stock_qty == int(v.stock_qty)
                    else f"{v.stock_qty:.2f}"
                )
                vals = [
                    str(v.id),
                    v.barcode,
                    v.product.name,
                    v.product.category,
                    f"{v.size} / {v.colour}",
                    v.product.unit_type,
                    f"{v.purchase_price:.2f}",
                    f"{v.selling_price:.2f}",
                    f"{v.product.gst_rate:.0f}%",
                    stock_disp,
                ]
                for col_idx, val in enumerate(vals, start=1):
                    tbl.setItem(row_idx, col_idx, QTableWidgetItem(val))
                label = f"{v.barcode} - {v.product.name} ({v.size}/{v.colour})"
                self.window.cmbPurchVariant.addItem(label, v.id)
                self.window.cmbExchVariant.addItem(label, v.id)
                sug = (
                    f"{v.barcode} | {v.product.name} ({v.size}/{v.colour}) "
                    f"- Rs.{v.selling_price:.2f} [Stock: {v.stock_qty:.2f} {v.product.unit_type}]"
                )
                self.pos_suggestion_map[sug] = v.id
                suggestions.append(sug)
            tbl.setSortingEnabled(True)
            self.pos_completer_model.setStringList(suggestions)

            if low_stock:
                names = ", ".join(
                    f"{v.product.name} ({v.size}/{v.colour}: {v.stock_qty})"
                    for v in low_stock[:5]
                )
                self.window.lblLowStockAlert.setText(
                    f"LOW STOCK ALERT ({len(low_stock)} items): {names}"
                )
            else:
                self.window.lblLowStockAlert.setText("Low Stock Alerts: All items stocked.")

        if not self.window.txtInvBarcode.text().strip():
            self.on_generate_barcode()

    def on_scan_inv_barcode(self) -> None:
        self.window.txtInvBarcode.clear()
        self.window.txtInvBarcode.setPlaceholderText("Scan barcode with scanner now...")
        self.window.txtInvBarcode.setFocus()

    def _find_duplicate_barcode(self, barcode_text: str) -> str | None:
        code = barcode_text.strip()
        if not code:
            return None
        with session_scope() as session:
            existing = next(
                (
                    v
                    for v in BillingService(session).search_variants(code)
                    if v.barcode.lower() == code.lower()
                ),
                None,
            )
            if existing:
                prod_name = existing.product.name if existing.product else f"Variant #{existing.id}"
                return (
                    f"Product barcode '{code}' already exists in product inventory "
                    f"for '{prod_name}' ({existing.size}/{existing.colour})."
                )
        return None

    def on_inv_barcode_scanned(self) -> None:
        dup_msg = self._find_duplicate_barcode(self.window.txtInvBarcode.text())
        if dup_msg:
            QMessageBox.warning(self.window, "Duplicate Product Barcode", dup_msg)
        else:
            self.window.txtInvSize.setFocus()

    def on_generate_barcode(self) -> None:
        with session_scope() as session:
            variants = BillingService(session).search_variants("")
            next_num = max((v.id for v in variants), default=0) + 1
            self.window.txtInvBarcode.setText(f"8901{next_num:06d}")

    def on_toggle_select_all_variants(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        tbl = self.window.tblVariants
        for row in range(tbl.rowCount()):
            item = tbl.item(row, 0)
            if item:
                item.setCheckState(state)

    def on_export_barcodes_excel(self) -> None:
        tbl = self.window.tblVariants
        selected_ids: list[int] = []
        for row in range(tbl.rowCount()):
            chk = tbl.item(row, 0)
            if chk and chk.checkState() == Qt.CheckState.Checked:
                id_item = tbl.item(row, 1)
                if id_item:
                    selected_ids.append(int(id_item.text()))

        if not selected_ids:
            QMessageBox.information(
                self.window,
                "Select Items",
                "Check at least one item in the table (or use 'Select All') to export barcodes.",
            )
            return

        path, _ = QFileDialog.getSaveFileName(
            self.window,
            "Export Barcodes for External Printer",
            "barcode_labels.xlsx",
            "Excel Workbook (*.xlsx)",
        )
        if not path:
            return

        from openpyxl import Workbook
        from openpyxl.styles import Font

        with session_scope() as session:
            all_variants = {v.id: v for v in BillingService(session).search_variants("")}
            wb = Workbook()
            ws = wb.active
            ws.title = "Barcode Labels"
            headers = [
                "Barcode",
                "SKU",
                "Product Name",
                "Category",
                "Brand",
                "Size",
                "Colour",
                "Unit",
                "MRP (INR)",
                "GST %",
                "Stock Qty",
            ]
            ws.append(headers)
            for cell in ws[1]:
                cell.font = Font(bold=True)

            for vid in selected_ids:
                v = all_variants.get(vid)
                if not v:
                    continue
                ws.append(
                    [
                        str(v.barcode),
                        v.product.sku,
                        v.product.name,
                        v.product.category,
                        v.product.brand or "",
                        v.size,
                        v.colour,
                        v.product.unit_type,
                        float(v.selling_price),
                        float(v.product.gst_rate),
                        float(v.stock_qty),
                    ]
                )
                ws[f"A{ws.max_row}"].number_format = "@"

            wb.save(path)

        QMessageBox.information(
            self.window,
            "Barcodes Exported",
            f"Exported {len(selected_ids)} item(s) to:\n{path}",
        )

    def on_inv_name_filter_changed(self, text: str) -> None:
        if self.editing_variant_id is not None:
            return
        q = text.strip().lower()
        tbl = self.window.tblVariants
        for row in range(tbl.rowCount()):
            name_item = tbl.item(row, 3)
            bc_item = tbl.item(row, 2)
            row_txt = f"{name_item.text() if name_item else ''} {bc_item.text() if bc_item else ''}".lower()
            tbl.setRowHidden(row, bool(q) and q not in row_txt)

    def _clear_variant_form(self) -> None:
        w = self.window
        self.editing_variant_id = None
        w.btnAddVariant.setVisible(True)
        w.btnUpdateVariant.setVisible(False)
        w.btnCancelVarEdit.setVisible(False)
        w.txtInvSku.clear()
        w.txtInvName.clear()
        w.txtInvBrand.clear()
        w.txtInvFabric.clear()
        w.txtInvUnit.setText("PCS")
        w.cmbInvGst.setCurrentIndex(0)
        w.txtInvBarcode.clear()
        w.txtInvSize.clear()
        w.txtInvColour.clear()
        w.spnInvCost.setValue(0.0)
        w.spnInvPrice.setValue(0.0)
        w.spnInvStock.setValue(0.0)

    def on_select_variant_row(self) -> None:
        row = self.window.tblVariants.currentRow()
        if row < 0:
            return
        id_item = self.window.tblVariants.item(row, 1)
        if not id_item:
            return
        variant_id = int(id_item.text())
        with session_scope() as session:
            variants = {v.id: v for v in BillingService(session).search_variants("")}
            v = variants.get(variant_id)
            if not v:
                return
            w = self.window
            self.editing_variant_id = v.id
            w.txtInvSku.setText(v.product.sku)
            w.txtInvName.setText(v.product.name)
            w.cmbInvCategory.setCurrentText(v.product.category)
            w.txtInvBrand.setText(v.product.brand or "")
            w.txtInvFabric.setText(v.product.fabric or "")
            w.txtInvUnit.setText(v.product.unit_type or "PCS")
            gst_label = f"GST: {int(v.product.gst_rate)}%"
            gst_idx = w.cmbInvGst.findText(gst_label)
            if gst_idx >= 0:
                w.cmbInvGst.setCurrentIndex(gst_idx)
            w.txtInvBarcode.setText(v.barcode)
            w.txtInvSize.setText(v.size)
            w.txtInvColour.setText(v.colour)
            w.spnInvCost.setValue(float(v.purchase_price))
            w.spnInvPrice.setValue(float(v.selling_price))
            w.spnInvStock.setValue(float(v.stock_qty))
            w.btnAddVariant.setVisible(False)
            w.btnUpdateVariant.setVisible(True)
            w.btnCancelVarEdit.setVisible(True)

    def on_update_variant(self) -> None:
        if not self.editing_variant_id:
            return
        if not self.window.txtInvName.text().strip():
            QMessageBox.warning(
                self.window, "Validation", "Please enter a Product Name."
            )
            return
        try:
            with session_scope() as session:
                BillingService(session).update_variant(
                    self.editing_variant_id,
                    sku=self.window.txtInvSku.text(),
                    name=self.window.txtInvName.text(),
                    category=self.window.cmbInvCategory.currentText().strip() or "General",
                    brand=self.window.txtInvBrand.text().strip(),
                    fabric=self.window.txtInvFabric.text().strip(),
                    unit_type=self.window.txtInvUnit.text().strip() or "PCS",
                    gst_rate=Decimal(
                        self.window.cmbInvGst.currentText()
                        .replace("GST:", "")
                        .replace("%", "")
                        .strip()
                        or "0"
                    ),
                    barcode=self.window.txtInvBarcode.text(),
                    size=self.window.txtInvSize.text() or "Free",
                    colour=self.window.txtInvColour.text() or "Default",
                    purchase_price=Decimal(str(self.window.spnInvCost.value())),
                    selling_price=Decimal(str(self.window.spnInvPrice.value())),
                    stock_qty=Decimal(str(self.window.spnInvStock.value())),
                )
            self._clear_variant_form()
            self.refresh_all()
            QMessageBox.information(
                self.window, "Product Updated", "Product details saved."
            )
        except Exception as exc:
            QMessageBox.warning(self.window, "Update Product", str(exc))

    def on_update_variant_stock(self) -> None:
        row = self.window.tblVariants.currentRow()
        if row < 0:
            QMessageBox.information(
                self.window, "Select Variant", "Select a product row in the table first."
            )
            return
        variant_id = int(self.window.tblVariants.item(row, 1).text())
        try:
            with session_scope() as session:
                updated = BillingService(session).update_variant_stock(
                    variant_id,
                    stock_qty=Decimal(str(self.window.spnInvStock.value())),
                    purchase_price=Decimal(str(self.window.spnInvCost.value())),
                    selling_price=Decimal(str(self.window.spnInvPrice.value())),
                )
                msg = (
                    f"Updated {updated.product.name} ({updated.size}/{updated.colour})\n"
                    f"New Stock: {updated.stock_qty} | MRP: Rs. {updated.selling_price:.2f}"
                )
            self.refresh_all()
            QMessageBox.information(self.window, "Stock Updated", msg)
        except Exception as exc:
            QMessageBox.warning(self.window, "Update Stock", str(exc))

    def on_delete_variant(self) -> None:
        row = self.window.tblVariants.currentRow()
        if row < 0:
            QMessageBox.information(
                self.window,
                "Select Product",
                "Please select a product row in the table to delete.",
            )
            return
        id_item = self.window.tblVariants.item(row, 1)
        name_item = self.window.tblVariants.item(row, 3)
        bc_item = self.window.tblVariants.item(row, 2)
        if not id_item:
            return
        vid = int(id_item.text())
        label = (
            f"{name_item.text()} ({bc_item.text()})"
            if name_item and bc_item
            else f"Product #{vid}"
        )
        reply = QMessageBox.question(
            self.window,
            "Confirm Delete Product",
            f"Delete {label} from inventory?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            with session_scope() as session:
                BillingService(session).delete_variant(vid)
            self.refresh_all()
            QMessageBox.information(
                self.window, "Product Deleted", f"Deleted {label}."
            )
        except Exception as exc:
            QMessageBox.warning(self.window, "Cannot Delete Product", str(exc))

    def on_add_variant(self) -> None:
        if not self.window.txtInvName.text().strip():
            QMessageBox.warning(
                self.window, "Validation", "Please enter a Product Name."
            )
            return
        try:
            with session_scope() as session:
                BillingService(session).create_product_with_variant(
                    sku=self.window.txtInvSku.text(),
                    name=self.window.txtInvName.text(),
                    category=self.window.cmbInvCategory.currentText().strip() or "General",
                    brand=self.window.txtInvBrand.text().strip(),
                    fabric=self.window.txtInvFabric.text().strip(),
                    unit_type=self.window.txtInvUnit.text().strip() or "PCS",
                    gst_rate=Decimal(
                        self.window.cmbInvGst.currentText()
                        .replace("GST:", "")
                        .replace("%", "")
                        .strip()
                        or "0"
                    ),
                    barcode=self.window.txtInvBarcode.text(),
                    size=self.window.txtInvSize.text() or "Free",
                    colour=self.window.txtInvColour.text() or "Default",
                    purchase_price=Decimal(str(self.window.spnInvCost.value())),
                    selling_price=Decimal(str(self.window.spnInvPrice.value())),
                    stock_qty=Decimal(str(self.window.spnInvStock.value())),
                )
            self._clear_variant_form()
            self.refresh_all()
        except Exception as exc:
            QMessageBox.warning(self.window, "Inventory", str(exc))

    def on_export_product_catalog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self.window,
            "Export Product Catalog (CSV)",
            "product_catalog.csv",
            "CSV Files (*.csv)",
        )
        if not path:
            return
        with session_scope() as session:
            csv_text = BillingService(session).export_product_catalog_csv()
        Path(path).write_text(csv_text, encoding="utf-8-sig")
        QMessageBox.information(
            self.window, "Catalog Exported", f"Product catalog saved to:\n{path}"
        )

    def on_import_product_catalog(self) -> None:
        from PySide6.QtWidgets import QInputDialog

        path, _ = QFileDialog.getOpenFileName(
            self.window,
            "Select Product Catalog CSV",
            "",
            "CSV Files (*.csv);;All Files (*)",
        )
        if not path:
            return
        mode_labels = [
            "Append (Insert New Only)",
            "Deduplicate & Insert / Update",
            "Full Load (Replace & Load)",
        ]
        choice, ok = QInputDialog.getItem(
            self.window,
            "Select Catalog Import Mode",
            "Choose how to import this catalog:",
            mode_labels,
            0,
            False,
        )
        if not ok or not choice:
            return
        mode_map = {
            "Append (Insert New Only)": "append",
            "Deduplicate & Insert / Update": "deduplicate",
            "Full Load (Replace & Load)": "full_load",
        }
        mode = mode_map.get(choice, "append")
        if mode == "full_load":
            ans = QMessageBox.question(
                self.window,
                "Confirm Full Load",
                "Full Load will remove all unused existing products before loading the CSV. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        try:
            csv_text = Path(path).read_text(encoding="utf-8-sig")
            with session_scope() as session:
                res = BillingService(session, actor="desktop").import_product_catalog_csv(
                    csv_text, mode=mode
                )
            self.refresh_all()
            QMessageBox.information(
                self.window,
                "Catalog Imported",
                f"Mode: {res['mode']}\n"
                f"Inserted: {res['inserted']}\n"
                f"Updated: {res['updated']}\n"
                f"Skipped: {res['skipped']}\n"
                f"Deleted: {res['deleted']}\n"
                f"Deduped in file: {res['deduped_in_file']}",
            )
        except Exception as exc:
            QMessageBox.warning(self.window, "Import Failed", str(exc))

    def on_print_barcode_label(self) -> None:
        tbl = self.window.tblVariants
        selected_ids: list[int] = []
        for row in range(tbl.rowCount()):
            chk = tbl.item(row, 0)
            if chk and chk.checkState() == Qt.CheckState.Checked:
                id_item = tbl.item(row, 1)
                if id_item:
                    selected_ids.append(int(id_item.text()))

        if not selected_ids:
            row = tbl.currentRow()
            if row >= 0 and tbl.item(row, 1):
                selected_ids.append(int(tbl.item(row, 1).text()))

        if not selected_ids:
            QMessageBox.information(
                self.window,
                "Select Products",
                "Check one or more products in the table (or select a row) to generate barcode PDF stickers.",
            )
            return

        with session_scope() as session:
            svc = BillingService(session)
            store = svc.get_store_settings()
            variants = {v.id: v for v in svc.search_variants("")}
            label_items: list[BarcodeLabelItem] = []
            for vid in selected_ids:
                v = variants.get(vid)
                if not v:
                    continue
                label_items.append(
                    BarcodeLabelItem(
                        manufacturer=v.product.brand or store.store_name,
                        product_name=v.product.name,
                        variant_info=f"{v.size}/{v.colour}",
                        sku=v.product.sku,
                        barcode=v.barcode or v.product.sku,
                        mrp=float(v.selling_price),
                        copies=max(1, int(v.stock_qty)) if v.stock_qty >= 1 else 1,
                    )
                )

        if not label_items:
            return
        dlg = BarcodeSheetDialog(
            label_items,
            store_name=store.store_name,
            store_sub=store.tagline or "",
            store_phone=store.phone or "",
            parent=self.window,
        )
        dlg.exec()

    # --- Purchases & Supplier Settlements ---
    def set_purchase_segment(self, mode: str) -> None:
        w = self.window
        is_pay = mode == "pay"
        w.frameNewPurchRow.setVisible(not is_pay)
        w.framePaySupRow.setVisible(is_pay)
        w.btnSegNewPurch.setProperty("active", not is_pay)
        w.btnSegPaySup.setProperty("active", is_pay)
        for btn in (w.btnSegNewPurch, w.btnSegPaySup):
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def refresh_purchases(self) -> None:
        self.window.cmbPurchSupplier.clear()
        self.window.cmbSupPaySupplier.clear()
        self.window.cmbSupRemSupplier.blockSignals(True)
        self.window.cmbSupRemSupplier.clear()
        tbl = self.window.tblPurchases
        tbl.setSortingEnabled(False)
        tbl.setRowCount(0)
        with session_scope() as session:
            svc = BillingService(session)
            for s in svc.list_suppliers():
                label = f"{s.name} (Owed: Rs. {s.balance_owed:.2f})"
                self.window.cmbPurchSupplier.addItem(label, s.id)
                self.window.cmbSupPaySupplier.addItem(label, s.id)
                self.window.cmbSupRemSupplier.addItem(label, s.id)
        self.window.cmbSupRemSupplier.blockSignals(False)
        self.on_supplier_reminder_selected()
        with session_scope() as session:
            svc = BillingService(session)
            for row_idx, p in enumerate(svc.list_purchases()):
                tbl.insertRow(row_idx)
                vals = [
                    p.purchase_number,
                    p.supplier.name,
                    p.purchase_date.isoformat(),
                    f"{p.input_gst_total:.2f}",
                    f"{p.grand_total:.2f}",
                    f"{p.balance_due:.2f}",
                ]
                for col_idx, val in enumerate(vals):
                    tbl.setItem(row_idx, col_idx, QTableWidgetItem(val))
        tbl.setSortingEnabled(True)
        self.refresh_supplier_payments()

    def refresh_supplier_payments(self) -> None:
        tbl = self.window.tblSupplierPayments
        tbl.setSortingEnabled(False)
        tbl.setRowCount(0)
        q = self.window.txtSupPaySearch.text().strip().lower()
        with session_scope() as session:
            rows = BillingService(session).list_supplier_payments()
            row_idx = 0
            for r in rows:
                haystack = (
                    f"{r.voucher_number} {r.payment_date.isoformat()} {r.supplier.name} "
                    f"{r.payment_mode} {r.reference_no or ''} {r.notes or ''}"
                ).lower()
                if q and q not in haystack:
                    continue
                tbl.insertRow(row_idx)
                vals = [
                    r.voucher_number,
                    r.payment_date.isoformat(),
                    r.supplier.name,
                    r.payment_mode,
                    r.reference_no or "",
                    f"{r.amount:.2f}",
                    f"{r.balance_after:.2f}",
                    r.notes or "",
                ]
                for col_idx, val in enumerate(vals):
                    tbl.setItem(row_idx, col_idx, QTableWidgetItem(val))
                row_idx += 1
        tbl.setSortingEnabled(True)

    def on_record_supplier_payment(self) -> None:
        sup_id = self.window.cmbSupPaySupplier.currentData()
        if not sup_id:
            return
        amount = Decimal(str(self.window.spnSupPayAmount.value()))
        qdate = self.window.dateSupPay.date()
        pay_date = date(qdate.year(), qdate.month(), qdate.day())
        try:
            with session_scope() as session:
                BillingService(session).record_supplier_payment(
                    int(sup_id),
                    amount,
                    payment_date=pay_date,
                    payment_mode=self.window.cmbSupPayMode.currentText(),
                    reference_no=self.window.txtSupPayRef.text(),
                    notes=self.window.txtSupPayNotes.text(),
                )
            self.window.spnSupPayAmount.setValue(0.0)
            self.window.txtSupPayRef.clear()
            self.window.txtSupPayNotes.clear()
            self.refresh_all()
            QMessageBox.information(
                self.window,
                "Settlement Recorded",
                "Wholesaler payment saved and tracked.",
            )
        except Exception as exc:
            QMessageBox.warning(self.window, "Supplier Settlement", str(exc))

    def on_supplier_reminder_selected(self) -> None:
        sup_id = self.window.cmbSupRemSupplier.currentData()
        if not sup_id:
            return
        with session_scope() as session:
            sup = {s.id: s for s in BillingService(session).list_suppliers()}.get(int(sup_id))
            if not sup:
                return
            w = self.window
            w.chkSupReminderEnabled.setChecked(bool(getattr(sup, "payment_reminder_enabled", True)))
            s_days = getattr(sup, "payment_reminder_days", None)
            w.spnSupReminderDays.setValue(int(s_days) if s_days is not None else -1)
            next_dt = getattr(sup, "next_reminder_date", None)
            if next_dt is not None:
                w.chkSupUseNextDate.setChecked(True)
                w.dateSupNextReminder.setEnabled(True)
                w.dateSupNextReminder.setDate(QDate(next_dt.year, next_dt.month, next_dt.day))
            else:
                w.chkSupUseNextDate.setChecked(False)
                w.dateSupNextReminder.setEnabled(False)
                w.dateSupNextReminder.setDate(QDate.currentDate())
            w.txtSupReminderNote.setText(getattr(sup, "reminder_note", None) or "")

    def on_save_supplier_reminder(self) -> None:
        sup_id = self.window.cmbSupRemSupplier.currentData()
        if not sup_id:
            return
        w = self.window
        raw_days = w.spnSupReminderDays.value()
        rem_days = None if raw_days < 0 else int(raw_days)
        next_dt = w.dateSupNextReminder.date().toPython() if w.chkSupUseNextDate.isChecked() else None
        with session_scope() as session:
            BillingService(session).update_supplier_reminder(
                int(sup_id),
                payment_reminder_enabled=w.chkSupReminderEnabled.isChecked(),
                payment_reminder_days=rem_days,
                next_reminder_date=next_dt,
                reminder_note=w.txtSupReminderNote.text().strip(),
                clear_next_date=not w.chkSupUseNextDate.isChecked(),
            )
        self.refresh_all()
        QMessageBox.information(self.window, "Saved", "Supplier payment reminder saved.")

    def on_record_purchase(self) -> None:
        sup_id = self.window.cmbPurchSupplier.currentData()
        var_id = self.window.cmbPurchVariant.currentData()
        if not sup_id or not var_id:
            return
        try:
            with session_scope() as session:
                BillingService(session).create_purchase(
                    supplier_id=int(sup_id),
                    supplier_invoice_no=self.window.txtPurchInvNo.text(),
                    lines=[
                        PurchaseLineInput(
                            variant_id=int(var_id),
                            quantity=Decimal(str(self.window.spnPurchQty.value())),
                            unit_cost=Decimal(str(self.window.spnPurchCost.value())),
                        )
                    ],
                    amount_paid=Decimal(str(self.window.spnPurchPaid.value())),
                )
            self.refresh_all()
        except Exception as exc:
            QMessageBox.critical(self.window, "Purchase Error", str(exc))

    # --- Returns & Exchange ---
    def set_return_segment(self, mode: str) -> None:
        w = self.window
        is_multi = mode == "multi"
        self.return_multi_mode = is_multi
        w.frameRetMultiBox.setVisible(is_multi)
        w.btnAddRetLine.setVisible(is_multi)
        w.btnSegRetSingle.setProperty("active", not is_multi)
        w.btnSegRetMulti.setProperty("active", is_multi)
        for btn in (w.btnSegRetSingle, w.btnSegRetMulti):
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if not is_multi:
            self.return_cart_lines.clear()
            w.tblRetCart.setRowCount(0)

    def on_add_return_line(self) -> None:
        inv_id = self.window.cmbRetInvoice.currentData()
        ret_var_id = self.window.cmbRetVariant.currentData()
        exch_var_id = self.window.cmbExchVariant.currentData()
        if not ret_var_id:
            return
        action_type = self.window.cmbRetType.currentText()
        qty = Decimal(str(int(self.window.spnRetQty.value())))
        if inv_id:
            with session_scope() as session:
                svc = BillingService(session)
                remaining = svc.get_remaining_return_qty(int(inv_id), int(ret_var_id))
            already_in_cart = sum(
                (l.quantity for l in self.return_cart_lines if l.returned_variant_id == int(ret_var_id)),
                Decimal("0.00"),
            )
            avail = remaining - already_in_cart
            if avail <= 0:
                QMessageBox.warning(
                    self.window,
                    "Already Returned",
                    "This product has already been fully returned on the selected invoice.",
                )
                return
            if qty > avail:
                QMessageBox.warning(
                    self.window,
                    "Quantity Exceeds Remaining",
                    f"Only {avail} remaining to return for this item on the selected invoice.",
                )
                return
        self.return_cart_lines.append(
            ReturnLineInput(
                returned_variant_id=int(ret_var_id),
                quantity=qty,
                action_type=action_type,
                exchange_variant_id=int(exch_var_id)
                if action_type == "EXCHANGE" and exch_var_id
                else None,
            )
        )
        tbl = self.window.tblRetCart
        row_idx = tbl.rowCount()
        tbl.insertRow(row_idx)
        ret_txt = self.window.cmbRetVariant.currentText()
        ex_txt = (
            self.window.cmbExchVariant.currentText()
            if action_type == "EXCHANGE"
            else "-"
        )
        for c_idx, val in enumerate([ret_txt, str(int(qty)), action_type, ex_txt]):
            tbl.setItem(row_idx, c_idx, QTableWidgetItem(val))

    def refresh_ret_invoice_variants(self) -> None:
        self.window.cmbRetVariant.clear()
        inv_id = self.window.cmbRetInvoice.currentData()
        if not inv_id:
            return
        with session_scope() as session:
            svc = BillingService(session)
            inv = svc.get_invoice(int(inv_id))
            if not inv:
                return
            udhaar_bal = inv.customer.udhaar_balance if inv.customer else Decimal("0.00")
            if udhaar_bal > 0:
                self.window.chkRetDeductUdhaar.setText(
                    f"Deduct refund/diff from Udhaar (Bal: Rs. {udhaar_bal:.2f}) — uncheck for Cash Refund"
                )
                self.window.chkRetDeductUdhaar.setEnabled(True)
                self.window.chkRetDeductUdhaar.setChecked(True)
            else:
                self.window.chkRetDeductUdhaar.setText(
                    "No Udhaar pending — Full Cash Refund"
                )
                self.window.chkRetDeductUdhaar.setChecked(False)
                self.window.chkRetDeductUdhaar.setEnabled(False)
            seen_variants: set[int] = set()
            for item in inv.items:
                if item.variant_id in seen_variants or not item.variant:
                    continue
                seen_variants.add(item.variant_id)
                v = item.variant
                rem = svc.get_remaining_return_qty(inv.id, v.id)
                status = (
                    f"Rem: {int(rem)}/{int(item.quantity)}"
                    if rem > 0
                    else "Already Returned"
                )
                self.window.cmbRetVariant.addItem(
                    f"{v.barcode} - {v.product.name} ({v.size}/{v.colour}) [{status}]",
                    v.id,
                )

    def refresh_returns(self) -> None:
        self.window.cmbRetInvoice.blockSignals(True)
        try:
            self.window.cmbRetInvoice.clear()
            self.window.cmbPosEditInvoice.clear()
            tbl = self.window.tblReturns
            tbl.setSortingEnabled(False)
            tbl.setRowCount(0)
            with session_scope() as session:
                svc = BillingService(session)
                for inv in svc.list_invoices():
                    label = f"{inv.invoice_number} - {inv.customer.name}"
                    self.window.cmbRetInvoice.addItem(label, inv.id)
                    self.window.cmbPosEditInvoice.addItem(label, inv.id)
                for row_idx, r in enumerate(svc.list_sales_returns()):
                    tbl.insertRow(row_idx)
                    details = "; ".join(
                        f"{it.action_type}: {it.variant.product.name if it.variant else it.variant_id}"
                        + (
                            f" -> {it.exchange_variant.product.name}"
                            if it.exchange_variant
                            else ""
                        )
                        for it in r.items
                    )
                    vals = [
                        str(r.id),
                        r.return_number,
                        r.invoice.invoice_number,
                        r.customer.name,
                        r.return_type,
                        details,
                        f"{r.refund_credit_amount:.2f}",
                    ]
                    for col_idx, val in enumerate(vals):
                        tbl.setItem(row_idx, col_idx, QTableWidgetItem(val))
            tbl.setSortingEnabled(True)
        finally:
            self.window.cmbRetInvoice.blockSignals(False)
        self.refresh_ret_invoice_variants()

    def on_process_return(self) -> None:
        if self._processing_return:
            return
        inv_id = self.window.cmbRetInvoice.currentData()
        if not inv_id:
            QMessageBox.warning(
                self.window, "Select Invoice", "Please select an invoice first."
            )
            return
        if self.return_multi_mode and not self.return_cart_lines:
            QMessageBox.warning(
                self.window,
                "Empty Return Cart",
                "Please click '+ Add Line' to add at least one item before saving.",
            )
            return
        self._processing_return = True
        self.window.btnProcessReturn.setEnabled(False)
        deduct_udhaar = self.window.chkRetDeductUdhaar.isChecked()
        try:
            with session_scope() as session:
                svc = BillingService(session)
                if self.return_multi_mode and self.return_cart_lines:
                    ret = svc.create_multi_sales_return(
                        invoice_id=int(inv_id),
                        lines=self.return_cart_lines,
                        deduct_from_udhaar=deduct_udhaar,
                    )
                else:
                    ret_var_id = self.window.cmbRetVariant.currentData()
                    exch_var_id = self.window.cmbExchVariant.currentData()
                    if not ret_var_id:
                        QMessageBox.warning(
                            self.window,
                            "Select Item",
                            "Please select an item to return.",
                        )
                        return
                    ret = svc.create_sales_return(
                        invoice_id=int(inv_id),
                        returned_variant_id=int(ret_var_id),
                        quantity=Decimal(str(self.window.spnRetQty.value())),
                        return_type=self.window.cmbRetType.currentText(),
                        exchange_variant_id=int(exch_var_id) if exch_var_id else None,
                        deduct_from_udhaar=deduct_udhaar,
                    )
                ret_id = ret.id
            self.return_cart_lines.clear()
            self.window.tblRetCart.setRowCount(0)
            self.refresh_all()
            self._open_return_bill_preview(ret_id)
        except ValueError as exc:
            QMessageBox.warning(self.window, "Return Error", str(exc))
        except Exception as exc:
            QMessageBox.critical(self.window, "Return Error", str(exc))
        finally:
            self._processing_return = False
            self.window.btnProcessReturn.setEnabled(True)

    def on_print_return_bill(self) -> None:
        row = self.window.tblReturns.currentRow()
        if row < 0:
            QMessageBox.information(
                self.window, "Print Return Bill", "Select a return/exchange row first."
            )
            return
        ret_id = int(self.window.tblReturns.item(row, 0).text())
        self._open_return_bill_preview(ret_id)

    def _open_return_bill_preview(self, return_id: int) -> None:
        with session_scope() as session:
            svc = BillingService(session)
            ret = svc.get_sales_return(return_id)
            if not ret:
                return
            store = svc.get_store_settings()
            html = format_return_bill_html(ret, store=store)
            paper = store.paper_size
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setPageSize(
            QPageSize(
                QPageSize.PageSizeId.A4 if "A4" in paper else QPageSize.PageSizeId.A5
            )
        )
        doc = QTextDocument()
        doc.setHtml(html)
        dlg = QPrintPreviewDialog(printer, self.window)
        dlg.setWindowTitle("Return & Exchange Bill Preview")
        dlg.paintRequested.connect(doc.print_)
        dlg.exec()

    # --- Customers & Udhaar ---
    def set_customer_segment(self, mode: str) -> None:
        w = self.window
        is_settle = mode == "settle"
        w.frameAddCustRow.setVisible(not is_settle)
        w.frameCustReminderRow.setVisible(not is_settle)
        w.frameSettleUdhaarRow.setVisible(is_settle)
        w.btnSegAddCust.setProperty("active", not is_settle)
        w.btnSegSettleUdhaar.setProperty("active", is_settle)
        for btn in (w.btnSegAddCust, w.btnSegSettleUdhaar):
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def on_customer_suggestion_selected(self, text: str) -> None:
        cust_id = self.cust_suggestion_map.get(text)
        if not cust_id:
            return
        self.selected_udhaar_customer_id = cust_id
        with session_scope() as session:
            customers = {c.id: c for c in BillingService(session).list_customers()}
            c = customers.get(cust_id)
            if c:
                self.window.spnUdhaarPay.setValue(float(c.udhaar_balance))

    def on_select_customer_row(self) -> None:
        row = self.window.tblCustomers.currentRow()
        if row < 0:
            return
        id_item = self.window.tblCustomers.item(row, 0)
        if id_item:
            self.load_customer_for_edit(int(id_item.text()), switch_segment=False)

    def load_customer_for_edit(
        self, customer_id: int, *, switch_segment: bool = True
    ) -> None:
        with session_scope() as session:
            customers = {c.id: c for c in BillingService(session).list_customers()}
            c = customers.get(customer_id)
            if not c:
                return
            self.editing_customer_id = c.id
            self.selected_udhaar_customer_id = c.id
            w = self.window
            w.txtCustName.setText(c.name)
            w.txtCustPhone.setText(c.phone)
            w.txtCustGstin.setText(c.gstin or "")
            w.spnCustOpeningUdhaar.setValue(float(c.udhaar_balance))
            w.chkCustReminderEnabled.setChecked(bool(getattr(c, "udhaar_reminder_enabled", True)))
            cust_days = getattr(c, "udhaar_reminder_days", None)
            w.spnCustReminderDays.setValue(int(cust_days) if cust_days is not None else -1)
            next_dt = getattr(c, "next_reminder_date", None)
            if next_dt is not None:
                w.chkCustUseNextDate.setChecked(True)
                w.dateCustNextReminder.setDate(QDate(next_dt.year, next_dt.month, next_dt.day))
            else:
                w.chkCustUseNextDate.setChecked(False)
                w.dateCustNextReminder.setDate(QDate.currentDate())
            w.txtCustReminderNote.setText(getattr(c, "reminder_note", None) or "")
            w.lblCustEditingBanner.setText(f"Editing: {c.name} (#{c.id})")
            w.btnAddCustomer.setVisible(False)
            w.btnUpdateCustomer.setVisible(True)
            w.btnDeleteCustomer.setVisible(True)
            w.btnCancelCustEdit.setVisible(True)
            w.txtCustSettleSearch.setText(f"{c.name} ({c.phone})")
            w.spnUdhaarPay.setValue(float(c.udhaar_balance))
            if switch_segment:
                self.set_customer_segment("add")

    def refresh_customers(self) -> None:
        prev_pos_cust_id = self.window.cmbPosCustomer.currentData()
        pos_q = self.window.txtPosCustSearch.text().strip().lower()
        self.window.cmbPosCustomer.clear()
        tbl = self.window.tblCustomers
        tbl.setSortingEnabled(False)
        tbl.setRowCount(0)
        self.cust_suggestion_map.clear()
        suggestions: list[str] = []
        search_q = self.window.txtCustTableSearch.text().strip().lower()
        with session_scope() as session:
            row_idx = 0
            for c in BillingService(session).list_customers():
                if not pos_q or pos_q in f"{c.name} {c.phone}".lower():
                    self.window.cmbPosCustomer.addItem(f"{c.name} ({c.phone})", c.id)
                sug = f"{c.name} ({c.phone}) - Udhaar: Rs.{c.udhaar_balance:.2f}"
                self.cust_suggestion_map[sug] = c.id
                suggestions.append(sug)
                if search_q and search_q not in f"{c.name} {c.phone}".lower():
                    continue
                tbl.insertRow(row_idx)
                rem_on = bool(getattr(c, "udhaar_reminder_enabled", True))
                rem_days = getattr(c, "udhaar_reminder_days", None)
                next_dt = getattr(c, "next_reminder_date", None)
                if not rem_on:
                    rem_txt = "Off"
                elif next_dt:
                    rem_txt = f"Next: {next_dt.isoformat()}"
                elif rem_days is not None:
                    rem_txt = f"On ({rem_days}d)"
                else:
                    rem_txt = "On (Default)"
                vals = [
                    str(c.id),
                    c.name,
                    c.phone,
                    f"{c.udhaar_balance:.2f}",
                    f"{c.store_credit_balance:.2f}",
                    rem_txt,
                ]
                for col_idx, val in enumerate(vals):
                    tbl.setItem(row_idx, col_idx, QTableWidgetItem(val))
                act_box = QWidget()
                act_lay = QHBoxLayout(act_box)
                act_lay.setContentsMargins(4, 2, 4, 2)
                act_lay.setSpacing(6)
                btn_edit = QPushButton("Edit")
                btn_edit.setObjectName("btnTableEdit")
                btn_edit.setFixedSize(56, 26)
                btn_edit.clicked.connect(
                    lambda _=False, cid=c.id: self.load_customer_for_edit(cid)
                )
                btn_del = QPushButton("Delete")
                btn_del.setObjectName("btnTableDelete")
                btn_del.setFixedSize(60, 26)
                btn_del.clicked.connect(
                    lambda _=False, cid=c.id: self.on_delete_customer(cid)
                )
                act_lay.addWidget(btn_edit)
                act_lay.addWidget(btn_del)
                tbl.setCellWidget(row_idx, 6, act_box)
                row_idx += 1
        tbl.setColumnWidth(6, 134)
        hdr = tbl.horizontalHeader()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(1, hdr.ResizeMode.Stretch)
        hdr.setSectionResizeMode(6, hdr.ResizeMode.Fixed)
        tbl.setSortingEnabled(True)
        if prev_pos_cust_id is not None:
            idx = self.window.cmbPosCustomer.findData(prev_pos_cust_id)
            if idx >= 0:
                self.window.cmbPosCustomer.setCurrentIndex(idx)
        self.cust_completer_model.setStringList(suggestions)
        self.refresh_udhaar_history()

    def refresh_udhaar_history(self, customer_id: int | None = None) -> None:
        tbl = self.window.tblUdhaarHistory
        tbl.setSortingEnabled(False)
        tbl.setRowCount(0)
        hist_q = self.window.txtUdhaarHistSearch.text().strip().lower()
        hist_suggestions: list[str] = []
        with session_scope() as session:
            rows = BillingService(session).list_udhaar_payments(customer_id)
            row_idx = 0
            for r in rows:
                hist_suggestions.append(
                    f"{r.receipt_number} | {r.customer.name} | {r.payment_date.isoformat()} | {r.payment_mode}"
                )
                haystack = (
                    f"{r.receipt_number} {r.payment_date.isoformat()} "
                    f"{r.customer.name} {r.payment_mode} {r.notes or ''}"
                ).lower()
                if hist_q and hist_q not in haystack:
                    continue
                tbl.insertRow(row_idx)
                vals = [
                    r.receipt_number,
                    r.payment_date.isoformat(),
                    r.customer.name,
                    r.payment_mode,
                    f"{r.amount:.2f}",
                    f"{r.balance_after:.2f}",
                    r.notes or "",
                ]
                for col_idx, val in enumerate(vals):
                    tbl.setItem(row_idx, col_idx, QTableWidgetItem(val))
                row_idx += 1
        tbl.setSortingEnabled(True)
        self.udhaar_hist_completer_model.setStringList(hist_suggestions)

    def _read_customer_reminder_inputs(self) -> tuple[bool, int | None, date | None, str]:
        w = self.window
        rem_enabled = w.chkCustReminderEnabled.isChecked()
        raw_days = w.spnCustReminderDays.value()
        rem_days = None if raw_days < 0 else int(raw_days)
        next_dt = w.dateCustNextReminder.date().toPython() if w.chkCustUseNextDate.isChecked() else None
        rem_note = w.txtCustReminderNote.text().strip()
        return rem_enabled, rem_days, next_dt, rem_note

    def _clear_customer_form(self) -> None:
        w = self.window
        self.editing_customer_id = None
        w.lblCustEditingBanner.setText("Mode: Adding New Customer")
        w.btnAddCustomer.setVisible(True)
        w.btnUpdateCustomer.setVisible(False)
        w.btnDeleteCustomer.setVisible(False)
        w.btnCancelCustEdit.setVisible(False)
        w.txtCustName.clear()
        w.txtCustPhone.clear()
        w.txtCustGstin.clear()
        w.spnCustOpeningUdhaar.setValue(0.0)
        w.chkCustReminderEnabled.setChecked(True)
        w.spnCustReminderDays.setValue(-1)
        w.chkCustUseNextDate.setChecked(False)
        w.dateCustNextReminder.setEnabled(False)
        w.dateCustNextReminder.setDate(QDate.currentDate())
        w.txtCustReminderNote.clear()

    def on_delete_customer(self, customer_id: int | None = None) -> None:
        cid = customer_id if customer_id is not None else self.editing_customer_id
        if not cid:
            QMessageBox.information(
                self.window,
                "Select Customer",
                "Select a customer to delete.",
            )
            return
        with session_scope() as session:
            cust = next(
                (c for c in BillingService(session).list_customers() if c.id == cid),
                None,
            )
            label = f"{cust.name} ({cust.phone})" if cust else f"Customer #{cid}"
            udhaar_note = (
                f"\nPending Udhaar: Rs. {cust.udhaar_balance:.2f}"
                if cust and cust.udhaar_balance > 0
                else ""
            )
        reply = QMessageBox.question(
            self.window,
            "Confirm Delete Customer",
            f"Delete {label}?{udhaar_note}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            with session_scope() as session:
                BillingService(session).delete_customer(int(cid))
            if self.editing_customer_id == cid:
                self._clear_customer_form()
            if self.selected_udhaar_customer_id == cid:
                self.selected_udhaar_customer_id = None
            self.refresh_all()
            QMessageBox.information(
                self.window, "Customer Deleted", f"Deleted {label}."
            )
        except Exception as exc:
            QMessageBox.warning(self.window, "Cannot Delete Customer", str(exc))

    def on_add_customer(self) -> None:
        name = self.window.txtCustName.text().strip()
        phone = self.window.txtCustPhone.text().strip()
        if not name or not phone:
            QMessageBox.warning(self.window, "Validation", "Name and Mobile are required.")
            return
        rem_enabled, rem_days, next_dt, rem_note = self._read_customer_reminder_inputs()
        with session_scope() as session:
            BillingService(session).create_customer(
                name=name,
                phone=phone,
                gstin=self.window.txtCustGstin.text(),
                opening_udhaar=Decimal(str(self.window.spnCustOpeningUdhaar.value())),
                udhaar_reminder_enabled=rem_enabled,
                udhaar_reminder_days=rem_days,
                next_reminder_date=next_dt,
                reminder_note=rem_note,
            )
        self._clear_customer_form()
        self.refresh_all()

    def on_update_customer(self) -> None:
        if not self.editing_customer_id:
            QMessageBox.information(
                self.window,
                "Edit Customer",
                "Click 'Edit' on a customer row in the table first.",
            )
            return
        name = self.window.txtCustName.text().strip()
        phone = self.window.txtCustPhone.text().strip()
        if not name or not phone:
            QMessageBox.warning(self.window, "Validation", "Name and Mobile are required.")
            return
        rem_enabled, rem_days, next_dt, rem_note = self._read_customer_reminder_inputs()
        try:
            with session_scope() as session:
                svc = BillingService(session)
                svc.update_customer(
                    self.editing_customer_id,
                    name=name,
                    phone=phone,
                    gstin=self.window.txtCustGstin.text(),
                    udhaar_balance=Decimal(str(self.window.spnCustOpeningUdhaar.value())),
                )
                svc.update_customer_reminder(
                    self.editing_customer_id,
                    udhaar_reminder_enabled=rem_enabled,
                    udhaar_reminder_days=rem_days,
                    next_reminder_date=next_dt,
                    reminder_note=rem_note,
                    clear_next_date=not self.window.chkCustUseNextDate.isChecked(),
                )
            self._clear_customer_form()
            self.refresh_all()
            QMessageBox.information(self.window, "Updated", "Customer details updated.")
        except Exception as exc:
            QMessageBox.warning(self.window, "Customer Update", str(exc))

    def on_save_customer_reminder(self) -> None:
        cust_id = self.editing_customer_id
        if cust_id is None:
            row = self.window.tblCustomers.currentRow()
            if row >= 0 and self.window.tblCustomers.item(row, 0):
                cust_id = int(self.window.tblCustomers.item(row, 0).text())
        if cust_id is None:
            QMessageBox.information(
                self.window,
                "Select Customer",
                "Select or click 'Edit' on a customer row first.",
            )
            return
        rem_enabled, rem_days, next_dt, rem_note = self._read_customer_reminder_inputs()
        with session_scope() as session:
            BillingService(session).update_customer_reminder(
                cust_id,
                udhaar_reminder_enabled=rem_enabled,
                udhaar_reminder_days=rem_days,
                next_reminder_date=next_dt,
                reminder_note=rem_note,
                clear_next_date=not self.window.chkCustUseNextDate.isChecked(),
            )
        self.refresh_all()
        QMessageBox.information(self.window, "Saved", "Customer-level Udhaar reminder saved.")

    def on_pay_udhaar(self) -> None:
        cust_id = self.selected_udhaar_customer_id
        if cust_id is None:
            text = self.window.txtCustSettleSearch.text().strip()
            cust_id = self.cust_suggestion_map.get(text)
        if cust_id is None:
            row = self.window.tblCustomers.currentRow()
            if row >= 0:
                cust_id = int(self.window.tblCustomers.item(row, 0).text())
        if cust_id is None:
            QMessageBox.information(
                self.window,
                "Udhaar",
                "Search and select a customer (or click a row) first.",
            )
            return
        amount = Decimal(str(self.window.spnUdhaarPay.value()))
        qdate = self.window.dateUdhaarPay.date()
        pay_date = date(qdate.year(), qdate.month(), qdate.day())
        mode = self.window.cmbUdhaarMode.currentText()
        notes = self.window.txtUdhaarNotes.text()
        try:
            with session_scope() as session:
                BillingService(session).record_udhaar_payment(
                    cust_id,
                    amount,
                    payment_date=pay_date,
                    payment_mode=mode,
                    notes=notes,
                )
            self.window.txtCustSettleSearch.clear()
            self.window.txtUdhaarNotes.clear()
            self.selected_udhaar_customer_id = None
            self.refresh_all()
        except Exception as exc:
            QMessageBox.critical(self.window, "Udhaar Error", str(exc))

    # --- Reports ---
    def refresh_reports(self) -> None:
        with session_scope() as session:
            rep = ReportsService(session)
            daily = rep.daily_sales_summary()
            profit = rep.profit_report()
            period_rows = rep.profit_by_period()
            trend_rows = rep.profit_trend_by_day(14)
            prod_rows = rep.product_revenue_profit_report()
            gst = rep.gst_reports()
            vel = rep.item_velocity_report()
            cat_brand = rep.category_brand_sales()

        lines = [
            "=== DAILY SALES & CASH IN HAND ===",
            json.dumps({k: str(v) for k, v in daily.items()}, indent=2),
            "\n=== PROFIT REPORT (SELLING vs PURCHASE COST) ===",
            json.dumps({k: str(v) for k, v in profit.items()}, indent=2),
            "\n=== PERIOD BREAKDOWN (DAY / WEEK / MONTH) ===",
            json.dumps(period_rows, default=str, indent=2),
            "\n=== GSTR-1 & GSTR-3B SUMMARY ===",
            json.dumps(gst, default=str, indent=2),
            "\n=== CATEGORY & BRAND SALES ===",
            json.dumps(cat_brand, default=str, indent=2),
            "\n=== TOP SELLING & DEAD STOCK ===",
            json.dumps(vel, default=str, indent=2),
        ]
        self.window.txtReportsOutput.setPlainText("\n".join(lines))
        self.window.lblKpiSalesVal.setText(f"Rs. {daily['total_sales']:.2f}")
        self.window.lblKpiCashVal.setText(f"Rs. {daily['cash_in_hand']:.2f}")
        self.window.lblKpiProfitVal.setText(f"Rs. {profit['gross_profit']:.2f}")
        net_gst = gst["gstr3b"]["net_gst_payable"]  # type: ignore[index]
        self.window.lblKpiGstVal.setText(f"Rs. {net_gst:.2f}")

        week_row = next((r for r in period_rows if "Week" in str(r["period"])), {})
        month_row = next((r for r in period_rows if "Month" in str(r["period"])), {})
        all_row = next((r for r in period_rows if "All Time" in str(r["period"])), {})
        self.window.lblKpiWeekProfitVal.setText(
            f"Rs. {float(week_row.get('actual_profit', 0.0)):.2f}"
        )
        self.window.lblKpiMonthProfitVal.setText(
            f"Rs. {float(month_row.get('actual_profit', 0.0)):.2f}"
        )
        self.window.lblKpiTotalRevVal.setText(
            f"Rs. {float(profit['net_revenue']):.2f}"
        )
        self.window.lblKpiMarginVal.setText(
            f"{float(all_row.get('margin_pct', 0.0)):.2f}%"
        )

        # Populate Product Revenue & Profit Table
        tbl_prod = self.window.tblRepProductProfit
        tbl_prod.setSortingEnabled(False)
        tbl_prod.setRowCount(0)
        for row_idx, r in enumerate(prod_rows):
            tbl_prod.insertRow(row_idx)
            vals = [
                str(r["barcode"]),
                str(r["name"]),
                str(r["category"]),
                f"{float(r['cost_price']):.2f}",
                f"{float(r['selling_price']):.2f}",
                f"{float(r['qty_sold']):.2f}",
                f"{float(r['net_revenue']):.2f}",
                f"{float(r['total_cost']):.2f}",
                f"{float(r['actual_profit']):.2f}",
                f"{float(r['margin_pct']):.2f}%",
            ]
            for col_idx, val in enumerate(vals):
                tbl_prod.setItem(row_idx, col_idx, QTableWidgetItem(val))
        tbl_prod.setSortingEnabled(True)

        # Populate Day / Week / Month Period Table
        tbl_per = self.window.tblRepPeriodProfit
        tbl_per.setRowCount(0)
        for row_idx, r in enumerate(period_rows):
            tbl_per.insertRow(row_idx)
            vals = [
                str(r["period"]),
                str(r["bill_count"]),
                f"{float(r['net_revenue']):.2f}",
                f"{float(r['total_cost']):.2f}",
                f"{float(r['actual_profit']):.2f}",
                f"{float(r['margin_pct']):.2f}%",
            ]
            for col_idx, val in enumerate(vals):
                tbl_per.setItem(row_idx, col_idx, QTableWidgetItem(val))

        # Populate Revenue vs Actual Profit Chart (14 Days)
        chart = QChart()
        chart.setTheme(QChart.ChartTheme.ChartThemeLight)
        chart.setAnimationOptions(QChart.AnimationOption.SeriesAnimations)
        chart.setBackgroundVisible(True)
        chart.setBackgroundBrush(QBrush(QColor("#FFFFFF")))
        chart.setPlotAreaBackgroundVisible(True)
        chart.setPlotAreaBackgroundBrush(QBrush(QColor("#FFFFFF")))
        chart.setMargins(QMargins(6, 10, 6, 6))
        rev_set = QBarSet("Net Revenue")
        rev_set.setColor(QColor("#2563EB"))
        prof_set = QBarSet("Actual Profit")
        prof_set.setColor(QColor("#10B981"))
        cats: list[str] = []
        rev_vals: list[float] = []
        prof_vals: list[float] = []
        max_val = 100.0
        for pt in trend_rows:
            cats.append(str(pt["label"]))
            rv = float(pt["revenue"])
            pv = float(pt["profit"])
            rev_vals.append(rv)
            prof_vals.append(pv)
            rev_set.append(rv)
            prof_set.append(pv)
            max_val = max(max_val, rv, pv)
        rev_set.hovered.connect(
            lambda status, idx, cs=cats, vs=rev_vals: QToolTip.showText(
                QCursor.pos(), f"{cs[idx]} — Net Revenue: Rs. {vs[idx]:,.2f}"
            )
            if status and 0 <= idx < len(cs)
            else QToolTip.hideText()
        )
        prof_set.hovered.connect(
            lambda status, idx, cs=cats, vs=prof_vals: QToolTip.showText(
                QCursor.pos(), f"{cs[idx]} — Actual Profit: Rs. {vs[idx]:,.2f}"
            )
            if status and 0 <= idx < len(cs)
            else QToolTip.hideText()
        )
        series = QBarSeries(chart)
        series.append(rev_set)
        series.append(prof_set)
        chart.addSeries(series)
        axis_x = QBarCategoryAxis(chart)
        axis_x.append(cats)
        chart.addAxis(axis_x, Qt.AlignmentFlag.AlignBottom)
        series.attachAxis(axis_x)
        axis_y = QValueAxis(chart)
        axis_y.setRange(0.0, max_val * 1.15)
        chart.addAxis(axis_y, Qt.AlignmentFlag.AlignLeft)
        series.attachAxis(axis_y)
        chart.legend().setVisible(True)
        chart.legend().setAlignment(Qt.AlignmentFlag.AlignBottom)
        self.rep_chart_view.setChart(chart)

        self.window.lblHeaderBadge.setText(
            f"Today: Rs. {daily['total_sales']:.2f} | {daily['invoice_count']} Bills"
        )

    # --- Change Tracking ---
    def refresh_change_logs(self) -> None:
        tbl = self.window.tblChangeLogs
        tbl.setSortingEnabled(False)
        tbl.setRowCount(0)
        entity = self.window.cmbChangeEntity.currentText()
        doc_ref = self.window.txtChangeDocSearch.text()
        with session_scope() as session:
            logs = BillingService(session).list_change_logs(
                entity_type=entity, doc_ref=doc_ref
            )
            for row_idx, log in enumerate(logs):
                tbl.insertRow(row_idx)
                ts = log.created_at.strftime("%Y-%m-%d %H:%M:%S") if log.created_at else ""
                vals = [
                    str(log.id),
                    ts,
                    log.entity_type,
                    log.document_ref,
                    f"v{log.version}",
                    log.action,
                    log.actor,
                    log.summary,
                ]
                for col_idx, val in enumerate(vals):
                    tbl.setItem(row_idx, col_idx, QTableWidgetItem(val))
        tbl.setSortingEnabled(True)
        tbl.setSortingEnabled(True)

    def on_select_change_log(self) -> None:
        row = self.window.tblChangeLogs.currentRow()
        if row < 0:
            return
        log_id = int(self.window.tblChangeLogs.item(row, 0).text())
        with session_scope() as session:
            logs = BillingService(session).list_change_logs(limit=500)
            entry = next((l for l in logs if l.id == log_id), None)
            if not entry:
                return
            payload = {
                "document_ref": entry.document_ref,
                "version": entry.version,
                "action": entry.action,
                "diff": entry.diff_json,
                "previous_snapshot": entry.previous_snapshot,
                "new_snapshot": entry.new_snapshot,
            }
        self.window.txtChangeDiffDetail.setPlainText(json.dumps(payload, indent=2))

    def on_manage_users(self) -> None:
        if (self.current_user.get("role") or "").upper() != "ADMIN":
            QMessageBox.warning(
                self.window,
                "Admin Only",
                "Only ADMIN users can manage login accounts.",
            )
            return
        from app.ui.login_dialog import UserManagerDialog

        UserManagerDialog(self.window).exec()

    def on_logout(self) -> None:
        self._logout_requested = True
        self.window.close()

    def on_sync_context_doc(self) -> None:
        with session_scope() as session:
            path = sync_context_document(session)
        QMessageBox.information(
            self.window,
            "Context Synced",
            f"Updated change tracking log in:\n{Path(path)}",
        )


def run_app() -> int:
    """Launch the PySide6 desktop application with login gate."""
    from app.ui.login_dialog import LoginDialog

    app = QApplication.instance() or QApplication([])
    app.setApplicationName(settings.app_name)
    init_db()
    while True:
        login_dlg = LoginDialog()
        if login_dlg.exec() != QDialog.DialogCode.Accepted:
            return 0
        controller = BillingMainWindow(current_user=login_dlg.authenticated_user)
        controller.show()
        code = app.exec()
        if not controller._logout_requested:
            return code
