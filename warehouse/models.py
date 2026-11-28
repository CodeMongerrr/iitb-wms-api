from django.conf import settings
from django.db import models
from django.db.models import Q

COLUMNS = "ABCDE"
ROWS = "12345"
TRANSFER_POINT = "A1"
ALL_LOCATIONS = [f"{c}{r}" for r in ROWS for c in COLUMNS]  # A1, B1 ... E5
STORAGE_LOCATIONS = [code for code in ALL_LOCATIONS if code != TRANSFER_POINT]


class Pallet(models.Model):
    """A pallet that has been loaded. Rows are kept after unload so history can be derived."""

    class Status(models.TextChoices):
        STORED = "stored", "Stored"
        UNLOADED = "unloaded", "Unloaded"

    pallet_number = models.CharField(max_length=40)
    barcode = models.CharField(max_length=64)
    product_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField()
    location = models.CharField(max_length=2)  # last storage location (kept after unload)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.STORED)
    loaded_at = models.DateTimeField()
    unloaded_at = models.DateTimeField(null=True, blank=True)
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    unloaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["-loaded_at"]
        # The database, not just the view, guarantees one pallet per location and
        # no duplicate pallet number or barcode among pallets currently in stock.
        constraints = [
            models.UniqueConstraint(fields=["location"], condition=Q(status="stored"), name="one_pallet_per_location"),
            models.UniqueConstraint(fields=["pallet_number"], condition=Q(status="stored"), name="unique_stored_pallet_number"),
            models.UniqueConstraint(fields=["barcode"], condition=Q(status="stored"), name="unique_stored_barcode"),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="quantity_positive"),
            models.CheckConstraint(condition=~Q(location=TRANSFER_POINT), name="not_transfer_point"),
        ]

    def __str__(self):
        return f"{self.pallet_number} @ {self.location} ({self.status})"


class Operation(models.Model):
    """Append-only log of shuttle moves, for the audit trail."""

    class Kind(models.TextChoices):
        LOAD = "load", "Load"
        UNLOAD = "unload", "Unload"

    kind = models.CharField(max_length=10, choices=Kind.choices)
    pallet = models.ForeignKey(Pallet, on_delete=models.PROTECT, related_name="operations")
    location = models.CharField(max_length=2)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField()

    class Meta:
        ordering = ["-created_at", "-id"]


class Shuttle(models.Model):
    class Status(models.TextChoices):
        IDLE = "idle", "Idle"
        BUSY = "busy", "Busy"
        CHARGING = "charging", "Charging"
        FAULT = "fault", "Fault"

    identifier = models.CharField(max_length=20, unique=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.IDLE)
    battery_percent = models.PositiveSmallIntegerField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(battery_percent__lte=100), name="battery_max_100")]
