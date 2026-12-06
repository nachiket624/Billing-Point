"""Tests for FastAPI Web POS endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from web.server import app


def test_web_pos_api_endpoints():
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        sync_resp = client.get("/api/sync-state")
        assert sync_resp.status_code == 200
        assert "latest_change_id" in sync_resp.json()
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
