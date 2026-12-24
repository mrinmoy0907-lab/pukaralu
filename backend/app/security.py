"""POC ground rules: named credentials, IP allow-list, access logging, data deletion with a certificate.

* ``PK_AUTH_REQUIRED=1``: every /api call needs a token from ``POST /api/auth/login`` (Bearer header, ``pk_token`` cookie,
  or ``?token=`` for file downloads). Passwords: scrypt (stdlib), per-user salt. Tokens stored as SHA-256 only.
* ``PK_ALLOWED_IPS=10.0.0.0/8,203.0.113.7``: other client addresses get 403 (localhost is always allowed).
* Every /api request is written to the ``access_log`` table and ``var/logs/access.log`` (user, IP, method, path, status, ms).
* ``POST /api/admin/purge`` deletes the project data (uploads, results, derived files, issued POC values, live
  operations history, logs) after hashing every file, and issues a deletion certificate (JSON + PDF) with the
  manifest's SHA-256. Certificates are kept in ``var/certificates``.

CLI: ``python -m app.security add-user <username> <role> [--name "Full Name"] [--org ORG]`` (prompts for the password).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .config import REPO_ROOT, get_settings
from .db import SessionLocal, get_db
from .models import AccessLog, AuthToken, OpsDoc, OpsSeries, Observation, User

ROLES = ["admin"] + [f"U{i}" for i in range(1, 12)]
PUBLIC = ("/api/auth/login", "/api/auth/config", "/api/health", "/api/promodel/alerts", "/api/promodel/token", "/api/tiles/", "/api/opendata", "/api/labels")
LOCAL = {"127.0.0.1", "::1", "localhost", "testclient"}


# ------------------------------------------------------------------ passwords and tokens
def hash_password(pw: str) -> str:
    if len(pw) < 10:
        raise ValueError("password must be at least 10 characters")
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(h).decode()


def check_password(pw: str, stored: str) -> bool:
    try:
        _, s, h = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(s), n=2 ** 14, r=8, p=1, dklen=32)
        return hmac.compare_digest(got, base64.b64decode(h))
    except (ValueError, TypeError):
        return False


def _th(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def user_for_token(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    t = db.scalars(select(AuthToken).where(AuthToken.token_hash == _th(token))).first()
    if t is None or _aware(t.expires_at) < _now():
        return None
    u = db.get(User, t.user_id)
    return u if u is not None and u.active else None


def ensure_admin() -> None:
    """First administrator from PK_ADMIN_PASSWORD when no user exists."""
    s = get_settings()
    if not s.admin_password:
        return
    db = SessionLocal()
    try:
        if db.scalar(select(func.count()).select_from(User)) == 0:
            db.add(User(username=s.admin_user, full_name="Administrator", role="admin", pw_hash=hash_password(s.admin_password)))
            db.commit()
    finally:
        db.close()


# ------------------------------------------------------------------ IP allow-list
def _nets(spec: str):
    out = []
    for x in (p.strip() for p in spec.split(",")):
        if x:
            out.append(ipaddress.ip_network(x, strict=False))
    return out


def ip_allowed(ip: str, spec: str) -> bool:
    if not spec.strip() or ip in LOCAL:
        return True
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(a in n for n in _nets(spec))


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _token(request: Request) -> str | None:
    h = request.headers.get("authorization", "")
    if h.lower().startswith("bearer "):
        return h[7:].strip()
    return request.cookies.get("pk_token") or request.query_params.get("token")


# ------------------------------------------------------------------ middleware
def _log_dir() -> Path:
    return get_settings().upload_dir.parent / "logs"


def _write_log(row: dict) -> None:
    db = SessionLocal()
    try:
        db.add(AccessLog(**row))
        db.commit()
    except Exception:  # noqa: BLE001 - logging must never break a request
        db.rollback()
    finally:
        db.close()
    try:
        _log_dir().mkdir(parents=True, exist_ok=True)
        with (_log_dir() / "access.log").open("a") as f:
            f.write(f"{row['t'].isoformat()}\t{row['username'] or '-'}\t{row['ip']}\t{row['method']}\t{row['path']}\t{row['status']}\t{row['ms']:.0f}\n")
    except OSError:
        pass


async def middleware(request: Request, call_next):
    from starlette.concurrency import run_in_threadpool

    s = get_settings()
    ip = client_ip(request)
    path = request.url.path
    if not ip_allowed(ip, s.allowed_ips):
        await run_in_threadpool(_write_log, {"t": _now(), "username": "", "ip": ip, "method": request.method, "path": path[:500],
                                             "status": 403, "ms": 0.0})
        return JSONResponse(status_code=403, content={"detail": f"address {ip} is not on the allow-list"})
    user = None
    if path.startswith("/api"):
        db = SessionLocal()
        try:
            u = user_for_token(db, _token(request))
            user = {"id": u.id, "username": u.username, "role": u.role} if u else None
        finally:
            db.close()
        if s.auth_required and user is None and not path.startswith(PUBLIC) and request.method != "OPTIONS":
            return JSONResponse(status_code=401, content={"detail": "login required"})
    request.state.user = user
    t0 = time.perf_counter()
    resp = await call_next(request)
    if path.startswith("/api"):
        await run_in_threadpool(_write_log, {"t": _now(), "username": (user or {}).get("username", ""), "ip": ip, "method": request.method,
                                             "path": path[:500], "status": resp.status_code, "ms": (time.perf_counter() - t0) * 1000})
    return resp


def current_user(request: Request) -> dict | None:
    return getattr(request.state, "user", None)


def require_admin(request: Request) -> dict | None:
    u = current_user(request)
    if get_settings().auth_required and (u is None or u["role"] != "admin"):
        raise HTTPException(403, "administrator only")
    return u


# ------------------------------------------------------------------ auth API
router = APIRouter(prefix="/api", tags=["security"])


@router.get("/auth/config")
def auth_config():
    s = get_settings()
    return {"auth_required": s.auth_required, "ip_allow_list": bool(s.allowed_ips.strip()), "retention_days": s.retention_days, "roles": ROLES}


@router.post("/auth/login")
def login(request: Request, body: dict = Body(...), db: Session = Depends(get_db)):
    u = db.scalars(select(User).where(User.username == str(body.get("username", "")))).first()
    if u is None or not u.active or not check_password(str(body.get("password", "")), u.pw_hash):
        time.sleep(0.5)
        raise HTTPException(401, "wrong user name or password")
    tok = secrets.token_urlsafe(32)
    hours = get_settings().token_hours
    db.add(AuthToken(token_hash=_th(tok), user_id=u.id, ip=client_ip(request), expires_at=_now() + timedelta(hours=hours)))
    u.last_login = _now()
    db.commit()
    out = {"token": tok, "user": _udict(u), "expires_in_h": hours}
    resp = JSONResponse(out)
    resp.set_cookie("pk_token", tok, httponly=True, samesite="strict", max_age=int(hours * 3600))
    return resp


@router.post("/auth/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    tok = _token(request)
    if tok:
        db.execute(delete(AuthToken).where(AuthToken.token_hash == _th(tok)))
        db.commit()
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("pk_token")
    return resp


@router.get("/auth/me")
def me(request: Request):
    return {"user": current_user(request), "auth_required": get_settings().auth_required}


def _udict(u: User) -> dict:
    return {"id": u.id, "username": u.username, "full_name": u.full_name, "organisation": u.organisation, "role": u.role, "active": u.active,
            "last_login": u.last_login.isoformat() if u.last_login else None}


@router.get("/admin/users")
def users(_=Depends(require_admin), db: Session = Depends(get_db)):
    return [_udict(u) for u in db.scalars(select(User).order_by(User.username))]


@router.post("/admin/users", status_code=201)
def add_user(body: dict = Body(...), _=Depends(require_admin), db: Session = Depends(get_db)):
    name, role = str(body.get("username", "")).strip(), body.get("role", "U1")
    if not name or role not in ROLES:
        raise HTTPException(422, f"username and a role in {ROLES} are required")
    if db.scalars(select(User).where(User.username == name)).first():
        raise HTTPException(409, "user exists")
    try:
        ph = hash_password(str(body.get("password", "")))
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    u = User(username=name, full_name=body.get("full_name", ""), organisation=body.get("organisation", ""), role=role, pw_hash=ph)
    db.add(u)
    db.commit()
    return _udict(u)


@router.patch("/admin/users/{uid}")
def edit_user(uid: int, body: dict = Body(...), _=Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if u is None:
        raise HTTPException(404, "no such user")
    if "active" in body:
        u.active = bool(body["active"])
        if not u.active:
            db.execute(delete(AuthToken).where(AuthToken.user_id == uid))
    if body.get("role") in ROLES:
        u.role = body["role"]
    if body.get("password"):
        try:
            u.pw_hash = hash_password(body["password"])
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
    db.commit()
    return _udict(u)


@router.get("/admin/access-log")
def access_log(limit: int = 200, user: str | None = None, _=Depends(require_admin), db: Session = Depends(get_db)):
    q = select(AccessLog).order_by(AccessLog.id.desc()).limit(min(limit, 5000))
    if user:
        q = q.where(AccessLog.username == user)
    return [{"t": r.t.isoformat(), "user": r.username, "ip": r.ip, "method": r.method, "path": r.path, "status": r.status, "ms": round(r.ms, 1)}
            for r in db.scalars(q)]


# ------------------------------------------------------------------ retention and purge
def _targets() -> list[Path]:
    s = get_settings()
    out = [s.upload_dir, s.results_dir, s.derived_dir, _log_dir()]
    out += [p for p in s.sites_dir.glob("*/poc/private") if p.is_dir()]
    return out


def _files() -> list[Path]:
    fs = []
    for d in _targets():
        if d.exists():
            fs += [p for p in d.rglob("*") if p.is_file()]
    return fs


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


TABLES = [("observations", Observation), ("ops_series", OpsSeries), ("ops_docs", OpsDoc), ("access_log", AccessLog), ("auth_tokens", AuthToken)]


@router.get("/admin/retention")
def retention(_=Depends(require_admin), db: Session = Depends(get_db)):
    fs = _files()
    rows = {n: db.scalar(select(func.count()).select_from(m)) for n, m in TABLES}
    oldest = min((p.stat().st_mtime for p in fs), default=None)
    return {"retention_days": get_settings().retention_days, "files": len(fs), "bytes": sum(p.stat().st_size for p in fs),
            "oldest_file": datetime.fromtimestamp(oldest, timezone.utc).isoformat() if oldest else None, "rows": rows,
            "folders": [str(p.relative_to(REPO_ROOT)) if p.is_relative_to(REPO_ROOT) else str(p) for p in _targets()],
            "certificates": sorted(p.name for p in _cert_dir().glob("*.json"))}


def _cert_dir() -> Path:
    d = get_settings().upload_dir.parent / "certificates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def purge(db: Session, operator: str, reason: str = "") -> dict:
    manifest = []
    for p in _files():
        try:
            manifest.append({"path": str(p.relative_to(REPO_ROOT)) if p.is_relative_to(REPO_ROOT) else str(p), "bytes": p.stat().st_size,
                             "sha256": _sha(p)})
            p.unlink()
        except OSError as e:
            manifest.append({"path": str(p), "error": str(e)})
    for d in _targets():
        if d.exists():
            for sub in sorted((x for x in d.rglob("*") if x.is_dir()), key=lambda x: -len(x.parts)):
                try:
                    sub.rmdir()
                except OSError:
                    pass
    rows = {}
    for n, m in TABLES:
        rows[n] = db.execute(delete(m)).rowcount
    db.commit()
    try:
        from .ops.world import registry

        reg = registry()
        with reg.lock:
            reg.worlds.clear()
    except Exception:  # noqa: BLE001
        pass
    body = {"certificate_id": f"DEL-{_now():%Y%m%d}-{uuid.uuid4().hex[:8].upper()}", "issued_at": _now().isoformat(), "operator": operator,
            "reason": reason, "files_deleted": sum(1 for x in manifest if "sha256" in x), "bytes_deleted": sum(x.get("bytes", 0) for x in manifest),
            "errors": [x for x in manifest if "error" in x], "db_rows_deleted": rows, "manifest": manifest,
            "method": "Files unlinked after SHA-256 hashing; database rows deleted; in-memory operations state cleared. "
                      "Kept: the user register (named credentials) and the deletion certificates."}
    body["manifest_sha256"] = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    (_cert_dir() / f"{body['certificate_id']}.json").write_text(json.dumps(body, indent=1))
    return body


@router.post("/admin/purge")
def purge_api(request: Request, body: dict = Body(...), _=Depends(require_admin), db: Session = Depends(get_db)):
    if body.get("confirm") != "DELETE":
        raise HTTPException(422, 'send {"confirm": "DELETE"} to delete the project data')
    u = current_user(request)
    return purge(db, (u or {}).get("username") or "local operator", body.get("reason", ""))


@router.get("/admin/certificates/{cid}.pdf")
def certificate_pdf(cid: str, _=Depends(require_admin)):
    f = _cert_dir() / f"{cid}.json"
    if not cid.replace("-", "").isalnum() or not f.exists():
        raise HTTPException(404, "no such certificate")
    return Response(certificate_pdf_bytes(json.loads(f.read_text())), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{cid}.pdf"'})


def certificate_pdf_bytes(c: dict) -> bytes:
    import io

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    from .reports.pdf import _styles, _table

    buf = io.BytesIO()
    ss = _styles()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=15 * mm,
                            title=f"Certificate of data deletion {c['certificate_id']}")
    st = [Paragraph("Certificate of data deletion", ss["Title"]),
          _table([["Certificate", c["certificate_id"]], ["Issued (UTC)", c["issued_at"]], ["Operator", c["operator"]], ["Reason", c.get("reason") or "-"],
                  ["Files deleted", f"{c['files_deleted']:,} ({c['bytes_deleted']:,} bytes)"],
                  ["Database rows deleted", ", ".join(f"{k}: {x}" for k, x in c["db_rows_deleted"].items())],
                  ["Errors", str(len(c["errors"]))], ["Manifest SHA-256", c["manifest_sha256"]]], [45 * mm, 135 * mm], header=False),
          Spacer(1, 4 * mm), Paragraph(c["method"], ss["small"]), Spacer(1, 4 * mm), Paragraph("Manifest (first 60 files)", ss["Heading3"])]
    rows = [["File", "Bytes", "SHA-256"]] + [[Paragraph(x["path"], ss["small"]), x.get("bytes", ""), Paragraph(x.get("sha256", x.get("error", "")), ss["small"])]
                                           for x in c["manifest"][:60]]
    st.append(_table(rows, [80 * mm, 18 * mm, 82 * mm], font=6))
    st += [Spacer(1, 10 * mm), Paragraph("Signature of the authorised officer: ____________________     Date: ____________", ss["BodyText"])]
    doc.build(st)
    return buf.getvalue()


# ------------------------------------------------------------------ CLI
def _cli(argv: list[str]) -> int:
    import argparse
    import getpass

    from .db import migrate

    ap = argparse.ArgumentParser(prog="python -m app.security")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add-user")
    a.add_argument("username")
    a.add_argument("role", choices=ROLES)
    a.add_argument("--name", default="")
    a.add_argument("--org", default="")
    sub.add_parser("list-users")
    args = ap.parse_args(argv)
    migrate()
    db = SessionLocal()
    try:
        if args.cmd == "list-users":
            for u in db.scalars(select(User)):
                print(u.username, u.role, "active" if u.active else "disabled")
            return 0
        pw = getpass.getpass("password (min 10 characters): ")
        db.add(User(username=args.username, full_name=args.name, organisation=args.org, role=args.role, pw_hash=hash_password(pw)))
        db.commit()
        print(f"user {args.username} ({args.role}) added")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    import sys

    raise SystemExit(_cli(sys.argv[1:]))
