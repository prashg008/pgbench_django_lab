from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

from bench_core.benchmark_engine import (
    build_query_cases,
    execute_explain_queryset,
    execute_explain_sql,
    parse_scale,
)
from bench_reports.models import BenchmarkResult, BenchmarkRun


class Command(BaseCommand):
    help = "Execute benchmark suites and persist EXPLAIN ANALYZE metrics."

    def add_arguments(self, parser):
        parser.add_argument(
            "--suite",
            required=True,
            choices=["lookup", "join", "mixed", "partition", "all"],
        )
        parser.add_argument("--scale", required=True, help="Scale metadata e.g. 10m")
        parser.add_argument(
            "--index-profile",
            default="unknown",
            choices=["none", "minimal", "balanced", "aggressive", "unknown"],
        )
        parser.add_argument("--repeats", type=int, default=5)
        parser.add_argument("--warmups", type=int, default=2)
        parser.add_argument("--cache", choices=["warm", "cold"], default="warm")

    def handle(self, *args, **options):
        try:
            scale = parse_scale(options["scale"])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        suite = options["suite"]
        repeats = options["repeats"]
        warmups = options["warmups"]
        cache_mode = options["cache"]
        index_profile = options["index_profile"]

        if repeats <= 0:
            raise CommandError("--repeats must be > 0")

        if warmups < 0:
            raise CommandError("--warmups must be >= 0")

        cases = build_query_cases(suite)

        run = BenchmarkRun.objects.create(
            suite=suite,
            scale=scale,
            index_profile=index_profile,
            cache_mode=cache_mode,
            repeats=repeats,
            warmups=warmups,
            metadata={"query_count": len(cases)},
        )

        self.stdout.write(self.style.WARNING(f"Run ID: {run.run_id}"))
        self.stdout.write(f"Running {len(cases)} query cases with warmups={warmups}, repeats={repeats}")

        for case in cases:
            total = warmups + repeats
            for i in range(total):
                if cache_mode == "cold":
                    self._simulate_cold_cache()

                is_warmup = i < warmups
                if case.orm_factory:
                    queryset, orm_sql = case.orm_factory()
                    metrics, duration_ms, sql_text = execute_explain_queryset(queryset)
                    sql_text = orm_sql if not sql_text else sql_text
                    orm_used = True
                else:
                    sql, params = case.sql_factory()
                    metrics, duration_ms = execute_explain_sql(sql, params)
                    sql_text = sql
                    orm_used = False

                BenchmarkResult.objects.create(
                    run=run,
                    query_name=case.name,
                    query_kind=case.kind,
                    orm_used=orm_used,
                    repetition=i + 1,
                    is_warmup=is_warmup,
                    duration_ms=duration_ms,
                    rows_returned=metrics["rows_returned"],
                    planning_ms=metrics["planning_ms"],
                    execution_ms=metrics["execution_ms"],
                    shared_hit_blocks=metrics["shared_hit_blocks"],
                    shared_read_blocks=metrics["shared_read_blocks"],
                    temp_read_blocks=metrics["temp_read_blocks"],
                    temp_written_blocks=metrics["temp_written_blocks"],
                    plan_json=metrics["plan_json"],
                    sql_text=sql_text,
                )

            self.stdout.write(f"Completed: {case.name}")

        run.completed_at = timezone.now()
        run.save(update_fields=["completed_at"])
        self.stdout.write(self.style.SUCCESS(f"Benchmark run complete: {run.run_id}"))

    def _simulate_cold_cache(self):
        # This resets session-level cache/plans. OS cache is not dropped from within Django.
        connection.close()
        with connection.cursor() as cursor:
            cursor.execute("CHECKPOINT")
            cursor.execute("DISCARD ALL")
