#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

log() {
  printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$1"
}

if [[ ! -f .env ]]; then
  cp .env.example .env
fi

set -a
source .env
set +a

if [[ ! -d .venv ]]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
pip install -r requirements.txt >/dev/null

# Configurable matrix
SCALES_CSV="${BENCH_SCALES:-100k,1m,10m}"
PROFILES_CSV="${BENCH_PROFILES:-none,balanced,aggressive}"
SUITES_CSV="${BENCH_SUITES:-lookup,join,mixed,partition}"
DIST="${BENCH_DIST:-uniform}"
MODE="${BENCH_MODE:-hybrid}"
REPEATS="${BENCH_REPEATS:-5}"
WARMUPS="${BENCH_WARMUPS:-2}"
CACHE_MODE="${BENCH_CACHE_MODE:-warm}"

IFS=',' read -r -a SCALES <<< "$SCALES_CSV"
IFS=',' read -r -a PROFILES <<< "$PROFILES_CSV"
IFS=',' read -r -a SUITES <<< "$SUITES_CSV"

log "Starting PostgreSQL 18 container"
docker compose --env-file .env up -d

for i in {1..60}; do
  if docker compose --env-file .env exec -T postgres pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null 2>&1; then
    log "PostgreSQL is ready"
    break
  fi
  sleep 2
  if [[ "$i" -eq 60 ]]; then
    log "PostgreSQL did not become ready"
    docker compose --env-file .env logs --tail=120 postgres || true
    exit 1
  fi
done

log "Applying migrations"
python manage.py migrate

RUN_IDS=()
for scale in "${SCALES[@]}"; do
  log "Seeding scale=$scale dist=$DIST mode=$MODE"
  python manage.py benchmark_seed --scale "$scale" --distribution "$DIST" --mode "$MODE"

  for profile in "${PROFILES[@]}"; do
    log "Applying index profile=$profile with partitions refresh"
    python manage.py benchmark_index --profile "$profile" --refresh-partitions

    for suite in "${SUITES[@]}"; do
      log "Running suite=$suite scale=$scale profile=$profile"
      RUN_LOG_FILE="$(mktemp)"
      python manage.py benchmark_run \
        --suite "$suite" \
        --scale "$scale" \
        --index-profile "$profile" \
        --repeats "$REPEATS" \
        --warmups "$WARMUPS" \
        --cache "$CACHE_MODE" | tee "$RUN_LOG_FILE"

      run_id=$(sed -n 's/.*Run ID: //p' "$RUN_LOG_FILE" | tail -n1 | tr -d '[:space:]')
      rm -f "$RUN_LOG_FILE"

      if [[ -z "$run_id" ]]; then
        log "Failed to parse run id for suite=$suite scale=$scale profile=$profile"
        exit 1
      fi

      RUN_IDS+=("$run_id")
      log "Generating per-run reports for $run_id"
      python manage.py benchmark_report --run-id "$run_id" --format md
      python manage.py benchmark_report --run-id "$run_id" --format json
    done
  done
done

if [[ ${#RUN_IDS[@]} -gt 1 ]]; then
  log "Generating comparison report for ${#RUN_IDS[@]} runs"
  args=()
  for run_id in "${RUN_IDS[@]}"; do
    args+=(--run-id "$run_id")
  done
  python manage.py benchmark_compare "${args[@]}" --format md
  python manage.py benchmark_compare "${args[@]}" --format json
fi

log "Matrix run complete. Total runs: ${#RUN_IDS[@]}"
log "Outputs: $ROOT_DIR/outputs"
