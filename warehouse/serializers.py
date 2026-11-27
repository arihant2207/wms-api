from rest_framework import serializers

from .models import Location, Pallet, Shuttle


class AuthMeSerializer(serializers.Serializer):
    username = serializers.CharField()
    role = serializers.CharField()


class PalletSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Pallet
        fields = [
            "id",
            "pallet_number",
            "barcode",
            "product_name",
            "quantity",
            "loaded_at",
        ]


class LocationSerializer(serializers.ModelSerializer):
    state = serializers.SerializerMethodField()
    pallet = serializers.SerializerMethodField()

    class Meta:
        model = Location
        fields = [
            "code",
            "row",
            "col",
            "is_transfer_point",
            "state",
            "pallet",
        ]

    def _get_in_stock_pallet(self, obj: Location) -> Pallet | None:
        pallets = getattr(obj, "in_stock_pallets", None)
        if pallets is None:
            return obj.pallets.filter(status=Pallet.Status.IN_STOCK).first()
        return pallets[0] if pallets else None

    def get_state(self, obj: Location) -> str:
        if obj.is_transfer_point:
            return "transfer"
        return "occupied" if self._get_in_stock_pallet(obj) is not None else "free"

    def get_pallet(self, obj: Location) -> dict | None:
        if obj.is_transfer_point:
            return None
        pallet = self._get_in_stock_pallet(obj)
        if pallet is None:
            return None
        return PalletSummarySerializer(pallet).data


class LocationsResponseSerializer(serializers.Serializer):
    server_time = serializers.DateTimeField()
    locations = LocationSerializer(many=True)


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = [
            "identifier",
            "status",
            "battery_percent",
        ]


class LoadPalletSerializer(serializers.Serializer):
    pallet_number = serializers.CharField(max_length=50, trim_whitespace=True)
    barcode = serializers.CharField(max_length=64, trim_whitespace=True)
    product_name = serializers.CharField(max_length=120, trim_whitespace=True)
    quantity = serializers.IntegerField(min_value=1, max_value=1_000_000)
    location_code = serializers.CharField(max_length=10, trim_whitespace=True)

    def validate_location_code(self, value: str) -> str:
        return value.strip().upper()


class LocationBriefSerializer(serializers.ModelSerializer):
    class Meta:
        model = Location
        fields = ["code", "row", "col", "is_transfer_point"]


class PalletOperationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Pallet
        fields = [
            "id",
            "pallet_number",
            "barcode",
            "product_name",
            "quantity",
            "status",
            "loaded_at",
            "unloaded_at",
        ]


class StockOperationResponseSerializer(serializers.Serializer):
    pallet = PalletOperationSerializer()
    location = LocationBriefSerializer()

