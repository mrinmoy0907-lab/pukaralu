"""Role-based access (R1–R8) with signed bearer tokens. Two-factor (OTP) for R1 / R8 and field teams.
In the PoC the OTP is delivered to the message outbox (SIM SMS) and echoed in the API response."""
import base64
import hashlib
import hmac
import json
import random
import time

from fastapi import Depends, HTTPException, Request

from .config import SECRET_KEY

ROLE_NAMES = {"R1": "Leadership", "R2": "Control-room operator", "R3": "Zone in-charge", "R4": "Department officer",
              "R5": "Field team", "R6": "Help desk", "R7": "Planner / GIS analyst", "R8": "Administrator"}
_pending_otp = {}


def sign(payload: dict, ttl=12 * 3600) -> str:
    payload = dict(payload, exp=int(time.time()) + ttl)
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(SECRET_KEY.encode(), body.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{body}.{sig}"


def verify(token: str):
    try:
        body, sig = token.rsplit(".", 1)
        exp_sig = hmac.new(SECRET_KEY.encode(), body.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, exp_sig):
            return None
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if data.get("exp", 0) < time.time():
            return None
        return data
    except Exception:
        return None


def new_otp(key):
    code = f"{random.randint(0, 999999):06d}"
    _pending_otp[key] = (code, time.time() + 300)
    return code


def check_otp(key, code):
    c = _pending_otp.get(key)
    if not c or c[1] < time.time() or c[0] != str(code).strip():
        return False
    _pending_otp.pop(key, None)
    return True


def current_user(request: Request):
    tok = None
    h = request.headers.get("authorization", "")
    if h.lower().startswith("bearer "):
        tok = h[7:]
    tok = tok or request.query_params.get("token")
    data = verify(tok) if tok else None
    if not data:
        raise HTTPException(401, "Not authenticated")
    if data.get("role") == "SVC-MF":                         # the Metafusion webhook account can only post alerts
        raise HTTPException(403, "This account can only deliver alerts")
    try:
        from .engine.loop import engine
        u = engine.world.d["users"].get(data.get("id")) if engine.world else None
    except Exception:
        u = None
    if u and u.get("active") is False:
        raise HTTPException(401, "This account is switched off")
    return data


def require(*roles):
    def dep(user=Depends(current_user)):
        if roles and user["role"] not in roles and user["role"] != "R8":
            raise HTTPException(403, f"Role {user['role']} not allowed (needs {', '.join(roles)})")
        return user
    return dep
