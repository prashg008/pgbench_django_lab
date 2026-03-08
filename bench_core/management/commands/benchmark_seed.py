from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from bench_core.benchmark_engine import parse_scale


class Command(BaseCommand):
    help = "Seed synthetic/hybrid benchmark data at a target scale."

    def add_arguments(self, parser):
        parser.add_argument("--scale", required=True, help="Row count e.g. 1000000, 1m, 500m")
        parser.add_argument(
            "--distribution",
            default="uniform",
            choices=["uniform", "zipf"],
            help="Data distribution for FK selections",
        )
        parser.add_argument(
            "--mode",
            default="synthetic",
            choices=["synthetic", "hybrid"],
            help="Hybrid keeps synthetic core but uses higher chronic-code ratio",
        )
        parser.add_argument(
            "--tenant-count",
            type=int,
            default=10,
            help="Number of tenants in generated data",
        )
        parser.add_argument(
            "--start-year",
            type=int,
            default=2018,
            help="Start year for service_date generation",
        )
        parser.add_argument(
            "--end-year",
            type=int,
            default=2025,
            help="End year for service_date generation",
        )

    def handle(self, *args, **options):
        try:
            scale = parse_scale(options["scale"])
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        distribution = options["distribution"]
        mode = options["mode"]
        tenant_count = options["tenant_count"]
        start_year = options["start_year"]
        end_year = options["end_year"]

        if end_year < start_year:
            raise CommandError("--end-year must be >= --start-year")

        patient_count = max(1_000, min(10_000_000, scale // 20))
        provider_count = max(200, min(500_000, scale // 200))
        code_count = 2_000 if mode == "synthetic" else 4_000

        self.stdout.write(
            self.style.WARNING(
                "Resetting benchmark tables before load (deterministic runs by scale)."
            )
        )

        with connection.cursor() as cursor:
            cursor.execute("TRUNCATE TABLE bench_core_factevent RESTART IDENTITY CASCADE")
            cursor.execute("TRUNCATE TABLE bench_core_dimpatient RESTART IDENTITY CASCADE")
            cursor.execute("TRUNCATE TABLE bench_core_dimprovider RESTART IDENTITY CASCADE")
            cursor.execute("TRUNCATE TABLE bench_core_dimcode RESTART IDENTITY CASCADE")

            self.stdout.write(f"Creating dimensions: patients={patient_count}, providers={provider_count}, codes={code_count}")

            cursor.execute(
                """
                INSERT INTO bench_core_dimpatient (external_id, tenant_id, created_at)
                SELECT 'PAT-' || lpad(gs::text, 10, '0'), ((gs - 1) %% %s) + 1, now()
                FROM generate_series(1, %s) gs
                """,
                [tenant_count, patient_count],
            )
            cursor.execute(
                """
                INSERT INTO bench_core_dimprovider (external_id, tenant_id, specialty, created_at)
                SELECT
                    'PRV-' || lpad(gs::text, 8, '0'),
                    ((gs - 1) %% %s) + 1,
                    (ARRAY['cardiology', 'family_medicine', 'internal_medicine', 'urgent_care', 'oncology'])[1 + (gs %% 5)],
                    now()
                FROM generate_series(1, %s) gs
                """,
                [tenant_count, provider_count],
            )

            chronic_threshold = int(code_count * (0.65 if mode == "hybrid" else 0.45))
            cursor.execute(
                """
                INSERT INTO bench_core_dimcode (code, category, is_chronic, created_at)
                SELECT
                    'DX' || lpad(gs::text, 6, '0'),
                    (ARRAY['metabolic', 'cardiac', 'respiratory', 'neurology', 'misc'])[1 + (gs %% 5)],
                    gs <= %s,
                    now()
                FROM generate_series(1, %s) gs
                """,
                [chronic_threshold, code_count],
            )

            patient_expr = (
                f"(1 + floor(power(random(), 3) * ({patient_count} - 1)))::bigint"
                if distribution == "zipf"
                else f"(1 + floor(random() * ({patient_count} - 1)))::bigint"
            )
            provider_expr = (
                f"(1 + floor(power(random(), 2.5) * ({provider_count} - 1)))::bigint"
                if distribution == "zipf"
                else f"(1 + floor(random() * ({provider_count} - 1)))::bigint"
            )
            code_expr = (
                f"(1 + floor(power(random(), 2.1) * ({code_count} - 1)))::bigint"
                if distribution == "zipf"
                else f"(1 + floor(random() * ({code_count} - 1)))::bigint"
            )

            self.stdout.write(f"Inserting fact rows={scale} distribution={distribution} mode={mode}")
            cursor.execute(
                f"""
                INSERT INTO bench_core_factevent (
                    tenant_id,
                    patient_id,
                    provider_id,
                    code_id,
                    service_date,
                    event_year,
                    status,
                    amount,
                    payload_json,
                    created_at
                )
                SELECT
                    ((gs - 1) %% %s) + 1 AS tenant_id,
                    {patient_expr} AS patient_id,
                    {provider_expr} AS provider_id,
                    {code_expr} AS code_id,
                    dt.service_date,
                    EXTRACT(YEAR FROM dt.service_date)::int,
                    (ARRAY['open', 'closed', 'pending', 'rejected'])[1 + floor(random() * 4)::int],
                    round((100 + random() * 900)::numeric, 2),
                    jsonb_build_object('bucket', (gs %% 100), 'run_mode', %s),
                    now()
                FROM generate_series(1, %s) gs
                CROSS JOIN LATERAL (
                    SELECT (
                        make_date(%s, 1, 1)
                        + floor(random() * ((make_date(%s, 12, 31) - make_date(%s, 1, 1)) + 1))::int
                    )::date AS service_date
                ) dt
                """,
                [tenant_count, mode, scale, start_year, end_year, start_year],
            )

            cursor.execute("ANALYZE bench_core_dimpatient")
            cursor.execute("ANALYZE bench_core_dimprovider")
            cursor.execute("ANALYZE bench_core_dimcode")
            cursor.execute("ANALYZE bench_core_factevent")

        self.stdout.write(self.style.SUCCESS(f"Seeding complete for scale={scale:,}"))
