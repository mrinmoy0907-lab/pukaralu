import os
import shutil
import tempfile

import pytest

_tmp = tempfile.mkdtemp(prefix="pdt-test-")
os.environ["PDT_DATA_DIR"] = _tmp
os.environ["PDT_VIDEO_DIR"] = os.path.join(_tmp, "video_feeds")
os.environ["PDT_INBOX"] = os.path.join(_tmp, "pushkaralu_data")
os.environ["PDT_INBOX_BUILTIN"] = "off"          # tests use their own fixtures, not the bundled department data
os.environ["PDT_VA_DOWNLOAD"] = "off"            # tests never download the detector model
os.environ["PDT_TICK_SECONDS"] = "3600"   # background loop idle; tests drive ticks explicitly
os.environ["PDT_USE_LLM"] = "off"
os.environ["PDT_LIVE_WEATHER"] = "off"


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c
    shutil.rmtree(_tmp, ignore_errors=True)


@pytest.fixture(scope="session")
def engine(client):
    from app.engine.loop import engine
    return engine


def login(client, user):
    r = client.post("/api/auth/login", json={"username": user, "password": "pushkaralu123"})
    assert r.status_code == 200, r.text
    d = r.json()
    if d.get("otp_required"):
        r = client.post("/api/auth/otp", json={"username": user, "otp": d["sim_otp"]})
        assert r.status_code == 200, r.text
        d = r.json()
    return {"Authorization": f"Bearer {d['token']}"}


@pytest.fixture(scope="session")
def H(client):
    cache = {}

    def get(user):
        if user not in cache:
            cache[user] = login(client, user)
        return cache[user]
    return get


def ticks(engine, n):
    for _ in range(n):
        engine.tick()
