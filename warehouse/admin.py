from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Location, Pallet, Shuttle, StockMovement, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "role", "is_active", "is_staff")
    list_filter = ("role", "is_active", "is_staff")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Warehouse Role", {"fields": ("role",)}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("Warehouse Role", {"fields": ("role",)}),
    )


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("code", "row", "col", "is_transfer_point")
    list_filter = ("is_transfer_point", "row", "col")
    search_fields = ("code",)


@admin.register(Pallet)
class PalletAdmin(admin.ModelAdmin):
    list_display = (
        "pallet_number",
        "barcode",
        "product_name",
        "quantity",
        "location",
        "status",
        "loaded_at",
    )
    list_filter = ("status", "location")
    search_fields = ("pallet_number", "barcode", "product_name")


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ("pallet", "type", "location", "performed_by", "timestamp")
    list_filter = ("type", "location")
    search_fields = ("pallet__pallet_number", "pallet__barcode")


@admin.register(Shuttle)
class ShuttleAdmin(admin.ModelAdmin):
    list_display = ("identifier", "status", "battery_percent")

