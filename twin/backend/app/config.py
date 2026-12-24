"""Runtime configuration (environment variables override defaults)."""
import os
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("PDT_DATA_DIR", os.path.join(BASE_DIR, "data"))
os.makedirs(DATA_DIR, exist_ok=True)

DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{os.path.join(DATA_DIR, 'pushkaralu_twin.db')}")
SECRET_KEY = os.environ.get("PDT_SECRET", "change-me-in-production-pushkaralu-dt")
FRONTEND_DIST = os.environ.get("PDT_FRONTEND_DIST", os.path.join(os.path.dirname(BASE_DIR), "frontend", "dist"))
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Simulation clock: each engine tick advances the twin by SIM_STEP_SECONDS of "Mela time".
# The VA refresh interval in the FRS is 30 s, so one tick == one VA cycle.
SIM_STEP_SECONDS = 30
TICK_REAL_SECONDS = float(os.environ.get("PDT_TICK_SECONDS", "2.0"))
def _sim_start():
    """The twin's day starts at 04:30 IST today (PDT_SIM_START pins a fixed start, e.g. 2027-08-31T04:30:00+05:30)."""
    fixed = os.environ.get("PDT_SIM_START")
    if fixed:
        return datetime.fromisoformat(fixed)
    return datetime.now(IST).replace(hour=4, minute=30, second=0, microsecond=0)


SIM_START = _sim_start()


def sim_date(d):
    """A planning date written for the reference Snanam day (31 Aug 2027), moved by the same days as the twin's start."""
    from datetime import date
    shift = SIM_START.date() - date(2027, 8, 31)
    return (date.fromisoformat(d) + shift).isoformat()
RANDOM_SEED = int(os.environ.get("PDT_SEED", "2027"))

# Open-source LLM (optional). If an Ollama server is reachable the AI assistant uses it as the
# orchestrator; otherwise a deterministic tool-routing orchestrator is used.
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b-instruct")
OLLAMA_VISION_MODEL = os.environ.get("OLLAMA_VISION_MODEL", "qwen2.5vl:3b")
USE_LLM = os.environ.get("PDT_USE_LLM", "auto")  # auto | on | off
LIVE_WEATHER = os.environ.get("PDT_LIVE_WEATHER", "auto")  # auto | on | off  (Open-Meteo, D-21)
STT_ENGINE = os.environ.get("PDT_STT", "auto")   # auto | whisper | browser   (UC-18 voice avatar)
WHISPER_MODEL = os.environ.get("PDT_WHISPER_MODEL", "small")


def now_iso() -> str:
    return datetime.now(IST).isoformat(timespec="seconds")
