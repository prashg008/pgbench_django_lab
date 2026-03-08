.PHONY: bootstrap db-up db-down migrate seed index run report baseline

bootstrap:
	python3 -m venv .venv
	. .venv/bin/activate && pip install -r requirements.txt

db-up:
	cp -n .env.example .env || true
	docker compose --env-file .env up -d

db-down:
	docker compose --env-file .env down

migrate:
	set -a; source .env; set +a; . .venv/bin/activate; python manage.py migrate

seed:
	set -a; source .env; set +a; . .venv/bin/activate; python manage.py benchmark_seed --scale $${BENCH_SCALE:-1m} --distribution $${BENCH_DIST:-uniform} --mode $${BENCH_MODE:-hybrid}

index:
	set -a; source .env; set +a; . .venv/bin/activate; python manage.py benchmark_index --profile $${BENCH_INDEX_PROFILE:-balanced} --refresh-partitions

run:
	set -a; source .env; set +a; . .venv/bin/activate; python manage.py benchmark_run --suite $${BENCH_SUITE:-all} --scale $${BENCH_SCALE:-1m} --index-profile $${BENCH_INDEX_PROFILE:-balanced} --repeats $${BENCH_REPEATS:-5} --warmups $${BENCH_WARMUPS:-2} --cache $${BENCH_CACHE_MODE:-warm}

report:
	set -a; source .env; set +a; . .venv/bin/activate; python manage.py benchmark_report --run-id $$RUN_ID --format md

baseline:
	./scripts/run_baseline.sh
