from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.utils import get_md5_hash_password

from .models import Location, Pallet, Shuttle, StockMovement, User


class RevokeAwareTokenRefreshSerializer(TokenRefreshSerializer):
    """Enforce SimpleJWT's CHECK_REVOKE_TOKEN on refresh tokens."""

    def validate(self, attrs):
        data = super().validate(attrs)
        if jwt_settings.CHECK_REVOKE_TOKEN:
            refresh = self.token_class(attrs["refresh"])
            user_id = refresh.payload.get(jwt_settings.USER_ID_CLAIM)
            if user_id:
                user = User.objects.filter(
                    **{jwt_settings.USER_ID_FIELD: user_id}
                ).first()
                if user is not None and (
                    refresh.get(jwt_settings.REVOKE_TOKEN_CLAIM)
                    != get_md5_hash_password(user.password)
                ):
                    raise AuthenticationFailed(
                        "The user's password has been changed.",
                        code="password_changed",
                    )
        return data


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


class DashboardSummarySerializer(serializers.Serializer):
    storage_locations = serializers.IntegerField()
    occupied = serializers.IntegerField()
    free = serializers.IntegerField()
    in_stock_pallets = serializers.IntegerField()
    total_quantity_in_stock = serializers.IntegerField()
    generated_at = serializers.DateTimeField()


class OccupancyHistoryPointSerializer(serializers.Serializer):
    date = serializers.DateField()
    occupied = serializers.IntegerField()
    free = serializers.IntegerField()
    basis = serializers.CharField()


class OccupancyHistoryResponseSerializer(serializers.Serializer):
    definition = serializers.CharField()
    history = OccupancyHistoryPointSerializer(many=True)


class InventoryPalletSerializer(serializers.ModelSerializer):
    location = serializers.CharField(source="location.code")
    loaded_by = serializers.CharField(source="loaded_by.username")

    class Meta:
        model = Pallet
        fields = [
            "id",
            "pallet_number",
            "barcode",
            "product_name",
            "quantity",
            "location",
            "loaded_at",
            "loaded_by",
        ]


class ActivityMovementSerializer(serializers.ModelSerializer):
    pallet_number = serializers.CharField(source="pallet.pallet_number")
    location = serializers.CharField(source="location.code")
    performed_by = serializers.CharField(source="performed_by.username")

    class Meta:
        model = StockMovement
        fields = [
            "id",
            "type",
            "pallet_number",
            "location",
            "performed_by",
            "timestamp",
        ]


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "role", "is_active", "date_joined"]


def _validate_user_password(password: str, user: User | None = None) -> str:
    if password != password.strip():
        raise serializers.ValidationError(
            "Password must not start or end with whitespace."
        )
    if len(password) > 128:
        raise serializers.ValidationError(
            "Password must be at most 128 characters long."
        )
    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(list(exc.messages))
    return password


class UserCreateSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=True)
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    role = serializers.ChoiceField(
        choices=[
            (User.Role.AUDITOR, "Auditor"),
            (User.Role.TECHNICIAN, "Technician"),
        ]
    )

    def validate_username(self, value: str) -> str:
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return value

    def validate(self, attrs):
        temp_user = User(username=attrs["username"], role=attrs["role"])
        try:
            _validate_user_password(attrs["password"], user=temp_user)
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"password": exc.detail})
        return attrs


class UserUpdateSerializer(serializers.Serializer):
    role = serializers.CharField(required=False)
    is_active = serializers.BooleanField(required=False)


class ResetPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_password(self, value: str) -> str:
        target_user = self.context.get("target_user")
        return _validate_user_password(value, user=target_user)

