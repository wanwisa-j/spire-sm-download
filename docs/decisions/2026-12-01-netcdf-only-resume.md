# 2026-12-01: NetCDF only, resume from disk, one-shot container

## Context
The AWS Glue job `ei-common-etl_spire_s3_0.1.1_prod` downloaded NetCDF, GeoTIFF and zip, wrote to S3, and a
separate sync mirrored S3 to `/fs8/cloud_archive/spire`. The Spire API keeps only ~180 days, so a gap while
the job is down cannot be recovered after that.

## Decision
1. **NetCDF only**, same folder layout. GeoTIFF/zip are no longer fetched: the archive's tif/zip stop at
   2025-09-27 (Spire no longer lists GeoTIFF) and no consumer reads them.
2. **Resume from the newest file on disk** per product (3-day overlap, capped at 170 days), instead of a
   fixed look-back, so downtime heals by itself.
3. **One-shot container** per run (`docker compose run --rm`) started over SSH by Dagster, not a long-running
   service. Recovery after a machine loss is the next run; the image is rebuilt if missing.
4. **No S3 path**: NFS only. The key stays in the checkout's own `.env`; the Glue script (hardcoded key) is
   not in this repo.
5. Past data under `/fs8/cloud_archive/spire` (including `dev/`) is left as it is.

## Consequences
- The archive layout is unchanged for consumers; only the writer changes.
- The new job never overwrites a file; if the old mirror ever writes again, both would skip each other's files.
- Not built yet: date-range backfill, detection of present-but-empty files, dry-run, streaming downloads.
- The API key from the old Glue script should still be rotated.
