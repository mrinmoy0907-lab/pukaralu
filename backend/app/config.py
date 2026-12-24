"""Application settings, read from environment variables (see .env.example)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_VERSION = "0.1.0"


class Settings(BaseSettings):
    # .env is read from the repository root (and the current folder), see .env.example
    model_config = SettingsConfigDict(env_prefix="PK_", env_file=(str(REPO_ROOT / ".env"), ".env"), extra="ignore")

    # SQLite works out of the box; set to postgresql+psycopg://... for PostGIS.
    database_url: str = f"sqlite:///{(REPO_ROOT / 'var' / 'pushkaralu.db').as_posix()}"
    results_dir: Path = REPO_ROOT / "var" / "results"
    upload_dir: Path = REPO_ROOT / "var" / "uploads"
    data_dir: Path = REPO_ROOT / "data"
    # Data drop folder: one sub-folder per site (see docs/DATA_FOLDER.md). Scanned at start-up
    # and on demand (Data > Scan data folder, POST /api/ingest, or `python -m app.ingest`).
    sites_dir: Path = REPO_ROOT / "data" / "sites"
    derived_dir: Path = REPO_ROOT / "var" / "derived"
    # Department data folder (D:\\pushkaralu on the project VM; run.bat sets it when that folder exists): map layers,
    # camera lists, videos, VA counts, tables, documents - read as they are (docs/DATA_FOLDER.md, "Department data folder")
    data_folder: Path = REPO_ROOT / "pushkaralu_data"
    data_watch_s: float = 15.0
    # the site whose areas are updated by named shapes in the data folder
    data_folder_site: str = "02_sim_layout_on_real_map_rajahmundry"
    auto_ingest: bool = True
    # run the live operations clock in a background thread (tests switch it off and step the clock)
    ops_autorun: bool = True
    # Number of simulations that may run concurrently in worker processes.
    max_workers: int = 2
    # "process" (default, isolated worker processes) or "thread" (used by tests)
    job_mode: str = "process"
    # Hard upper bounds that protect the server from accidental huge runs.
    max_agents: int = 20000
    max_duration_s: float = 4 * 3600
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    # --- security (POC ground rules) ---
    # require a named login for every /api call (users: Admin > Users, or `python -m app.security add-user ...`)
    auth_required: bool = False
    # comma-separated IPs / CIDR blocks allowed to reach the server; empty = everyone (localhost is always allowed)
    allowed_ips: str = ""
    # first administrator, created at start-up when there is no user yet (change the password after the first login)
    admin_user: str = "admin"
    admin_password: str = ""
    token_hours: float = 12.0
    # project data must be deleted within this many days of the end of the engagement (deletion certificate)
    retention_days: int = 3


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.results_dir.mkdir(parents=True, exist_ok=True)
    s.upload_dir.mkdir(parents=True, exist_ok=True)
    s.derived_dir.mkdir(parents=True, exist_ok=True)
    if s.database_url.startswith("sqlite:///"):
        Path(s.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return s
