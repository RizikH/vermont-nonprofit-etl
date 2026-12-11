from __future__ import annotations

import getpass
import hashlib
import json
import time
from datetime import datetime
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


def read_eins(search_dir) -> list[str]:
    """Every unique 9-character EIN from the saved search pages."""
    eins = set()
    for path in sorted(search_dir.glob("page_*.json")):
        with open(path, encoding="utf-8") as f:
            page = json.load(f)
        for org in page["organizations"]:
            eins.add(org["strein"].replace("-", ""))
    return sorted(eins)


def pull_organizations(cfg, session, org_url, orgs_dir, eins, run_date, log):
    """Save one file per organization into orgs_dir."""
    pause = cfg["api"]["pause_seconds"]
    max_orgs = cfg["ingest"]["max_orgs"]
    done = load_done(cfg, "orgs", run_date)
    saved = skipped = missing = 0

    targets = eins[:max_orgs] if max_orgs > 0 else eins
    log.info("organizations to pull: %s", len(targets))

    for i, ein in enumerate(targets, 1):
        if ein in done:
            skipped += 1
            continue

        try:
            data = fetch_json(session, cfg, f"{org_url}/{ein}.json")
        except requests.exceptions.RequestException as e:
            status = getattr(e.response, "status_code", None)
            ledger(cfg, {
                "kind": "orgs",
                "run": run_date,
                "item": ein,
                "status": status,
                "error": str(e),
            })
            if status == 404:
                log.warning("ein %s not found - skipping", ein)
                missing += 1
                time.sleep(pause)
                continue
            log.error("ein %s failed (status %s) - stopping", ein, status)
            raise

        save_json(data, orgs_dir, f"org_{ein}")
        ledger(cfg, {
            "kind": "orgs",
            "run": run_date,
            "item": ein,
            "status": 200,
            "records": len(data["filings_with_data"]),
            "without_data": len(data["filings_without_data"])
        })
        saved += 1

        if i % 250 == 0:
            log.info("%s of %s", i, len(targets))
        time.sleep(pause)

    log.info("organizations done: %s saved, %s skipped, %s missing",
             saved, skipped, missing)
    return {"attempted": len(targets), "saved": saved,
            "skipped": skipped, "missing": missing}
    
    
def write_manifest(cfg, search_dir, orgs_dir, run_date, search_summary, orgs_summary, log):
    """Write a manifest for this pull folder and report which checks passed."""
    search_files = len(list(search_dir.glob("page_*.json")))
    org_files = len(list(orgs_dir.glob("org_*.json")))

    checks = {
        "search_pages_match": search_files == search_summary["num_pages"],
        "org_files_match": org_files + orgs_summary["missing"] == orgs_summary["attempted"],
        "source_count_match": orgs_summary["attempted"] == search_summary["total_results"],
        "full_run": cfg["ingest"]["max_orgs"] == 0,
    }
    complete = all(checks.values())

    manifest = {
        "run_date": run_date,
        "finished_at": datetime.now().isoformat(timespec="seconds"),
        "performed_by": cfg.get("run", {}).get("performed_by") or getpass.getuser(),
        "ran_as": getpass.getuser(),
        "source": cfg["ingest"]["source_name"],
        "base_url": cfg["api"]["base_url"],
        "state": cfg["api"]["state"],
        "max_orgs": cfg["ingest"]["max_orgs"],
        "search": search_summary,
        "organizations": orgs_summary,
        "files_on_disk": {"search": search_files, "orgs": org_files},
        "complete": complete,
        "checks": checks,
    }
    save_json(manifest, search_dir.parent, "manifest")

    log.info("manifest written, complete=%s", complete)
    if not complete:
        log.warning("failed checks: %s", ", ".join(k for k, ok in checks.items() if not ok))
    return manifest


def ingest_calendar(cfg, csv_path, dest_dir, run_date, log):
    """Copy the HR business calendar into Bronze unchanged and record the copy."""
    src = Path(csv_path)
    if not src.is_file():
        raise FileNotFoundError(f"calendar not found at {src}")

    data = src.read_bytes()
    digest = hashlib.sha256(data).hexdigest()

    dest_dir.mkdir(parents=True, exist_ok=True)
    final = dest_dir / src.name
    tmp = dest_dir / (src.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(final)

    ledger(cfg, {
        "kind": "calendar",
        "run": run_date,
        "item": src.name,
        "status": 200,
        "bytes": len(data),
        "sha256": digest,
        "source_path": str(src),
    })
    log.info("calendar copied: %s (%s bytes, sha256 %s)", src.name, len(data), digest[:12])
    return {"file": str(final), "bytes": len(data), "sha256": digest}