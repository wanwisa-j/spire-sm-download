# Overview

## What it does

For each of six products (`d-hssm` 100 m, `d-essm` 500 m, `d-mssm` 6 km, each with its `-nrt`
variant) it lists the files the Spire API has for a date, downloads the ones missing on disk, and
writes them as `<SM_DATA_DIR>/spire/<product>/nc/<YYYY>/<MM>/smi.<YYYYMMDD>.t12z.<res>.<product>.thailand.v<ver>.nc`.
This is the layout of `/fs8/cloud_archive/spire`.

## Flow

```
Dagster (asset spire_sm_download)
  -> SSH to SPIRE_SM_SERVER (89)
     -> scripts/shell/jobs/download.sh   (docker compose build, then run --rm)
        -> spire_soil_moisture.py       (resume, download, atomic write, lock)
           -> Spire API  ->  <SM_DATA_DIR>/spire/...
```

- **Resume:** per product the start date is the newest file on disk minus 3 days, never earlier than
  170 days ago (the API serves ~180 days). `--lookback-days` (default 10) applies only when nothing is
  on disk or with `--no-resume`. A machine that was down catches up on its next run.
- **Safety:** `.part` then atomic rename; the file must start with an HDF5/netCDF signature; retries
  with backoff on 429/5xx; one `flock` per `SM_DATA_DIR` (`.spire_sm.lock`); existing files are skipped.
- **Result line:** the last stdout line is `RESULT {json}` (downloaded, skipped, per-product start,
  errors, exit) which the Dagster asset turns into metadata.

## Spire data facts (checked 2026-12-03)

- Publication clock (Last-Modified of the files, identical on 7-10 consecutive days): `-nrt` at
  13:02 Bangkok the day after the data date, final products at 19:02 Bangkok about 4 days after it.
  Dagster runs ten minutes after each (13:12 and 19:12).
- Files fetched by this job are byte-identical to the old S3 mirror's (md5, 15 files) and between two
  independent downloads (63 files).
- Valid-pixel share of a `d-hssm` file is about 0.33 (the rest is no-data); the newest nrt day can be lower.
- The old mirror under `/fs8/cloud_archive/spire` stopped writing on 2026-11-25 07:02; the archive was
  refilled by this job on 2026-12-03. `/fs8/cloud_archive/spire/dev` is a separate history set (2019 on).
- Known gaps in the old archive: 2025-06-23, 2025-09-22, 2026-06-19, and a few present-but-empty files (~3.5 MB).
