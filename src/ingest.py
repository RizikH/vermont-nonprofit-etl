from __future__ import annotations

import json
import time
from pathlib import Path

import requests

from .utils import fetch_json, ledger, save_json


def load_done(cfg, kind, run_date) -> set:
    """Items already pulled successfully during this run."""
    done = set()
    path = Path(cfg["paths"]["logs"]) / "ledger.jsonl"

    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if (row.get("kind") == kind
                        and row.get("run") == run_date
                        and row.get("status") == 200):
                    done.add(row["item"])
    except FileNotFoundError:
        pass

    return done


def pull_search_pages(cfg, session, search_url, search_dir, run_date, log):
    """Save every search page for this state into search_dir."""
    state = cfg["api"]["state"]
    pause = cfg["api"]["pause_seconds"]
    done = load_done(cfg, "search", run_date)
    saved = skipped = 0

    # Page 0 first — its envelope tells us how many pages exist.
    first = fetch_json(session, cfg, search_url, {"state[id]": state, "page": 0})
    
    num_pages = first["num_pages"]
    total_results = first["total_results"]
    log.info("Vermont: %s organizations across %s pages", total_results, num_pages)

    if 0 in done:
        skipped += 1
    else:
        save_json(first, search_dir, "page_000")
        ledger(cfg, {
            "kind": "search",
            "run": run_date,
            "item": 0,
            "status": 200,
            "records": len(first["organizations"]),
        })
        saved += 1
    time.sleep(pause)

    for p in range(1, num_pages):
        if p in done:
            skipped += 1
            continue

        try:
            data = fetch_json(session, cfg, search_url, {"state[id]": state, "page": p})
            
        except requests.exceptions.RequestException as e:
            status = getattr(e.response, "status_code", None)
            log.error("page %s failed (status %s) - stopping", p, status)
            ledger(cfg, {
                "kind": "search",
                "run": run_date,
                "item": p,
                "status": status,
                "error": str(e),
            })
            raise

        save_json(data, search_dir, f"page_{str(p).zfill(3)}")
        ledger(cfg, {
            "kind": "search",
            "run": run_date,
            "item": p,
            "status": 200,
            "records": len(data["organizations"]),
        })
        saved += 1

        if p % 50 == 0:
            log.info("page %s of %s", p, num_pages - 1)
        time.sleep(pause)

    log.info("search done: %s saved, %s skipped", saved, skipped)
    return {"num_pages": num_pages, "total_results": total_results,
            "saved": saved, "skipped": skipped}