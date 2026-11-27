from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    """Custom user model with warehouse role-based access control."""

    class Role(models.TextChoices):
        ADMIN = "admin", "Admin"
        AUDITOR = "auditor", "Auditor"
        TECHNICIAN = "technician", "Technician"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.TECHNICIAN,
    )

    def __str__(self) -> str:
        return f"{self.username} ({self.role})"


class Location(models.Model):
    """A grid cell in the 5x5 warehouse (A1-E5)."""

    code = models.CharField(max_length=10, unique=True)
    row = models.PositiveSmallIntegerField()
    col = models.CharField(max_length=1)
    is_transfer_point = models.BooleanField(default=False)

    class Meta:
        ordering = ["row", "col"]

    def __str__(self) -> str:
        return self.code


class Pallet(models.Model):
    """A pallet stored in or unloaded from the warehouse."""

    class Status(models.TextChoices):
        IN_STOCK = "in_stock", "In Stock"
        UNLOADED = "unloaded", "Unloaded"

    pallet_number = models.CharField(max_length=64)
    barcode = models.CharField(max_length=64)
    product_name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField()
    location = models.ForeignKey(
        Location,
        on_delete=models.PROTECT,
        related_name="pallets",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.IN_STOCK,
    )
    loaded_at = models.DateTimeField(default=timezone.now)
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="loaded_pallets",
    )
    unloaded_at = models.DateTimeField(null=True, blank=True)
    unloaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="unloaded_pallets",
        null=True,
        blank=True,
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["location"],
                condition=models.Q(status="in_stock"),
                name="unique_in_stock_pallet_per_location",
            ),
            models.UniqueConstraint(
                fields=["pallet_number"],
                condition=models.Q(status="in_stock"),
                name="unique_in_stock_pallet_number",
            ),
            models.UniqueConstraint(
                fields=["barcode"],
                condition=models.Q(status="in_stock"),
                name="unique_in_stock_barcode",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0),
                name="pallet_quantity_gt_zero",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.pallet_number} ({self.status})"


class StockMovement(models.Model):
    """Audit log entry for pallet load/unload operations."""

    class MovementType(models.TextChoices):
        LOAD = "load", "Load"
        UNLOAD = "unload", "Unload"

    pallet = models.ForeignKey(
        Pallet,
        on_delete=models.PROTECT,
        related_name="movements",
    )
    type = models.CharField(max_length=20, choices=MovementType.choices)
    location = models.ForeignKey(
        Location,
        on_delete=models.PROTECT,
        related_name="movements",
    )
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="stock_movements",
    )
    timestamp = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-timestamp"]

    def __str__(self) -> str:
        return f"{self.type} {self.pallet.pallet_number} @ {self.location.code}"


class Shuttle(models.Model):
    """Warehouse shuttle status record."""

    identifier = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=32, default="idle")
    battery_percent = models.PositiveSmallIntegerField()

    def __str__(self) -> str:
        return f"{self.identifier} ({self.status}, {self.battery_percent}%)"
