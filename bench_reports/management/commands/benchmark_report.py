import csv
import json
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from bench_reports.models import BenchmarkRun


class Command(BaseCommand):
    help = "Generate JSON/CSV/Markdown report from benchmark run data."

    def add_arguments(self, parser):
        parser.add_argument("--run-id", required=True)
        parser.add_argument("--format", choices=["json", "csv", "md"], default="json")
        parser.add_argument("--output", default="")

    def handle(self, *args, **options):
        run_id = options["run_id"]
        fmt = options["format"]

        try:
            run = BenchmarkRun.objects.get(run_id=run_id)
        except BenchmarkRun.DoesNotExist as exc:
            raise CommandError(f"Run not found: {run_id}") from exc

        rows = list(
            run.results.filter(is_warmup=False)
            .values(
                "query_name",
                "query_kind",
                "orm_used",
                "duration_ms",
                "planning_ms",
                "execution_ms",
                "rows_returned",
                "shared_hit_blocks",
                "shared_read_blocks",
                "temp_read_blocks",
                "temp_written_blocks",
            )
        )
        if not rows:
            raise CommandError("No measured rows found for this run.")

        grouped = defaultdict(list)
        for row in rows:
            grouped[row["query_name"]].append(row)

        summary = []
        for query_name, items in grouped.items():
            durations = sorted(i["duration_ms"] for i in items)
            p50 = durations[len(durations) // 2]
            p95 = durations[min(len(durations) - 1, int(len(durations) * 0.95))]
            avg_exec = sum(i["execution_ms"] for i in items) / len(items)
            avg_plan = sum(i["planning_ms"] for i in items) / len(items)
            avg_shared_read = sum(i["shared_read_blocks"] for i in items) / len(items)
            avg_shared_hit = sum(i["shared_hit_blocks"] for i in items) / len(items)

            sample = items[0]
            summary.append(
                {
                    "query_name": query_name,
                    "query_kind": sample["query_kind"],
                    "orm_used": sample["orm_used"],
                    "samples": len(items),
                    "p50_duration_ms": round(p50, 3),
                    "p95_duration_ms": round(p95, 3),
                    "avg_execution_ms": round(avg_exec, 3),
                    "avg_planning_ms": round(avg_plan, 3),
                    "avg_shared_hit_blocks": round(avg_shared_hit, 2),
                    "avg_shared_read_blocks": round(avg_shared_read, 2),
                }
            )

        summary.sort(key=lambda x: (x["query_kind"], x["query_name"]))

        payload = {
            "run": {
                "run_id": str(run.run_id),
                "suite": run.suite,
                "scale": run.scale,
                "index_profile": run.index_profile,
                "cache_mode": run.cache_mode,
                "warmups": run.warmups,
                "repeats": run.repeats,
                "started_at": run.started_at.isoformat(),
                "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            },
            "summary": summary,
        }

        output_path = self._resolve_output_path(options["output"], run_id, fmt)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if fmt == "json":
            output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        elif fmt == "csv":
            with output_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(summary[0].keys()))
                writer.writeheader()
                for row in summary:
                    writer.writerow(row)
        else:
            output_path.write_text(self._to_markdown(payload), encoding="utf-8")

        self.stdout.write(self.style.SUCCESS(f"Report written: {output_path}"))

    def _resolve_output_path(self, output: str, run_id: str, fmt: str) -> Path:
        if output:
            return Path(output).expanduser().resolve()
        root = Path(settings.BENCHMARK_OUTPUT_DIR)
        return root / f"benchmark-{run_id}.{fmt}"

    def _to_markdown(self, payload: dict) -> str:
        run = payload["run"]
        lines = [
            f"# Benchmark Report {run['run_id']}",
            "",
            f"- Suite: `{run['suite']}`",
            f"- Scale: `{run['scale']}`",
            f"- Index profile: `{run['index_profile']}`",
            f"- Cache mode: `{run['cache_mode']}`",
            f"- Warmups: `{run['warmups']}`",
            f"- Repeats: `{run['repeats']}`",
            "",
            "| Query | Kind | ORM | Samples | p50 (ms) | p95 (ms) | Avg Exec (ms) | Avg Plan (ms) | Avg Shared Hit | Avg Shared Read |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]

        for row in payload["summary"]:
            lines.append(
                f"| {row['query_name']} | {row['query_kind']} | {int(row['orm_used'])} | {row['samples']} | "
                f"{row['p50_duration_ms']} | {row['p95_duration_ms']} | {row['avg_execution_ms']} | "
                f"{row['avg_planning_ms']} | {row['avg_shared_hit_blocks']} | {row['avg_shared_read_blocks']} |"
            )

        lines.append("")
        return "\n".join(lines)
