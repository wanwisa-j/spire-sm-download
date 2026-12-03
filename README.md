# spire-sm-download

Downloads Spire soil-moisture **NetCDF** files for Thailand (products `d-hssm`, `d-essm`, `d-mssm` and their `-nrt` variants) straight from the Spire API into NFS. Replaces the AWS Glue job `ei-common-etl_spire_s3_0.1.1_prod` + S3 -> NFS mirror once it has proven stable. GeoTIFF/zip are not fetched any more (the archive's tif/zip stop at 2025-09-27 and nothing downstream reads them).

Orchestrated by Dagster as `spire_sm_download` (orchestrator repo `gip-geospatial-orchestrator`, `docs/pipelines/spire_sm.md`); can also be run by hand. Runs in Docker on server 89.

## Run (Docker, one throw-away container per run)
```bash
SM_DATA_DIR=/path/that/receives/spire LOOKBACK_DAYS=10 bash scripts/shell/jobs/download.sh
```
`SM_DATA_DIR` is required on purpose (no default), so a run never lands in an archive by omission. The image is built idempotently first; code is bind-mounted, so only `requirements.txt` changes need a rebuild.

Exit codes: `0` ok (including no new data), `1` hard failure, `2` partial/retryable (some downloads failed, or another run holds the lock), `3` configuration. The last stdout line is `RESULT {json}` for the orchestrator.

## Behaviour
- **Resume:** per product, starts from the newest file on disk minus `RESUME_OVERLAP_DAYS` (3), never earlier than `MAX_LOOKBACK_DAYS` (170) because the Spire API only serves ~180 days. `LOOKBACK_DAYS` applies only when nothing is on disk yet (or with `--no-resume`). A machine that was down catches up on its next run; if it was down longer than ~170 days the gap is unrecoverable and a warning is logged.
- **Safe writes:** `.part` then atomic rename, HDF5 signature check, retry with backoff on 429/5xx, one lock per `SM_DATA_DIR` (`.spire_sm.lock`).
- **Idempotent:** existing files are skipped, so re-running is safe.

## Output
```
<SM_DATA_DIR>/spire/<product>/nc/<YYYY>/<MM>/smi.<YYYYMMDD>.t12z.<res>.<product>.thailand.v<ver>.nc
```
Same layout as `/fs8/cloud_archive/spire` (the old mirror). Files fetched here are byte-identical to the mirror's (md5-checked on 15 files, final and nrt).

## Config (.env, never commit)
| Var | Default | Notes |
|---|---|---|
| `SPIRE_API_KEY` | — | **required** |
| `SPIRE_URL` / `SPIRE_FILE_URL_BASE` / `SPIRE_REGION` | Spire soil-moisture region endpoint / same / `thailand` | |
| `LOOKBACK_DAYS` | `10` | only when nothing on disk yet |
| `MAX_LOOKBACK_DAYS` / `RESUME_OVERLAP_DAYS` | `170` / `3` | |
| `SM_PRODUCTS` (env of `download.sh`) | all 6 | space-separated subset |

## Docs
See [`docs/README.md`](docs/README.md) (architecture, operations, decision record) and `CLAUDE.md` for the working rules.

## Tests
`python3 -m pytest tests` (fake API session; no network).

## Auto-recovery (machine down / replaced)
The job is a one-shot container, not a long-running service, so there is nothing to "restart": recovery is built into the next run. (1) `download.sh` rebuilds the image if it is missing (a reimaged or replaced machine works from a bare checkout + `.env`). (2) The run resumes from the newest file on disk, so every missed tick is caught up on the next one, up to ~170 days. (3) The Dagster asset retries transient failures (SSH down, partial downloads) with a delay, and a failed run is visible in Dagster and the failure e-mail. If a machine is gone for good, point `SPIRE_SM_SERVER` at another one that has a checkout of this repo, Docker and `/fs8`.

## Setup on a new machine
```bash
git clone <this repo> /fs2/gip-prod/application/spire-sm-download
cd /fs2/gip-prod/application/spire-sm-download
cp .env.example .env && chmod 600 .env   # then put SPIRE_API_KEY in it
```

## History
Replaces the AWS Glue job `ei-common-etl_spire_s3_0.1.1_prod` (+ the S3 -> NFS mirror). The Glue script is deliberately **not** in this repo: it contains a hardcoded API key (rotate it).
