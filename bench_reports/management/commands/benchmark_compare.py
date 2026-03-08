import csv
import json
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Avg

from bench_reports.models import BenchmarkRun


class Command(BaseCommand):
    help = "Compare multiple benchmark runs and generate side-by-side summary."

    def add_arguments(self, parser):
        parser.add_argument(
            "--run-id",
            action="append",
            dest="run_ids",
            required=True,
            help="Run UUID to compare. Repeat --run-id multiple times.",
        )
        parser.add_argument("--format", choices=["json", "csv", "md"], default="md")
        parser.add_argument("--output", default="")

    def handle(self, *args, **options):
        run_ids = options["run_ids"]
        fmt = options["format"]

        runs = []
        for run_id in run_ids:
            try:
                run = BenchmarkRun.objects.get(run_id=run_id)
            except BenchmarkRun.DoesNotExist as exc:
                raise CommandError(f"Run not found: {run_id}") from exc
            runs.append(run)

        per_run_summary = []
        per_query = defaultdict(dict)

        for run in runs:
            rowset = run.results.filter(is_warmup=False)
            if not rowset.exists():
                raise CommandError(f"Run has no measured rows: {run.run_id}")

            agg = rowset.aggregate(
                avg_duration_ms=Avg("duration_ms"),
                avg_execution_ms=Avg("execution_ms"),
                avg_planning_ms=Avg("planning_ms"),
                avg_shared_read_blocks=Avg("shared_read_blocks"),
                avg_shared_hit_blocks=Avg("shared_hit_blocks"),
            )

            entry = {
                "run_id": str(run.run_id),
                "suite": run.suite,
                "scale": run.scale,
                "index_profile": run.index_profile,
                "cache_mode": run.cache_mode,
                "avg_duration_ms": round(float(agg["avg_duration_ms"] or 0.0), 3),
                "avg_execution_ms": round(float(agg["avg_execution_ms"] or 0.0), 3),
                "avg_planning_ms": round(float(agg["avg_planning_ms"] or 0.0), 3),
                "avg_shared_read_blocks": round(float(agg["avg_shared_read_blocks"] or 0.0), 3),
                "avg_shared_hit_blocks": round(float(agg["avg_shared_hit_blocks"] or 0.0), 3),
            }
            per_run_summary.append(entry)

            query_rows = (
                rowset.values("query_name")
                .annotate(
                    avg_duration_ms=Avg("duration_ms"),
                    avg_execution_ms=Avg("execution_ms"),
                    avg_shared_read_blocks=Avg("shared_read_blocks"),
                )
                .order_by("query_name")
            )
            for q in query_rows:
                per_query[q["query_name"]][str(run.run_id)] = {
                    "avg_duration_ms": round(float(q["avg_duration_ms"] or 0.0), 3),
                    "avg_execution_ms": round(float(q["avg_execution_ms"] or 0.0), 3),
                    "avg_shared_read_blocks": round(float(q["avg_shared_read_blocks"] or 0.0), 3),
                }

        per_run_summary.sort(key=lambda x: x["avg_duration_ms"])

        payload = {
            "ranking_by_avg_duration": per_run_summary,
            "per_query_comparison": dict(sorted(per_query.items(), key=lambda x: x[0])),
        }

        output_path = self._resolve_output_path(options["output"], fmt)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if fmt == "json":
            output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        elif fmt == "csv":
            self._write_csv(output_path, per_run_summary)
        else:
            output_path.write_text(self._to_markdown(payload), encoding="utf-8")

        self.stdout.write(self.style.SUCCESS(f"Comparison report written: {output_path}"))

    def _resolve_output_path(self, output: str, fmt: str) -> Path:
        if output:
            return Path(output).expanduser().resolve()
        root = Path(settings.BENCHMARK_OUTPUT_DIR)
        return root / f"benchmark-compare.{fmt}"

    def _write_csv(self, output_path: Path, per_run_summary: list[dict]) -> None:
        if not per_run_summary:
            raise CommandError("No rows to export")
        with output_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(per_run_summary[0].keys()))
            writer.writeheader()
            writer.writerows(per_run_summary)

    def _to_markdown(self, payload: dict) -> str:
        lines = [
            "# Benchmark Comparison",
            "",
            "## Run Ranking (lower avg duration is better)",
            "",
            "| Rank | Run ID | Suite | Scale | Profile | Cache | Avg Duration (ms) | Avg Exec (ms) | Avg Plan (ms) | Avg Shared Read | Avg Shared Hit |",
            "|---:|---|---|---:|---|---|---:|---:|---:|---:|---:|",
        ]

        for idx, row in enumerate(payload["ranking_by_avg_duration"], start=1):
            lines.append(
                f"| {idx} | {row['run_id']} | {row['suite']} | {row['scale']} | {row['index_profile']} | {row['cache_mode']} | "
                f"{row['avg_duration_ms']} | {row['avg_execution_ms']} | {row['avg_planning_ms']} | "
                f"{row['avg_shared_read_blocks']} | {row['avg_shared_hit_blocks']} |"
            )

        lines.extend([
            "",
            "## Per Query Snapshot (avg duration ms)",
            "",
        ])

        for query_name, run_map in payload["per_query_comparison"].items():
            lines.append(f"### {query_name}")
            lines.append("")
            lines.append("| Run ID | Avg Duration (ms) | Avg Exec (ms) | Avg Shared Read |")
            lines.append("|---|---:|---:|---:|")
            for run_id, metrics in run_map.items():
                lines.append(
                    f"| {run_id} | {metrics['avg_duration_ms']} | {metrics['avg_execution_ms']} | {metrics['avg_shared_read_blocks']} |"
                )
            lines.append("")

        return "\n".join(lines)
