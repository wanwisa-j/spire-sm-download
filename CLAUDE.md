# spire-sm-download — project instructions

Downloads Spire soil-moisture NetCDF for Thailand into NFS. Start with
[`docs/README.md`](docs/README.md). `docs/` and the code are the source of truth; this file is
only a pointer and the rules below.

## Rules

- **Never print, log, copy or commit `.env`** (it holds `SPIRE_API_KEY`). `.env.example` shows
  the names only. The unmodified AWS Glue script has a hardcoded key and is deliberately not in
  this repo; do not add it.
- **Run through `scripts/shell/jobs/download.sh`** (Docker, one container per run). `SM_DATA_DIR`
  is required and has no default on purpose. Never point it at `/fs8/cloud_archive` (the real
  archive) unless that is what was asked: it is shared with other consumers.
- **NetCDF only.** Do not bring back GeoTIFF/zip or S3: the archive's tif/zip stop at
  2025-09-27 and nothing reads them (`docs/decisions/2026-12-01-netcdf-only-resume.md`).
- The job never overwrites an existing file and writes `.part` then renames. Keep it that way.
- Exit codes are a contract with Dagster: 0 ok, 1 hard failure, 2 partial/lock held, 3 config.
- Tests: `python3 -m pytest tests` (fake API session, no network).
- Commits follow the repo's `type: message` style; no AI attribution lines.

## Where this runs

Dagster (`gip-geospatial-orchestrator`, `dagster/SpireSm/`) SSHes to server 89, which runs
`download.sh`. See `docs/architecture/overview.md`.
