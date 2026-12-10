"""POC ground rules: named logins, IP allow-list, access log, purge + deletion certificate."""
from __future__ import annotations

import pytest


@pytest.fixture
def secure_env(monkeypatch, tmp_path):
    # purge deletes */poc/private under the sites dir: never let a test reach the real one
    (tmp_path / "sites").mkdir(exist_ok=True)
    monkeypatch.setenv("PK_SITES_DIR", str(tmp_path / "sites"))
    monkeypatch.setenv("PK_AUTH_REQUIRED", "1")
    monkeypatch.setenv("PK_ADMIN_PASSWORD", "admin-pass-123")
    monkeypatch.setenv("PK_OPS_AUTORUN", "0")
    monkeypatch.setenv("PK_AUTO_INGEST", "0")


def test_password_hashing():
    from app.security import check_password, hash_password

    h = hash_password("correct horse battery")
    assert check_password("correct horse battery", h) and not check_password("wrong password!", h)
    with pytest.raises(ValueError):
        hash_password("short")


def test_ip_allow_list():
    from app.security import ip_allowed

    assert ip_allowed("8.8.8.8", "")
    assert ip_allowed("10.1.2.3", "10.0.0.0/8, 203.0.113.7")
    assert ip_allowed("203.0.113.7", "10.0.0.0/8,203.0.113.7")
    assert not ip_allowed("203.0.113.8", "10.0.0.0/8,203.0.113.7")
    assert ip_allowed("127.0.0.1", "10.0.0.0/8")


def test_login_roles_log_and_purge(secure_env, client, tmp_path):
    c = client
    assert c.get("/api/auth/config").json()["auth_required"] is True
    assert c.get("/api/sites").status_code == 401
    assert c.post("/api/auth/login", json={"username": "admin", "password": "nope-nope-nope"}).status_code == 401
    tok = c.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"}).json()["token"]
    c.cookies.clear()
    A = {"Authorization": f"Bearer {tok}"}
    assert c.get("/api/sites", headers=A).status_code == 200
    assert c.get(f"/api/sites?token={tok}").status_code == 200
    r = c.post("/api/admin/users", json={"username": "op1", "role": "U1", "password": "operator-pass-1", "full_name": "Operator One"}, headers=A)
    assert r.status_code == 201
    t1 = c.post("/api/auth/login", json={"username": "op1", "password": "operator-pass-1"}).json()["token"]
    c.cookies.clear()
    U = {"Authorization": f"Bearer {t1}"}
    assert c.get("/api/auth/me", headers=U).json()["user"]["username"] == "op1"
    assert c.get("/api/admin/users", headers=U).status_code == 403
    log = c.get("/api/admin/access-log?user=op1", headers=A).json()
    assert any(x["path"] == "/api/auth/me" and x["status"] == 200 for x in log)
    # disabling a user revokes the tokens
    uid = next(u["id"] for u in c.get("/api/admin/users", headers=A).json() if u["username"] == "op1")
    c.patch(f"/api/admin/users/{uid}", json={"active": False}, headers=A)
    assert c.get("/api/sites", headers=U).status_code == 401
    # purge: data files hashed and deleted, certificate issued
    from app.config import get_settings

    up = get_settings().upload_dir / "videos" / "1" / "abc"
    up.mkdir(parents=True, exist_ok=True)
    (up / "clip.mp4").write_bytes(b"x" * 100)
    assert c.post("/api/admin/purge", json={}, headers=A).status_code == 422
    cert = c.post("/api/admin/purge", json={"confirm": "DELETE", "reason": "end of POC"}, headers=A).json()
    assert cert["files_deleted"] >= 1 and len(cert["manifest_sha256"]) == 64
    assert not (up / "clip.mp4").exists()
    assert any(x["path"].endswith("clip.mp4") and len(x["sha256"]) == 64 for x in cert["manifest"])
    # users and certificates survive the purge; tokens do not
    tok = c.post("/api/auth/login", json={"username": "admin", "password": "admin-pass-123"}).json()["token"]
    c.cookies.clear()
    A = {"Authorization": f"Bearer {tok}"}
    ret = c.get("/api/admin/retention", headers=A).json()
    assert f"{cert['certificate_id']}.json" in ret["certificates"]
    pdf = c.get(f"/api/admin/certificates/{cert['certificate_id']}.pdf", headers=A)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_ip_block_middleware(monkeypatch, client):
    from app import config

    monkeypatch.setenv("PK_ALLOWED_IPS", "10.0.0.0/8")
    config.get_settings.cache_clear()
    from app.security import ip_allowed

    assert not ip_allowed("192.168.1.5", config.get_settings().allowed_ips)
    assert client.get("/api/health").status_code == 200  # testclient counts as local
