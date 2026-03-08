from django.core.management.base import BaseCommand, CommandError
from django.db import connection


INDEX_SQL = {
    "minimal": [
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_tenant ON bench_core_factevent (tenant_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_service_date ON bench_core_factevent (service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_patient ON bench_core_factevent (patient_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_provider ON bench_core_factevent (provider_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_code ON bench_core_factevent (code_id)",
    ],
    "balanced": [
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_tenant ON bench_core_factevent (tenant_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_service_date ON bench_core_factevent (service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_patient ON bench_core_factevent (patient_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_provider ON bench_core_factevent (provider_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_code ON bench_core_factevent (code_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_tenant_date ON bench_core_factevent (tenant_id, service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_patient_date ON bench_core_factevent (patient_id, service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_code_year ON bench_core_factevent (code_id, event_year)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_status ON bench_core_factevent (status)",
    ],
    "aggressive": [
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_tenant ON bench_core_factevent (tenant_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_service_date ON bench_core_factevent (service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_patient ON bench_core_factevent (patient_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_provider ON bench_core_factevent (provider_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_code ON bench_core_factevent (code_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_tenant_date ON bench_core_factevent (tenant_id, service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_patient_date ON bench_core_factevent (patient_id, service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_code_year ON bench_core_factevent (code_id, event_year)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_status ON bench_core_factevent (status)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_year_provider_amount ON bench_core_factevent (event_year, provider_id) INCLUDE (amount)",
        "CREATE INDEX IF NOT EXISTS idx_bench_fact_tenant_open_partial ON bench_core_factevent (tenant_id, service_date) WHERE status = 'open'",
    ],
}

PARTITION_INDEX_SQL = {
    "minimal": [
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_tenant ON fact_events_p (tenant_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_service_date ON fact_events_p (service_date)",
    ],
    "balanced": [
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_tenant ON fact_events_p (tenant_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_service_date ON fact_events_p (service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_tenant_date ON fact_events_p (tenant_id, service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_patient_date ON fact_events_p (patient_id, service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_code_year ON fact_events_p (code_id, event_year)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_status ON fact_events_p (status)",
    ],
    "aggressive": [
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_tenant ON fact_events_p (tenant_id)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_service_date ON fact_events_p (service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_tenant_date ON fact_events_p (tenant_id, service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_patient_date ON fact_events_p (patient_id, service_date)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_code_year ON fact_events_p (code_id, event_year)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_status ON fact_events_p (status)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_year_provider_amount ON fact_events_p (event_year, provider_id) INCLUDE (amount)",
        "CREATE INDEX IF NOT EXISTS idx_bench_factp_tenant_open_partial ON fact_events_p (tenant_id, service_date) WHERE status = 'open'",
    ],
}

DROP_BENCH_INDEXES = [
    "idx_bench_fact_tenant",
    "idx_bench_fact_service_date",
    "idx_bench_fact_patient",
    "idx_bench_fact_provider",
    "idx_bench_fact_code",
    "idx_bench_fact_tenant_date",
    "idx_bench_fact_patient_date",
    "idx_bench_fact_code_year",
    "idx_bench_fact_status",
    "idx_bench_fact_year_provider_amount",
    "idx_bench_fact_tenant_open_partial",
    "idx_bench_factp_tenant",
    "idx_bench_factp_service_date",
    "idx_bench_factp_tenant_date",
    "idx_bench_factp_patient_date",
    "idx_bench_factp_code_year",
    "idx_bench_factp_status",
    "idx_bench_factp_year_provider_amount",
    "idx_bench_factp_tenant_open_partial",
]


class Command(BaseCommand):
    help = "Apply index profiles and build yearly partitioned table from fact_events."

    def add_arguments(self, parser):
        parser.add_argument(
            "--profile",
            required=True,
            choices=["none", "minimal", "balanced", "aggressive"],
        )
        parser.add_argument(
            "--refresh-partitions",
            action="store_true",
            help="Rebuild and repopulate yearly partitioned fact table",
        )

    def handle(self, *args, **options):
        profile = options["profile"]
        refresh_partitions = options["refresh_partitions"]

        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM bench_core_factevent")
            count = cursor.fetchone()[0]
            if count == 0:
                raise CommandError("No seeded data found. Run benchmark_seed first.")

            self._drop_indexes(cursor)
            self.stdout.write("Dropped existing benchmark indexes.")

            if refresh_partitions:
                self._refresh_partitions(cursor)
                self.stdout.write("Rebuilt partition table and copied data.")

            if profile != "none":
                for sql in INDEX_SQL[profile]:
                    cursor.execute(sql)
                for sql in PARTITION_INDEX_SQL[profile]:
                    cursor.execute(sql)
                self.stdout.write(f"Applied index profile: {profile}")
            else:
                self.stdout.write("Profile none selected: only implicit PK indexes remain.")

            cursor.execute("ANALYZE bench_core_factevent")
            cursor.execute("ANALYZE fact_events_p")

        self.stdout.write(self.style.SUCCESS("Index profile update complete."))

    def _drop_indexes(self, cursor):
        for name in DROP_BENCH_INDEXES:
            cursor.execute(f"DROP INDEX IF EXISTS {name}")

    def _refresh_partitions(self, cursor):
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS fact_events_p (
                id bigint NOT NULL,
                tenant_id integer NOT NULL,
                patient_id bigint NOT NULL,
                provider_id bigint NOT NULL,
                code_id bigint NOT NULL,
                service_date date NOT NULL,
                event_year integer NOT NULL,
                status varchar(24) NOT NULL,
                amount numeric(12,2) NOT NULL,
                payload_json jsonb NOT NULL,
                created_at timestamp with time zone NOT NULL
            ) PARTITION BY RANGE (service_date)
            """
        )

        cursor.execute("SELECT COALESCE(MIN(event_year), 2018), COALESCE(MAX(event_year), 2018) FROM bench_core_factevent")
        min_year, max_year = cursor.fetchone()

        for year in range(min_year, max_year + 1):
            cursor.execute(
                f"""
                CREATE TABLE IF NOT EXISTS fact_events_p_y{year}
                PARTITION OF fact_events_p
                FOR VALUES FROM ('{year}-01-01') TO ('{year + 1}-01-01')
                """
            )

        cursor.execute("TRUNCATE TABLE fact_events_p")
        cursor.execute(
            """
            INSERT INTO fact_events_p (
                id,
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
                id,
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
            FROM bench_core_factevent
            """
        )
