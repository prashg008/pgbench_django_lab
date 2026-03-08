import json
import random
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

from django.db import connection


SCALE_SUFFIXES = {
    "k": 1_000,
    "m": 1_000_000,
    "b": 1_000_000_000,
}


@dataclass
class QueryCase:
    name: str
    kind: str
    sql_factory: Callable[[], tuple[str, list[Any]]]
    orm_factory: Callable[[], tuple[Any, str]] | None = None


def parse_scale(value: str) -> int:
    raw = value.strip().lower().replace(",", "")
    match = re.fullmatch(r"(\d+)([kmb])?", raw)
    if not match:
        raise ValueError(f"Invalid scale: {value}")
    base = int(match.group(1))
    suffix = match.group(2)
    if suffix:
        base *= SCALE_SUFFIXES[suffix]
    return base


def random_existing_ids() -> dict[str, int]:
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
              COALESCE(MAX(id), 0),
              COALESCE(MAX(patient_id), 0),
              COALESCE(MAX(provider_id), 0),
              COALESCE(MAX(code_id), 0)
            FROM bench_core_factevent
            """
        )
        max_event_id, max_patient_id, max_provider_id, max_code_id = cursor.fetchone()
    if not max_event_id:
        raise ValueError("No benchmark data found. Run benchmark_seed first.")
    return {
        "event_id": random.randint(1, max_event_id),
        "patient_id": random.randint(1, max_patient_id),
        "provider_id": random.randint(1, max_provider_id),
        "code_id": random.randint(1, max_code_id),
    }


def recursive_buffer_totals(node: dict[str, Any]) -> dict[str, int]:
    totals = {
        "shared_hit_blocks": 0,
        "shared_read_blocks": 0,
        "temp_read_blocks": 0,
        "temp_written_blocks": 0,
    }

    def walk(plan_node: dict[str, Any]) -> None:
        totals["shared_hit_blocks"] += int(plan_node.get("Shared Hit Blocks", 0) or 0)
        totals["shared_read_blocks"] += int(plan_node.get("Shared Read Blocks", 0) or 0)
        totals["temp_read_blocks"] += int(plan_node.get("Temp Read Blocks", 0) or 0)
        totals["temp_written_blocks"] += int(plan_node.get("Temp Written Blocks", 0) or 0)

        for child in plan_node.get("Plans", []) or []:
            if isinstance(child, dict):
                walk(child)

    walk(node)
    return totals


def normalize_explain_payload(payload: Any) -> dict[str, Any]:
    if isinstance(payload, str):
        plan_top = json.loads(payload)
    else:
        plan_top = payload

    if isinstance(plan_top, list):
        top = plan_top[0]
    else:
        top = plan_top

    plan_node = top.get("Plan", {})
    buffer_totals = recursive_buffer_totals(plan_node) if isinstance(plan_node, dict) else {
        "shared_hit_blocks": 0,
        "shared_read_blocks": 0,
        "temp_read_blocks": 0,
        "temp_written_blocks": 0,
    }

    return {
        "plan_json": top,
        "planning_ms": float(top.get("Planning Time", 0.0) or 0.0),
        "execution_ms": float(top.get("Execution Time", 0.0) or 0.0),
        "rows_returned": int(plan_node.get("Actual Rows", 0) or 0),
        **buffer_totals,
    }


def execute_explain_sql(sql: str, params: list[Any] | None = None) -> tuple[dict[str, Any], float]:
    explain_sql = f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}"
    start = time.perf_counter()
    with connection.cursor() as cursor:
        cursor.execute(explain_sql, params or [])
        payload = cursor.fetchone()[0]
    duration_ms = (time.perf_counter() - start) * 1000
    normalized = normalize_explain_payload(payload)
    return normalized, duration_ms


def execute_explain_queryset(queryset: Any) -> tuple[dict[str, Any], float, str]:
    start = time.perf_counter()
    raw_payload = queryset.explain(analyze=True, buffers=True, format="json")
    duration_ms = (time.perf_counter() - start) * 1000
    normalized = normalize_explain_payload(raw_payload)
    return normalized, duration_ms, str(queryset.query)


def build_query_cases(suite: str) -> list[QueryCase]:
    from bench_core.models import FactEvent

    ids = random_existing_ids()

    def lookup_pk() -> tuple[str, list[Any]]:
        return "SELECT * FROM bench_core_factevent WHERE id = %s", [ids["event_id"]]

    def lookup_selective() -> tuple[str, list[Any]]:
        return (
            """
            SELECT *
            FROM bench_core_factevent
            WHERE tenant_id = %s
              AND service_date BETWEEN DATE '2021-01-01' AND DATE '2021-03-31'
            ORDER BY service_date DESC
            LIMIT 200
            """,
            [1],
        )

    def lookup_non_selective() -> tuple[str, list[Any]]:
        return (
            "SELECT * FROM bench_core_factevent WHERE status = %s ORDER BY id DESC LIMIT 500",
            ["open"],
        )

    def join_dim_tables() -> tuple[str, list[Any]]:
        return (
            """
            SELECT e.id, e.service_date, e.amount, p.external_id, pr.specialty, c.code
            FROM bench_core_factevent e
            JOIN bench_core_dimpatient p ON p.id = e.patient_id
            JOIN bench_core_dimprovider pr ON pr.id = e.provider_id
            JOIN bench_core_dimcode c ON c.id = e.code_id
            WHERE e.tenant_id = %s
              AND e.service_date BETWEEN DATE '2022-01-01' AND DATE '2022-12-31'
            ORDER BY e.amount DESC
            LIMIT 500
            """,
            [2],
        )

    def join_aggregate_provider() -> tuple[str, list[Any]]:
        return (
            """
            SELECT e.provider_id, COUNT(*) AS total_events, SUM(e.amount) AS total_amount
            FROM bench_core_factevent e
            WHERE e.event_year = %s
            GROUP BY e.provider_id
            ORDER BY total_amount DESC
            LIMIT 100
            """,
            [2023],
        )

    def mixed_window() -> tuple[str, list[Any]]:
        return (
            """
            SELECT e.patient_id,
                   COUNT(*) AS event_count,
                   SUM(e.amount) AS amount_sum
            FROM bench_core_factevent e
            JOIN bench_core_dimcode c ON c.id = e.code_id
            WHERE e.tenant_id = %s
              AND e.service_date BETWEEN DATE '2020-01-01' AND DATE '2024-12-31'
              AND c.is_chronic = TRUE
            GROUP BY e.patient_id
            HAVING COUNT(*) >= 3
            ORDER BY amount_sum DESC
            LIMIT 200 OFFSET 100
            """,
            [3],
        )

    def partition_year_pruned() -> tuple[str, list[Any]]:
        return (
            """
            SELECT *
            FROM fact_events_p
            WHERE service_date BETWEEN DATE '2024-01-01' AND DATE '2024-12-31'
              AND tenant_id = %s
            ORDER BY service_date DESC
            LIMIT 500
            """,
            [4],
        )

    def partition_cross_year() -> tuple[str, list[Any]]:
        return (
            """
            SELECT provider_id, COUNT(*)
            FROM fact_events_p
            WHERE service_date BETWEEN DATE '2021-01-01' AND DATE '2024-12-31'
            GROUP BY provider_id
            ORDER BY COUNT(*) DESC
            LIMIT 100
            """,
            [],
        )

    orm_lookup_pk = lambda: (
        FactEvent.objects.filter(id=ids["event_id"]),
        "FactEvent.objects.filter(id=<event_id>)",
    )
    orm_lookup_selective = lambda: (
        FactEvent.objects.filter(
            tenant_id=1,
            service_date__range=("2021-01-01", "2021-03-31"),
        ).order_by("-service_date")[:200],
        "FactEvent.objects.filter(tenant_id=1, service_date__range=(...)).order_by('-service_date')[:200]",
    )

    base = {
        "lookup": [
            QueryCase("lookup_pk_sql", "lookup", lookup_pk),
            QueryCase("lookup_pk_orm", "lookup", lookup_pk, orm_factory=orm_lookup_pk),
            QueryCase("lookup_selective_sql", "lookup", lookup_selective),
            QueryCase("lookup_selective_orm", "lookup", lookup_selective, orm_factory=orm_lookup_selective),
            QueryCase("lookup_non_selective_sql", "lookup", lookup_non_selective),
        ],
        "join": [
            QueryCase("join_dim_tables_sql", "join", join_dim_tables),
            QueryCase("join_provider_aggregate_sql", "join", join_aggregate_provider),
        ],
        "mixed": [
            QueryCase("mixed_window_sql", "mixed", mixed_window),
        ],
        "partition": [
            QueryCase("partition_year_pruned_sql", "partition", partition_year_pruned),
            QueryCase("partition_cross_year_sql", "partition", partition_cross_year),
            QueryCase("partition_baseline_non_partition_sql", "partition", lookup_selective),
        ],
    }

    if suite == "all":
        return base["lookup"] + base["join"] + base["mixed"] + base["partition"]
    return base[suite]
