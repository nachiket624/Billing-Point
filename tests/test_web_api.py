"""Tests for FastAPI Web POS endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.database import reconfigure_database
from scripts.seed_sample_data import seed_demo_data
from web.server import app


@pytest.fixture(autouse=True)
def isolated_web_db(tmp_path):
    """Run Web API tests against an isolated temporary SQLite DB, then restore live DB."""
    orig_url = settings.database_url
    test_db = tmp_path / "test_web_api.db"
    reconfigure_database(f"sqlite:///{test_db}")
    seed_demo_data()
    try:
        yield
    finally:
        reconfigure_database(orig_url)


def _login(client: TestClient, username: str = "admin", password: str = "admin123"):
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200
    return resp


def test_web_pos_api_endpoints():
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        assert client.get("/api/dashboard").status_code == 401
        _login(client)
        sync_resp = client.get("/api/sync-state")
        assert sync_resp.status_code == 200
        assert "latest_change_id" in sync_resp.json()

        tpl_resp = client.get("/api/customers/import-template")
        assert tpl_resp.status_code == 200
        assert "opening_udhaar" in tpl_resp.text
        dash = client.get("/api/dashboard")
        assert dash.status_code == 200
        data = dash.json()
        assert "kpis" in data and "charts" in data

        variants = client.get("/api/variants?q=8901001001")
        assert variants.status_code == 200
        assert len(variants.json()) >= 1

        settings = client.get("/api/settings")
        assert settings.status_code == 200
        s_json = settings.json()
        assert "store_name" in s_json
        assert "default_printer_name" in s_json

        printers = client.get("/api/printers")
        assert printers.status_code == 200
        assert isinstance(printers.json().get("printers"), list)

        invs = client.get("/api/invoices").json()
        if invs:
            inv_id = invs[0]["id"]
            prev_resp = client.get(f"/api/invoices/{inv_id}/print?preview=true")
            assert prev_resp.status_code == 200
            assert "window.print()" not in prev_resp.text


def test_web_print_to_desktop_printer(monkeypatch):
    import web.server as srv

    called = {}

    def fake_print(**kwargs):
        called.update(kwargs)
        return "Canon LBP2900"

    monkeypatch.setattr(srv, "print_via_subprocess", fake_print)
    with TestClient(app) as client:
        _login(client)
        invs = client.get("/api/invoices").json()
        assert len(invs) >= 1
        inv_id = invs[0]["id"]
        resp = client.post(f"/api/invoices/{inv_id}/print-desktop?show_history=true&history_limit=2")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "printed"
        assert body["printer"] == "Canon LBP2900"
        assert called["paper_size"]

        custs = client.get("/api/customers").json()
        variants = client.get("/api/variants").json()
        draft_resp = client.post(
            "/api/invoices/preview?show_history=true&history_limit=2",
            json={
                "customer_id": custs[0]["id"],
                "lines": [{"variant_id": variants[0]["id"], "quantity": 2, "item_discount": 0}],
                "bill_discount": 0,
                "paid_cash": 100,
                "paid_upi": 0,
                "paid_card": 0,
            },
        )
        assert draft_resp.status_code == 200
        assert "DRAFT PREVIEW" in draft_resp.text
        assert custs[0]["name"] in draft_resp.text


def test_web_udhaar_reminders_api(monkeypatch, tmp_path):
    from datetime import date

    from fastapi.testclient import TestClient

    from web.server import app

    with TestClient(app) as client:
        _login(client)
        # Update store reminder settings
        s_get = client.get("/api/settings").json()
        s_put = client.put(
            "/api/settings",
            json={
                "store_name": s_get["store_name"],
                "udhaar_reminder_enabled": True,
                "udhaar_reminder_days": 5,
                "udhaar_reminder_min_amount": 0,
                "udhaar_reminder_message": "Pay Rs. {balance} to {store_name}",
            },
        )
        assert s_put.status_code == 200
        assert s_put.json()["udhaar_reminder_days"] == 5

        # Create customer with opening Udhaar & due today
        c_resp = client.post(
            "/api/customers",
            json={
                "name": "Reminder Web Cust",
                "phone": "9998887776",
                "opening_udhaar": 750.0,
                "udhaar_reminder_enabled": True,
                "udhaar_reminder_days": 4,
                "next_reminder_date": date.today().isoformat(),
                "reminder_note": "Evening call",
            },
        )
        assert c_resp.status_code == 200
        cid = c_resp.json()["id"]

        dash = client.get("/api/dashboard").json()
        rems = dash["udhaar_reminders"]
        row = next(r for r in rems if r["customer_id"] == cid)
        assert row["is_due"] is True
        assert row["udhaar_balance"] == 750.0

        # Mark reminded moves it out of due
        mr = client.post(f"/api/customers/{cid}/mark-reminded", json={})
        assert mr.status_code == 200
        assert mr.json()["last_reminded_at"] is not None

        # Customer-level disable
        ur = client.put(
            f"/api/customers/{cid}/reminder",
            json={
                "udhaar_reminder_enabled": False,
                "udhaar_reminder_days": 4,
                "reminder_note": "Paused",
            },
        )
        assert ur.status_code == 200
        assert ur.json()["udhaar_reminder_enabled"] is False
        dash2 = client.get("/api/dashboard").json()
        assert all(r["customer_id"] != cid for r in dash2["udhaar_reminders"])


def test_i18n_marathi_completeness():
    from fastapi.testclient import TestClient

    from web.server import app

    with TestClient(app) as client:
        data = client.get("/api/i18n").json()
        assert "en" in data and "mr" in data
        missing = set(data["en"].keys()) - set(data["mr"].keys())
        assert not missing, f"Missing Marathi translations for: {missing}"
        assert all(bool(v.strip()) for v in data["mr"].values())
        assert data["mr"]["nav_dashboard"] == "डॅशबोर्ड"
        assert data["mr"]["lbl_udhaar_reminders"] == "उधारी रिमाइंडर"


def test_web_supplier_reminders_api():
    from datetime import date

    from fastapi.testclient import TestClient

    from web.server import app

    with TestClient(app) as client:
        _login(client)
        sups = client.get("/api/suppliers").json()
        variants = client.get("/api/variants").json()
        if not sups:
            from app.database import session_scope
            from app.services.billing_service import BillingService

            with session_scope() as session:
                BillingService(session).create_supplier(name="Demo Wholesaler", phone="9811122233")
            sups = client.get("/api/suppliers").json()
        sid = sups[0]["id"]
        vid = variants[0]["id"]

        p_resp = client.post(
            "/api/purchases",
            json={
                "supplier_id": sid,
                "supplier_invoice_no": "WEB-SUP-1",
                "variant_id": vid,
                "quantity": 2,
                "unit_cost": 500,
                "gst_rate": 5,
                "amount_paid": 0,
            },
        )
        assert p_resp.status_code == 200

        ur = client.put(
            f"/api/suppliers/{sid}/reminder",
            json={
                "payment_reminder_enabled": True,
                "payment_reminder_days": 6,
                "next_reminder_date": date.today().isoformat(),
                "reminder_note": "Pay NEFT",
            },
        )
        assert ur.status_code == 200

        dash = client.get("/api/dashboard").json()
        assert any(r["supplier_id"] == sid for r in dash["supplier_reminders"])

        mr = client.post(f"/api/suppliers/{sid}/mark-reminded", json={})
        assert mr.status_code == 200
        dash2 = client.get("/api/dashboard").json()
        assert all(r["supplier_id"] != sid for r in dash2["supplier_reminders"])


def test_logging_web_logging_and_backup(tmp_path, monkeypatch):
    import os

    from fastapi.testclient import TestClient

    import app.config as cfg_mod
    from app.services.system_service import (
        backup_database_now,
        configure_system_logging,
        configure_web_logging,
    )
    from web.server import app

    sys_dir = tmp_path / "sys_logs"
    web_dir = tmp_path / "web_logs"
    bkp_dir = tmp_path / "db_backups"

    monkeypatch.setattr(cfg_mod, "load_dotenv", lambda *a, **kw: None)
    monkeypatch.setenv("LOG_DIR", str(sys_dir))
    monkeypatch.setenv("WEB_LOG_DIR", str(web_dir))
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    monkeypatch.setenv("BACKUP_DIR", str(bkp_dir))
    monkeypatch.setenv("BACKUP_ENABLED", "1")
    monkeypatch.setenv("BACKUP_TIME", "00:00")
    monkeypatch.setattr(cfg_mod, "_write_env_updates", lambda updates: os.environ.update(updates))

    sys_logger = configure_system_logging()
    sys_logger.info("Test system log entry")
    for h in sys_logger.handlers:
        h.flush()
    assert (sys_dir / "system.log").exists()
    assert "Test system log entry" in (sys_dir / "system.log").read_text(encoding="utf-8")

    with TestClient(app) as client:
        _login(client)
        assert client.get("/api/settings").status_code == 200
    web_logger = configure_web_logging()
    for h in web_logger.handlers:
        h.flush()
    assert (web_dir / "web.log").exists()
    assert "/api/settings" in (web_dir / "web.log").read_text(encoding="utf-8")

    backup_file = backup_database_now(str(bkp_dir))
    assert backup_file.exists()
    assert backup_file.stat().st_size > 0


def test_app_and_web_login_auth():
    from app.database import session_scope
    from app.services.auth_service import (
        authenticate_user,
        create_user,
        set_user_active,
        update_user_password,
    )

    with TestClient(app) as client:
        # Unauthenticated blocked
        assert client.get("/api/auth/me").status_code == 401
        assert client.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401

        # Default admin login works
        me_login = _login(client, "admin", "admin123").json()
        assert me_login["username"] == "admin"
        assert me_login["role"] == "ADMIN"
        assert client.get("/api/auth/me").status_code == 200

        # Logout clears session
        assert client.post("/api/auth/logout").status_code == 200
        assert client.get("/api/auth/me").status_code == 401

        # Create cashier user, update password, and test disable
        with session_scope() as session:
            u = create_user(session, username="cashier1", password="pass1", full_name="Cashier One", role="CASHIER")
            uid = u.id
            update_user_password(session, uid, "pass2")
            assert authenticate_user(session, "cashier1", "pass1") is None
            assert authenticate_user(session, "cashier1", "pass2") is not None

        _login(client, "cashier1", "pass2")
        with session_scope() as session:
            set_user_active(session, uid, False)
            assert authenticate_user(session, "cashier1", "pass2") is None


def test_web_edit_fast_bill_manual_customer_and_item():
    with TestClient(app) as client:
        _login(client)
        create_res = client.post(
            "/api/invoices",
            json={
                "customer_id": None,
                "manual_customer_name": "Walkin Fast User",
                "lines": [
                    {
                        "variant_id": None,
                        "description": "Manual Kurta",
                        "unit_type": "PCS",
                        "gst_rate": 0,
                        "quantity": 1,
                        "item_discount": 0,
                        "unit_price": 800,
                    }
                ],
                "bill_discount": 0,
                "paid_cash": 800,
                "paid_upi": 0,
                "paid_card": 0,
            },
        )
        assert create_res.status_code == 200, create_res.text
        created = create_res.json()
        inv_id = created["id"]

        update_res = client.put(
            f"/api/invoices/{inv_id}",
            json={
                "customer_id": None,
                "manual_customer_name": "Walkin Fast User Updated",
                "lines": [
                    {
                        "variant_id": None,
                        "description": "Manual Kurta",
                        "unit_type": "PCS",
                        "gst_rate": 0,
                        "quantity": 2,
                        "item_discount": 100,
                        "unit_price": 800,
                    }
                ],
                "bill_discount": 0,
                "paid_cash": 1500,
                "paid_upi": 0,
                "paid_card": 0,
            },
        )
        assert update_res.status_code == 200, update_res.text
        updated = update_res.json()
        assert updated["version"] == 2
        assert updated["manual_customer_name"] == "Walkin Fast User Updated"
        assert updated["grand_total"] == 1500.0
        assert len(updated["items"]) == 1
        assert updated["items"][0]["variant_id"] is None
        assert updated["items"][0]["description"] == "Manual Kurta"






