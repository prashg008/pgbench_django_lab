from django.db import models


class DimPatient(models.Model):
    external_id = models.CharField(max_length=64, unique=True)
    tenant_id = models.PositiveIntegerField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.external_id


class DimProvider(models.Model):
    external_id = models.CharField(max_length=64, unique=True)
    tenant_id = models.PositiveIntegerField(db_index=True)
    specialty = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.external_id


class DimCode(models.Model):
    code = models.CharField(max_length=32, unique=True)
    category = models.CharField(max_length=64)
    is_chronic = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.code


class FactEvent(models.Model):
    tenant_id = models.PositiveIntegerField()
    patient = models.ForeignKey(
        DimPatient,
        on_delete=models.CASCADE,
        related_name="events",
        db_index=False,
    )
    provider = models.ForeignKey(
        DimProvider,
        on_delete=models.CASCADE,
        related_name="events",
        db_index=False,
    )
    code = models.ForeignKey(
        DimCode,
        on_delete=models.CASCADE,
        related_name="events",
        db_index=False,
    )
    service_date = models.DateField()
    event_year = models.PositiveIntegerField()
    status = models.CharField(max_length=24)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payload_json = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"event:{self.id} tenant:{self.tenant_id}"
