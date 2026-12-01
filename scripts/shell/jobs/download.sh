#!/usr/bin/env bash
set -euo pipefail

# ============================================================
# PURPOSE: Spire soil-moisture NetCDF download (scheduled/scripted run)
# RUNTIME: docker compose, one throw-away container per run. The image is
#          (re)built idempotently first, so a rebuilt or replaced machine
#          comes back by itself; the job resumes from the newest file on disk.
# EXIT:    0 ok (incl. no new data) | 1 hard failure | 2 partial/retryable
#          (also: another run holds the lock) | 3 configuration
# ============================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
cd "${REPO_ROOT}"

# Where spire/<product>/nc/... is written (host path). Required: no silent default,
# so a run can never land in the wrong archive by omission.
: "${SM_DATA_DIR:?SM_DATA_DIR is required (host path, e.g. a test dir or the NFS archive)}"
[[ -d "${SM_DATA_DIR}" ]] || { echo "SM_DATA_DIR does not exist: ${SM_DATA_DIR}" >&2; exit 3; }

LOOKBACK_DAYS="${LOOKBACK_DAYS:-10}"
export SM_DATA_DIR LOCAL_UID="${LOCAL_UID:-$(id -u)}" LOCAL_GID="${LOCAL_GID:-$(id -g)}"

echo "============================================================"
echo "PURPOSE      : Spire soil-moisture NetCDF download"
echo "SM_DATA_DIR  : ${SM_DATA_DIR}"
echo "LOOKBACK_DAYS: ${LOOKBACK_DAYS} (only when nothing is on disk yet)"
echo "PRODUCTS     : ${SM_PRODUCTS:-all 6 nc products}"
echo "============================================================"

docker compose build --quiet spire-sm-download

# shellcheck disable=SC2086  # SM_PRODUCTS is an intentional word list
docker compose run --rm spire-sm-download \
    --lookback-days "${LOOKBACK_DAYS}" ${SM_PRODUCTS:+--products ${SM_PRODUCTS}}
