#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

log() {
  printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$1"
}

if [[ ! -f .env ]]; then
  log "No .env found, copying from .env.example"
  cp .env.example .env
fi

set -a
source .env
set +a

if [[ ! -d .venv ]]; then
  log "Creating virtual environment"
  python3 -m venv .venv
fi
source .venv/bin/activate
log "Installing Python dependencies"
pip install -r requirements.txt >/dev/null

# Start PostgreSQL 18 in Docker
log "Starting PostgreSQL 18 container"
docker compose --env-file .env up -d
docker compose --env-file .env ps postgres

# Wait for DB to be healthy
for i in {1..60}; do
  if docker compose --env-file .env exec -T postgres \
    pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null 2>&1; then
    log "PostgreSQL is ready"
    break
  fi
  if (( i % 5 == 0 )); then
    log "Waiting for PostgreSQL readiness... attempt $i/60"
    docker compose --env-file .env ps postgres || true
  fi
  sleep 2
  if [[ "$i" -eq 60 ]]; then
    log "PostgreSQL did not become ready in time. Container diagnostics:"
    docker compose --env-file .env ps || true
    docker compose --env-file .env logs --tail=120 postgres || true
    echo "PostgreSQL did not become ready in time." >&2
    exit 1
  fi
done

log "Running migrations"
python manage.py migrate
log "Seeding benchmark data scale=${BENCH_SCALE:-1m} mode=${BENCH_MODE:-hybrid} dist=${BENCH_DIST:-uniform}"
python manage.py benchmark_seed --scale "${BENCH_SCALE:-1m}" --distribution "${BENCH_DIST:-uniform}" --mode "${BENCH_MODE:-hybrid}"
log "Applying index profile ${BENCH_INDEX_PROFILE:-balanced} and refreshing partitions"
python manage.py benchmark_index --profile "${BENCH_INDEX_PROFILE:-balanced}" --refresh-partitions

log "Running benchmark suite ${BENCH_SUITE:-all}"
RUN_LOG_FILE="$(mktemp)"
python manage.py benchmark_run \
  --suite "${BENCH_SUITE:-all}" \
  --scale "${BENCH_SCALE:-1m}" \
  --index-profile "${BENCH_INDEX_PROFILE:-balanced}" \
  --repeats "${BENCH_REPEATS:-5}" \
  --warmups "${BENCH_WARMUPS:-2}" \
  --cache "${BENCH_CACHE_MODE:-warm}" | tee "$RUN_LOG_FILE"

RUN_ID=$(sed -n 's/.*Run ID: //p' "$RUN_LOG_FILE" | tail -n1 | tr -d '[:space:]')
rm -f "$RUN_LOG_FILE"

if [[ -z "$RUN_ID" ]]; then
  echo "Unable to parse run id from benchmark_run output." >&2
  exit 1
fi

log "Generating reports for run $RUN_ID"
python manage.py benchmark_report --run-id "$RUN_ID" --format md
python manage.py benchmark_report --run-id "$RUN_ID" --format json

echo ""
echo "Baseline run complete. Run ID: $RUN_ID"
echo "Reports in: $ROOT_DIR/outputs"
