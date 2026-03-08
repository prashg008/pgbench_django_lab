# pgbench_django_lab

Standalone Django benchmark harness to evaluate PostgreSQL query behavior across data sizes, index profiles, and partitioning strategies.

## What this project benchmarks

- Lookup performance (PK, selective filters, non-selective filters)
- Join performance (fact + dimensions, grouped aggregates)
- Mixed analytical workload performance
- Partitioned vs non-partitioned query behavior
- Index impact (`none`, `minimal`, `balanced`, `aggressive`)
- Scale progression (`k`/`m` sizes, up to very large datasets)

## Stack

- Django `5.2`
- PostgreSQL `18` (**Docker only**)
- psycopg `3`
- Python `3.11+`

## Project layout

- `bench_core/`
  - Benchmark schema models
  - Query suite engine
  - Management commands for seed/index/run
- `bench_reports/`
  - Run + result models
  - Reporting and comparison commands
- `scripts/`
  - `run_baseline.sh`: one baseline run end-to-end
  - `run_matrix.sh`: multi-scale/profile/suite matrix run
  - `plot_benchmark_svg.py`: generate SVG graphs from outputs
- `outputs/`
  - Per-run JSON/MD reports
  - Cross-run compare reports
  - `graphs/` generated SVG visualizations

## Database model and partition behavior

### Main benchmark table

- Non-partitioned fact table: `bench_core_factevent`
- Dimension tables: `bench_core_dimpatient`, `bench_core_dimprovider`, `bench_core_dimcode`

### Partitioned benchmark table

- Separate table: `fact_events_p` (not in-place conversion)
- Partitioning strategy: yearly `RANGE(service_date)`
- Child partition pattern: `fact_events_p_y<year>`

### Important behavior

- Existing `bench_core_factevent` is **kept as-is**.
- `benchmark_index --refresh-partitions` creates/updates `fact_events_p` and copies data from `bench_core_factevent` into it.
- Querying `bench_core_factevent` uses non-partitioned storage.
- Querying `fact_events_p` uses partition pruning (when date predicates allow it).
- There is no automatic bidirectional sync between these two tables.

## One-time setup

```bash
cd /Users/prashanthg/doctustech/pgbench_django_lab
cp -n .env.example .env
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Start PostgreSQL 18 in Docker

```bash
docker compose --env-file .env up -d
docker compose --env-file .env ps
docker compose --env-file .env logs --tail=100 postgres
```

## Run Django locally (host process)

```bash
source .venv/bin/activate
export $(grep -v '^#' .env | xargs)
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

## Fastest path: baseline run

```bash
cd /Users/prashanthg/doctustech/pgbench_django_lab
./scripts/run_baseline.sh
```

This script does:

1. Ensure `.env` + `.venv`
2. Start Docker PostgreSQL 18
3. Wait for health/readiness
4. `migrate`
5. `benchmark_seed`
6. `benchmark_index --refresh-partitions`
7. `benchmark_run`
8. `benchmark_report` (`.md` + `.json`)

### Baseline script env overrides

```bash
BENCH_SCALE=100k
BENCH_DIST=uniform
BENCH_MODE=hybrid
BENCH_INDEX_PROFILE=balanced
BENCH_SUITE=all
BENCH_REPEATS=5
BENCH_WARMUPS=2
BENCH_CACHE_MODE=warm
```

Example:

```bash
BENCH_SCALE=100k BENCH_SUITE=lookup ./scripts/run_baseline.sh
```

## Matrix runs (next-set benchmarks)

```bash
cd /Users/prashanthg/doctustech/pgbench_django_lab
./scripts/run_matrix.sh
```

Default matrix:

- `BENCH_SCALES=100k,1m,10m`
- `BENCH_PROFILES=none,balanced,aggressive`
- `BENCH_SUITES=lookup,join,mixed,partition`
- `BENCH_REPEATS=5`
- `BENCH_WARMUPS=2`
- `BENCH_CACHE_MODE=warm`

Override example:

```bash
BENCH_SCALES=1m,10m \
BENCH_PROFILES=none,balanced \
BENCH_SUITES=lookup,join,partition \
BENCH_REPEATS=5 \
BENCH_WARMUPS=2 \
BENCH_CACHE_MODE=warm \
./scripts/run_matrix.sh
```

## Manual command reference

### 1) Seed data

```bash
python manage.py benchmark_seed --scale 100000 --distribution uniform --mode synthetic
python manage.py benchmark_seed --scale 10m --distribution zipf --mode hybrid
```

Options:

- `--scale`: integer or shorthand (`100k`, `1m`, `10m`, etc.)
- `--distribution`: `uniform | zipf`
- `--mode`: `synthetic | hybrid`
- `--tenant-count`, `--start-year`, `--end-year`

### 2) Apply index profile + partition refresh

```bash
python manage.py benchmark_index --profile none --refresh-partitions
python manage.py benchmark_index --profile balanced --refresh-partitions
python manage.py benchmark_index --profile aggressive --refresh-partitions
```

Profiles:

- `none`: keep only implicit PK indexes
- `minimal`: base single-column indexes
- `balanced`: practical composite indexes
- `aggressive`: adds covering + partial indexes

### 3) Run benchmark suite

```bash
python manage.py benchmark_run --suite lookup --scale 10m --index-profile balanced --repeats 5 --warmups 2 --cache warm
python manage.py benchmark_run --suite partition --scale 10m --index-profile balanced --repeats 5 --warmups 2 --cache cold
```

Suites:

- `lookup`
- `join`
- `mixed`
- `partition`
- `all`

### 4) Generate run report

```bash
python manage.py benchmark_report --run-id <uuid> --format md
python manage.py benchmark_report --run-id <uuid> --format json
python manage.py benchmark_report --run-id <uuid> --format csv
```

### 5) Compare multiple runs

```bash
python manage.py benchmark_compare \
  --run-id <run_id_1> \
  --run-id <run_id_2> \
  --run-id <run_id_3> \
  --format md
```

Outputs:

- `outputs/benchmark-compare.md`
- `outputs/benchmark-compare.json`
- `outputs/benchmark-compare.csv` (if requested)

## Graph generation

Generate SVG visuals from existing reports:

```bash
python3 scripts/plot_benchmark_svg.py
```

Generated files:

- `outputs/graphs/profile_heatmap.svg`
- `outputs/graphs/partition_breakdown.svg`
- `outputs/graphs/matrix_line_scale_vs_time.svg`
- `outputs/graphs/README.md`

## Troubleshooting

### 1) PostgreSQL 18 container keeps restarting with data-dir error

If you see 18+ storage layout errors, ensure compose volume mount is:

- `postgres18_data:/var/lib/postgresql` (not `/var/lib/postgresql/data`)

Then reset benchmark volume:

```bash
docker compose --env-file .env down -v --remove-orphans
docker compose --env-file .env up -d
```

### 2) Docker starts but DB not ready

```bash
docker compose --env-file .env ps
docker compose --env-file .env logs -f postgres
```

### 3) Port conflict on 5432

Set alternate host port in `.env`:

```bash
POSTGRES_PORT=5433
```

Restart container:

```bash
docker compose --env-file .env down
docker compose --env-file .env up -d
```

### 4) psycopg placeholder errors (`incomplete placeholder: '%'`)

SQL using modulo must escape `%` as `%%` when parameters are present.

### 5) Cold cache expectations

`--cache cold` uses `CHECKPOINT` + `DISCARD ALL` (session-level reset). It does not fully drop OS page cache.

## Reproducibility notes

- Seeding truncates benchmark tables and recreates deterministic scale-sized datasets.
- Always compare runs with same hardware, Postgres config, and benchmark parameters.
- For very large scales (`50m+`), run in dedicated windows and reduce repeats if needed.

## Current output location

All generated reports and charts:

- `/Users/prashanthg/doctustech/pgbench_django_lab/outputs`
