#!/usr/bin/env python3
"""Download Spire soil-moisture NetCDF files (Thailand) into the NFS archive.

Replaces the AWS Glue job `ei-common-etl_spire_s3_0.1.1_prod` (original kept in
original/). Differences that matter:
  * NetCDF only; GeoTIFF/zip are no longer fetched or stored.
  * Resumes from the newest file already on disk per product (minus a small
    overlap), capped at MAX_LOOKBACK_DAYS because the Spire API only serves
    ~180 days. A machine that was down catches up by itself on the next run.
  * Honest exit codes (see EXIT_*), one lock per DATA_DIR, atomic writes,
    HDF5 signature check, retry with backoff on 429/5xx.

Output layout (same as /fs8/cloud_archive/spire):
    <DATA_DIR>/spire/<product>/nc/<YYYY>/<MM>/<file>.nc

Config via environment / .env (see README.md). The API key is never logged.
"""
import argparse
import fcntl
import json
import logging
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

log = logging.getLogger("spire")

# Exit-code contract (same numbers as the S1 FastSAR jobs):
EXIT_OK = 0  # success, including "no new data"
EXIT_FAIL = 1  # hard failure (nothing usable happened)
EXIT_PARTIAL = 2  # some downloads failed or another run holds the lock: retry
EXIT_CONFIG = 3  # missing/invalid configuration

# NetCDF-4 files are HDF5; NetCDF-3 start with "CDF".
_MAGIC = (b"\x89HDF\r\n\x1a\n", b"CDF")

PRODUCTS = ["d-hssm", "d-essm", "d-mssm", "d-hssm-nrt", "d-essm-nrt", "d-mssm-nrt"]
FORMAT = "netcdf"
TIMEOUT = 60
RETRIES = 3
BACKOFF_S = 5
_NAME_RE = re.compile(r"^smi\.(\d{8})\.t\d{2}z\.[^.]+\.([^.]+)\.[^.]+\.v[^.]+\.nc$")


class Config:
    def __init__(self, args):
        env = os.environ.get
        self.api_key = env("SPIRE_API_KEY", "").strip()
        self.url = env("SPIRE_URL", "https://api.wx.spire.com/soil-moisture/region")
        self.file_url_base = env("SPIRE_FILE_URL_BASE", self.url).rstrip("/")
        self.region = env("SPIRE_REGION", "thailand")
        self.lookback = args.lookback_days if args.lookback_days is not None else int(env("LOOKBACK_DAYS", "10"))
        self.max_lookback = int(env("MAX_LOOKBACK_DAYS", "170"))
        self.overlap = int(env("RESUME_OVERLAP_DAYS", "3"))
        self.resume = not args.no_resume and env("RESUME", "1") != "0"
        self.data_dir = Path(args.data_dir or env("DATA_DIR", "./data")).expanduser().resolve()
        self.products = args.products or PRODUCTS

    def validate(self):
        if not self.api_key:
            raise ValueError("SPIRE_API_KEY is not set (put it in .env)")
        bad = [p for p in self.products if p not in PRODUCTS]
        if bad:
            raise ValueError(f"unknown product(s): {bad}; choose from {PRODUCTS}")


def rel_path(file_name: str) -> str:
    """spire/<product>/nc/<YYYY>/<MM>/<file> (relative, '/'-separated)."""
    m = _NAME_RE.match(file_name)
    if not m:
        raise ValueError(f"unexpected file name: {file_name}")
    d = datetime.strptime(m.group(1), "%Y%m%d")
    return f"spire/{m.group(2)}/nc/{d:%Y}/{d:%m}/{file_name}"


def latest_local_date(data_dir: Path, product: str) -> date | None:
    """Newest YYYYMMDD present for a product (scans year/month dirs only)."""
    root = data_dir / "spire" / product / "nc"
    if not root.is_dir():
        return None
    for year in sorted((p for p in root.iterdir() if p.name.isdigit()), reverse=True):
        for month in sorted((p for p in year.iterdir() if p.name.isdigit()), reverse=True):
            days = [m.group(1) for f in month.iterdir() if (m := _NAME_RE.match(f.name))]
            if days:
                return datetime.strptime(max(days), "%Y%m%d").date()
    return None


def start_date(cfg: Config, product: str, today: date) -> date:
    floor = today - timedelta(days=cfg.max_lookback)
    if not cfg.resume:
        return max(today - timedelta(days=cfg.lookback), floor)
    last = latest_local_date(cfg.data_dir, product)
    if last is None:
        return max(today - timedelta(days=cfg.lookback), floor)
    start = last - timedelta(days=cfg.overlap)
    if start < floor:
        log.warning("%s: newest file %s is older than the API window (%dd); data before %s is unrecoverable",
                    product, last, cfg.max_lookback, floor)
        return floor
    return start


def _get(session, url, *, what, **kw):
    """GET with retry on 429/5xx/network errors. Returns the response or None."""
    for attempt in range(1, RETRIES + 1):
        try:
            r = session.get(url, timeout=TIMEOUT, **kw)
        except requests.RequestException as e:
            log.warning("%s: %s (attempt %d/%d)", what, type(e).__name__, attempt, RETRIES)
        else:
            if r.status_code == 200:
                return r
            log.warning("%s: HTTP %s (attempt %d/%d)", what, r.status_code, attempt, RETRIES)
            if r.status_code not in (429, 500, 502, 503, 504):
                return None
        if attempt < RETRIES:
            time.sleep(BACKOFF_S * attempt)
    return None


def fetch_day(cfg, session, stats, day: date, product: str):
    d = day.isoformat()
    headers = {"spire-api-key": cfg.api_key}
    r = _get(session, cfg.url, what=f"list {product} {d}", headers=headers,
             params={"product": product, "date": d, "region": cfg.region, "format": FORMAT})
    if r is None:
        stats["errors"].append(f"list {product} {d}")
        return
    for f in r.json().get("files", []):
        try:
            rel = rel_path(f)
        except ValueError:
            log.warning("unexpected file name, skipping: %s", f)
            continue
        dst = cfg.data_dir / rel
        if dst.exists():
            stats["skipped"] += 1
            continue
        fr = _get(session, f"{cfg.file_url_base}/{f}", what=f"download {f}", headers=headers)
        if fr is None:
            stats["errors"].append(f"download {f}")
            continue
        if not fr.content.startswith(_MAGIC):
            log.error("not a NetCDF file (bad signature), discarded: %s", f)
            stats["errors"].append(f"bad-signature {f}")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".part")
        tmp.write_bytes(fr.content)
        tmp.replace(dst)  # atomic: readers never see half-written files
        stats["downloaded"] += 1
        stats["new_files"].append(rel)
        log.info("downloaded %s (%.1f MB)", rel, len(fr.content) / 1e6)


def run(cfg: Config, session=None, today: date | None = None) -> dict:
    today = today or datetime.now(timezone.utc).date()
    stats = {"downloaded": 0, "skipped": 0, "errors": [], "new_files": [], "start": {}}
    own = session is None
    session = session or requests.Session()
    try:
        for product in cfg.products:
            start = start_date(cfg, product, today)
            stats["start"][product] = start.isoformat()
            log.info("%s: from %s to %s", product, start, today)
            day = start
            while day <= today:
                try:
                    fetch_day(cfg, session, stats, day, product)
                except Exception:  # one bad product/day must not kill the run
                    log.exception("unexpected error on %s %s", product, day)
                    stats["errors"].append(f"unexpected {product} {day}")
                day += timedelta(days=1)
    finally:
        if own:
            session.close()
    return stats


def exit_code(stats: dict) -> int:
    if not stats["errors"]:
        return EXIT_OK
    return EXIT_PARTIAL if stats["downloaded"] or stats["skipped"] else EXIT_FAIL


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--lookback-days", type=int, help="window when nothing is on disk yet, or with --no-resume")
    p.add_argument("--no-resume", action="store_true", help="always use --lookback-days, ignore newest file")
    p.add_argument("--data-dir", help="override DATA_DIR")
    p.add_argument("--products", nargs="+", help=f"subset of {PRODUCTS}")
    p.add_argument("--env-file", default=str(Path(__file__).with_name(".env")))
    args = p.parse_args(argv)

    load_dotenv(args.env_file)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = Config(args)
    try:
        cfg.validate()
    except ValueError as e:
        log.error("%s", e)
        return EXIT_CONFIG

    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    lock = open(cfg.data_dir / ".spire_sm.lock", "w")  # noqa: SIM115 (held for process lifetime)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log.error("another run holds %s/.spire_sm.lock; not starting", cfg.data_dir)
        return EXIT_PARTIAL

    t0 = datetime.now()
    log.info("start: data_dir=%s products=%s resume=%s", cfg.data_dir, ",".join(cfg.products), cfg.resume)
    stats = run(cfg)
    code = exit_code(stats)
    log.info("done in %s: downloaded=%d skipped=%d errors=%d exit=%d",
             datetime.now() - t0, stats["downloaded"], stats["skipped"], len(stats["errors"]), code)
    for e in stats["errors"][:20]:
        log.error("failed: %s", e)
    # one machine-readable line for the orchestrator (no secrets in it)
    summary = {k: stats[k] for k in ("downloaded", "skipped", "start")}
    summary.update(errors=len(stats["errors"]), exit=code)
    print("RESULT " + json.dumps(summary), flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
