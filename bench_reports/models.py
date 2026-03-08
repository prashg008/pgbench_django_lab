import uuid

from django.db import models


class BenchmarkRun(models.Model):
    run_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    suite = models.CharField(max_length=32)
    scale = models.BigIntegerField()
    index_profile = models.CharField(max_length=32)
    cache_mode = models.CharField(max_length=16)
    repeats = models.PositiveIntegerField()
    warmups = models.PositiveIntegerField()
    metadata = models.JSONField(default=dict, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.run_id} ({self.suite})"


class BenchmarkResult(models.Model):
    run = models.ForeignKey(BenchmarkRun, on_delete=models.CASCADE, related_name="results")
    query_name = models.CharField(max_length=128)
    query_kind = models.CharField(max_length=32)
    orm_used = models.BooleanField(default=False)
    repetition = models.PositiveIntegerField()
    is_warmup = models.BooleanField(default=False)
    duration_ms = models.FloatField()
    rows_returned = models.BigIntegerField(default=0)
    planning_ms = models.FloatField(default=0)
    execution_ms = models.FloatField(default=0)
    shared_hit_blocks = models.BigIntegerField(default=0)
    shared_read_blocks = models.BigIntegerField(default=0)
    temp_read_blocks = models.BigIntegerField(default=0)
    temp_written_blocks = models.BigIntegerField(default=0)
    plan_json = models.JSONField(default=dict, blank=True)
    sql_text = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["query_name", "is_warmup"], name="idx_br_query_warmup"),
            models.Index(fields=["query_kind"], name="idx_br_kind"),
        ]

    def __str__(self) -> str:
        return f"{self.query_name} rep:{self.repetition}"
