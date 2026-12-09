from __future__ import annotations

import json
import logging
import os
import tomllib
from datetime import datetime
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def load_config(path: str = "config/config.toml") -> dict:
    """Read config.toml into a dict."""
    with open(path, "rb") as f:
        return tomllib.load(f)


def get_logger(cfg: dict, name: str = "ingest") -> logging.Logger:
    """A logger that writes to logs/<name>_<date>.log and to the notebook."""
    log_dir = Path(cfg["paths"]["logs"])
    log_dir.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger(name)
    logger.handlers.clear()
    logger.setLevel(logging.INFO)
    logger.propagate = False

    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S")
    handlers = (
        logging.FileHandler(log_dir / f"{name}_{datetime.now():%Y-%m-%d}.log", encoding="utf-8"),
        logging.StreamHandler(),
    )
    for h in handlers:
        h.setFormatter(fmt)
        logger.addHandler(h)
    return logger


def ledger(cfg: dict, entry: dict) -> None:
    """Append one call record to logs/ledger.jsonl."""
    log_dir = Path(cfg["paths"]["logs"])
    log_dir.mkdir(parents=True, exist_ok=True)
    row = {"ts": datetime.now().isoformat(timespec="seconds"), **entry}
    with open(log_dir / "ledger.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def make_session(cfg: dict) -> requests.Session:
    """A requests Session that retries temporary failures on its own."""
    api = cfg["api"]
    retry = Retry(
        total=api["max_retries"],
        backoff_factor=api["backoff_start_seconds"],
        status_forcelist=api["retry_status_codes"],
        allowed_methods=["GET"],
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def fetch_json(session: requests.Session, cfg: dict, url: str, params: dict | None = None) -> dict:
    """GET a URL and return the parsed JSON. Raises on any HTTP or network error."""
    r = session.get(url, params=params, timeout=cfg["api"]["timeout_seconds"])
    r.raise_for_status()
    return r.json()


def pull_dir(cfg: dict, kind: str, run_date: str | None = None) -> Path:
    """Bronze/<source>/<date>/<kind>, created if missing."""
    run_date = run_date or datetime.now().strftime("%Y-%m-%d")
    path = Path(cfg["paths"]["bronze"]) / cfg["ingest"]["source_name"] / run_date / kind
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_json(data, folder: Path, name: str) -> Path:
    """Write one response to <folder>/<name>.json, atomically."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / f"{name}.json"
    tmp = folder / f"{name}.json.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, final)
    return final