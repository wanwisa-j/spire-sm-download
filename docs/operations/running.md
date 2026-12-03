# Running and operating

## Run by hand

```bash
cd /fs2/gip-prod/application/spire-sm-download
SM_DATA_DIR=/path/that/receives/spire LOOKBACK_DAYS=10 bash scripts/shell/jobs/download.sh
SM_PRODUCTS="d-hssm d-hssm-nrt" SM_DATA_DIR=... bash scripts/shell/jobs/download.sh   # subset
```
The image is built idempotently first; code is bind-mounted, so only `requirements.txt` changes need a
rebuild. Use a test directory first; `/fs8/cloud_archive` is the real, shared archive.

## Exit codes

| Code | Meaning | Action |
|---|---|---|
| 0 | OK, including "no new data" | none |
| 1 | Hard failure (nothing worked: network, key revoked) | check the log, the key, Spire status |
| 2 | Partial, or another run holds the lock | the next run resumes; do not delete the lock file |
| 3 | Configuration (no `SPIRE_API_KEY`, bad product name) | fix `.env` / arguments |

## Verify output

- Newest date per product: `find <dir>/spire/<product>/nc -name '*.nc' | grep -oE '20[0-9]{6}' | sort | tail -1`.
  Final products lag ~4 days, nrt ~1 day, so the newest days are legitimately absent.
- Compare with another copy: `md5sum` of the same file name must match.

## Set up a new machine

```bash
git clone git@github.com:wanwisa-j/spire-sm-download.git /fs2/gip-prod/application/spire-sm-download
cd /fs2/gip-prod/application/spire-sm-download
cp .env.example .env && chmod 600 .env     # then put SPIRE_API_KEY in it
```
Needs Docker with Compose v2, `/fs8` mounted, and outbound access to the Spire API. Then point
`SPIRE_SM_SERVER` in the Dagster `.env` at that server.

## Failure modes

| Symptom | Meaning |
|---|---|
| exit 3 | configuration, see above |
| exit 2 with "another run holds ... .spire_sm.lock" | previous run still going; wait |
| warning "older than the API window" | the machine was down more than 170 days; data before the printed date cannot be fetched any more |
| `bad-signature` in the errors | Spire returned something that is not a netCDF file; it was discarded, the next run retries |

## Cut-over from the old job

Run alongside the Glue job and the S3 -> NFS mirror, compare files (md5), then switch the old job off and
enable the Dagster schedule. The API keeps only ~180 days, so do not leave a gap between the old job
stopping and this one running. Consumers that still read other paths must be repointed.
