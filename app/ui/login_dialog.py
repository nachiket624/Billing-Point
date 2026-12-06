"""Desktop Login Dialog and User Management Dialog for Billing Point."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from app.database import session_scope
from app.services.auth_service import (
    authenticate_user,
    create_user,
    list_users,
    set_user_active,
    update_user_password,
)


class LoginDialog(QDialog):
    """Modal login prompt shown before opening the Desktop Billing Window."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.authenticated_user: dict | None = None
        self.setWindowTitle("Billing Point — Login")
        self.setFixedSize(420, 355)
        self.setModal(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(10)

        title = QLabel("Billing Point")
        title.setStyleSheet("font-size: 17pt; font-weight: 700; color: #0F172A;")
        subtitle = QLabel("Sign in to access POS, Inventory & Accounts")
        subtitle.setStyleSheet("font-size: 9.5pt; color: #64748B; margin-bottom: 6px;")
        root.addWidget(title)
        root.addWidget(subtitle)

        lbl_u = QLabel("Username")
        lbl_u.setStyleSheet("font-size: 9pt; font-weight: 700; color: #334155;")
        self.txtUsername = QLineEdit()
        self.txtUsername.setMinimumHeight(38)
        self.txtUsername.setPlaceholderText("Enter username")
        root.addWidget(lbl_u)
        root.addWidget(self.txtUsername)

        lbl_p = QLabel("Password")
        lbl_p.setStyleSheet("font-size: 9pt; font-weight: 700; color: #334155; margin-top: 4px;")
        self.txtPassword = QLineEdit()
        self.txtPassword.setMinimumHeight(38)
        self.txtPassword.setEchoMode(QLineEdit.EchoMode.Password)
        self.txtPassword.setPlaceholderText("Enter password")
        root.addWidget(lbl_p)
        root.addWidget(self.txtPassword)

        self.chkShowPwd = QCheckBox("Show password")
        self.chkShowPwd.toggled.connect(
            lambda checked: self.txtPassword.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        root.addWidget(self.chkShowPwd)

        self.lblError = QLabel("")
        self.lblError.setStyleSheet("color: #DC2626; font-size: 9pt; font-weight: 600;")
        self.lblError.setWordWrap(True)
        root.addWidget(self.lblError)

        root.addStretch(1)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        btn_row.addStretch(1)
        self.btnCancel = QPushButton("Exit")
        self.btnCancel.setMinimumHeight(36)
        self.btnLogin = QPushButton("Sign In")
        self.btnLogin.setMinimumHeight(36)
        self.btnLogin.setDefault(True)
        self.btnLogin.setStyleSheet(
            "background-color: #2563EB; color: #FFFFFF; border: none; border-radius: 6px; padding: 8px 22px; font-weight: 700;"
        )
        btn_row.addWidget(self.btnCancel)
        btn_row.addWidget(self.btnLogin)
        root.addLayout(btn_row)

        self.btnCancel.clicked.connect(self.reject)
        self.btnLogin.clicked.connect(self._on_login)
        self.txtPassword.returnPressed.connect(self._on_login)
        self.txtUsername.returnPressed.connect(self.txtPassword.setFocus)
        self.txtUsername.setFocus()

    def _on_login(self) -> None:
        username = self.txtUsername.text().strip()
        password = self.txtPassword.text()
        if not username or not password:
            self.lblError.setText("Please enter both username and password.")
            return
        with session_scope() as session:
            user = authenticate_user(session, username, password)
            if not user:
                self.lblError.setText("Invalid username or password (or account disabled).")
                self.txtPassword.clear()
                self.txtPassword.setFocus()
                return
            self.authenticated_user = user.to_snapshot()
        self.accept()


class UserManagerDialog(QDialog):
    """Desktop-only dialog for managing login accounts and passwords."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Manage Application & Web Users")
        self.resize(680, 440)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        add_row = QHBoxLayout()
        self.txtNewUser = QLineEdit()
        self.txtNewUser.setPlaceholderText("Username *")
        self.txtNewName = QLineEdit()
        self.txtNewName.setPlaceholderText("Full Name")
        self.txtNewPass = QLineEdit()
        self.txtNewPass.setEchoMode(QLineEdit.EchoMode.Password)
        self.txtNewPass.setPlaceholderText("Password (min 4 chars) *")
        self.cmbRole = QComboBox()
        self.cmbRole.addItems(["CASHIER", "ADMIN"])
        self.btnAddUser = QPushButton("+ Add User")
        self.btnAddUser.setStyleSheet(
            "background-color: #2563EB; color: #FFFFFF; border: none; border-radius: 6px; padding: 6px 14px; font-weight: 600;"
        )
        for w in (
            self.txtNewUser,
            self.txtNewName,
            self.txtNewPass,
            self.cmbRole,
            self.btnAddUser,
        ):
            add_row.addWidget(w)
        root.addLayout(add_row)

        self.tblUsers = QTableWidget(0, 6)
        self.tblUsers.setHorizontalHeaderLabels(
            ["ID", "Username", "Full Name", "Role", "Status", "Last Login"]
        )
        self.tblUsers.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tblUsers.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hdr = self.tblUsers.horizontalHeader()
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.tblUsers)

        act_row = QHBoxLayout()
        self.btnResetPass = QPushButton("Change Password")
        self.btnToggleActive = QPushButton("Enable / Disable")
        self.btnClose = QPushButton("Close")
        act_row.addWidget(self.btnResetPass)
        act_row.addWidget(self.btnToggleActive)
        act_row.addStretch(1)
        act_row.addWidget(self.btnClose)
        root.addLayout(act_row)

        self.btnAddUser.clicked.connect(self._on_add_user)
        self.btnResetPass.clicked.connect(self._on_reset_password)
        self.btnToggleActive.clicked.connect(self._on_toggle_active)
        self.btnClose.clicked.connect(self.accept)
        self._refresh()

    def _refresh(self) -> None:
        self.tblUsers.setRowCount(0)
        with session_scope() as session:
            users = list_users(session)
            for r_idx, u in enumerate(users):
                self.tblUsers.insertRow(r_idx)
                vals = [
                    str(u.id),
                    u.username,
                    u.full_name,
                    u.role,
                    "Active" if u.is_active else "Disabled",
                    u.last_login_at.strftime("%Y-%m-%d %H:%M") if u.last_login_at else "-",
                ]
                for c_idx, val in enumerate(vals):
                    item = QTableWidgetItem(val)
                    if c_idx == 0:
                        item.setData(Qt.ItemDataRole.UserRole, bool(u.is_active))
                    self.tblUsers.setItem(r_idx, c_idx, item)

    def _selected_user(self) -> tuple[int, bool] | None:
        row = self.tblUsers.currentRow()
        if row < 0:
            QMessageBox.information(self, "Select User", "Please select a user row first.")
            return None
        item = self.tblUsers.item(row, 0)
        return int(item.text()), bool(item.data(Qt.ItemDataRole.UserRole))

    def _on_add_user(self) -> None:
        try:
            with session_scope() as session:
                create_user(
                    session,
                    username=self.txtNewUser.text(),
                    password=self.txtNewPass.text(),
                    full_name=self.txtNewName.text(),
                    role=self.cmbRole.currentText(),
                )
            self.txtNewUser.clear()
            self.txtNewName.clear()
            self.txtNewPass.clear()
            self._refresh()
        except Exception as exc:
            QMessageBox.warning(self, "Add User", str(exc))

    def _on_reset_password(self) -> None:
        sel = self._selected_user()
        if not sel:
            return
        uid, _ = sel
        pwd, ok = QInputDialog.getText(
            self,
            "Change Password",
            "Enter new password (min 4 characters):",
            QLineEdit.EchoMode.Password,
        )
        if not ok or not pwd:
            return
        try:
            with session_scope() as session:
                update_user_password(session, uid, pwd)
            QMessageBox.information(self, "Updated", "Password updated successfully.")
        except Exception as exc:
            QMessageBox.warning(self, "Change Password", str(exc))

    def _on_toggle_active(self) -> None:
        sel = self._selected_user()
        if not sel:
            return
        uid, cur_active = sel
        try:
            with session_scope() as session:
                set_user_active(session, uid, not cur_active)
            self._refresh()
        except Exception as exc:
            QMessageBox.warning(self, "User Status", str(exc))
