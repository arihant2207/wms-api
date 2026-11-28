from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView

from .exceptions import WarehouseAPIError
from .models import Location, Pallet, Shuttle, StockMovement, User
from .permissions import IsAdmin, IsAuditorOrAdmin, IsTechnicianOrAdmin
from .serializers import (
    ActivityMovementSerializer,
    AuthMeSerializer,
    DashboardSummarySerializer,
    InventoryPalletSerializer,
    LoadPalletSerializer,
    LocationSerializer,
    LocationsResponseSerializer,
    OccupancyHistoryResponseSerializer,
    ResetPasswordSerializer,
    ShuttleSerializer,
    StockOperationResponseSerializer,
    UserCreateSerializer,
    UserSerializer,
    UserUpdateSerializer,
)


class HealthView(APIView):
    """Unauthenticated health check endpoint."""

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(responses={200: dict})
    def get(self, request):
        return Response({"status": "ok"}, status=status.HTTP_200_OK)


class LoginView(TokenObtainPairView):
    """Obtain JWT access and refresh tokens (rate-limited)."""

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"


class AuthMeView(APIView):
    """Return the authenticated user's username and role."""

    @extend_schema(responses={200: AuthMeSerializer})
    def get(self, request):
        serializer = AuthMeSerializer(
            {"username": request.user.username, "role": request.user.role}
        )
        return Response(serializer.data, status=status.HTTP_200_OK)


class LocationListView(APIView):
    """Return all 25 warehouse locations in row-major order with live occupancy."""

    @extend_schema(responses={200: LocationsResponseSerializer})
    def get(self, request):
        in_stock_prefetch = Prefetch(
            "pallets",
            queryset=Pallet.objects.filter(status=Pallet.Status.IN_STOCK),
            to_attr="in_stock_pallets",
        )
        locations = (
            Location.objects.order_by("row", "col")
            .prefetch_related(in_stock_prefetch)
        )
        return Response(
            {
                "server_time": timezone.now(),
                "locations": LocationSerializer(locations, many=True).data,
            },
            status=status.HTTP_200_OK,
        )


class ShuttleDetailView(APIView):
    """Return the warehouse shuttle status."""

    @extend_schema(responses={200: ShuttleSerializer})
    def get(self, request):
        shuttle = Shuttle.objects.order_by("id").first()
        if shuttle is None:
            raise NotFound("Shuttle not configured.")
        return Response(ShuttleSerializer(shuttle).data, status=status.HTTP_200_OK)


def _is_location_occupied(location: Location) -> bool:
    return Pallet.objects.filter(
        location=location, status=Pallet.Status.IN_STOCK
    ).exists()


def _map_integrity_error(
    exc: IntegrityError,
    location_code: str,
    pallet_number: str,
    barcode: str,
) -> WarehouseAPIError:
    msg = str(exc)
    if (
        "unique_in_stock_pallet_per_location" in msg
        or "warehouse_pallet.location_id" in msg
    ):
        return WarehouseAPIError(
            f"Location '{location_code}' is already occupied.",
            code="location_occupied",
            status_code=status.HTTP_409_CONFLICT,
            fields={"location_code": [f"Location '{location_code}' is already occupied."]},
        )
    if (
        "unique_in_stock_pallet_number" in msg
        or "warehouse_pallet.pallet_number" in msg
    ):
        return WarehouseAPIError(
            f"Pallet number '{pallet_number}' is already in stock.",
            code="pallet_number_in_use",
            status_code=status.HTTP_409_CONFLICT,
            fields={"pallet_number": [f"Pallet number '{pallet_number}' is already in stock."]},
        )
    if "unique_in_stock_barcode" in msg or "warehouse_pallet.barcode" in msg:
        return WarehouseAPIError(
            f"Barcode '{barcode}' is already in stock.",
            code="barcode_in_use",
            status_code=status.HTTP_409_CONFLICT,
            fields={"barcode": [f"Barcode '{barcode}' is already in stock."]},
        )
    return WarehouseAPIError(
        "Operation conflicted with an existing stock record.",
        code="conflict",
        status_code=status.HTTP_409_CONFLICT,
    )


class PalletLoadView(APIView):
    """Load a new pallet into a free storage location."""

    permission_classes = [IsTechnicianOrAdmin]

    @extend_schema(
        request=LoadPalletSerializer,
        responses={201: StockOperationResponseSerializer},
    )
    def post(self, request):
        serializer = LoadPalletSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        pallet_number = data["pallet_number"]
        barcode = data["barcode"]
        product_name = data["product_name"]
        quantity = data["quantity"]
        location_code = data["location_code"]

        with transaction.atomic():
            location = (
                Location.objects.select_for_update()
                .filter(code=location_code)
                .first()
            )
            if location is None:
                raise WarehouseAPIError(
                    f"Location '{location_code}' does not exist.",
                    code="location_not_found",
                    status_code=status.HTTP_404_NOT_FOUND,
                    fields={"location_code": [f"Location '{location_code}' does not exist."]},
                )
            if location.is_transfer_point:
                raise WarehouseAPIError(
                    "Transfer point A1 cannot be used for storage.",
                    code="transfer_point_not_storage",
                    status_code=status.HTTP_400_BAD_REQUEST,
                    fields={"location_code": ["Transfer point A1 cannot be used for storage."]},
                )
            if _is_location_occupied(location):
                raise WarehouseAPIError(
                    f"Location '{location.code}' is already occupied.",
                    code="location_occupied",
                    status_code=status.HTTP_409_CONFLICT,
                    fields={"location_code": [f"Location '{location.code}' is already occupied."]},
                )
            if Pallet.objects.filter(
                pallet_number=pallet_number, status=Pallet.Status.IN_STOCK
            ).exists():
                raise WarehouseAPIError(
                    f"Pallet number '{pallet_number}' is already in stock.",
                    code="pallet_number_in_use",
                    status_code=status.HTTP_409_CONFLICT,
                    fields={"pallet_number": [f"Pallet number '{pallet_number}' is already in stock."]},
                )
            if Pallet.objects.filter(
                barcode=barcode, status=Pallet.Status.IN_STOCK
            ).exists():
                raise WarehouseAPIError(
                    f"Barcode '{barcode}' is already in stock.",
                    code="barcode_in_use",
                    status_code=status.HTTP_409_CONFLICT,
                    fields={"barcode": [f"Barcode '{barcode}' is already in stock."]},
                )

            now = timezone.now()
            try:
                with transaction.atomic():
                    pallet = Pallet.objects.create(
                        pallet_number=pallet_number,
                        barcode=barcode,
                        product_name=product_name,
                        quantity=quantity,
                        location=location,
                        status=Pallet.Status.IN_STOCK,
                        loaded_at=now,
                        loaded_by=request.user,
                    )
                    StockMovement.objects.create(
                        pallet=pallet,
                        type=StockMovement.MovementType.LOAD,
                        location=location,
                        performed_by=request.user,
                        timestamp=now,
                    )
            except IntegrityError as exc:
                raise _map_integrity_error(
                    exc, location.code, pallet_number, barcode
                ) from exc

        payload = StockOperationResponseSerializer(
            {"pallet": pallet, "location": location}
        ).data
        return Response(payload, status=status.HTTP_201_CREATED)


class LocationUnloadView(APIView):
    """Unload the in-stock pallet from a storage location."""

    permission_classes = [IsTechnicianOrAdmin]

    @extend_schema(request=None, responses={200: StockOperationResponseSerializer})
    def post(self, request, code: str):
        normalized_code = code.strip().upper()

        with transaction.atomic():
            location = (
                Location.objects.select_for_update()
                .filter(code=normalized_code)
                .first()
            )
            if location is None:
                raise WarehouseAPIError(
                    f"Location '{normalized_code}' does not exist.",
                    code="location_not_found",
                    status_code=status.HTTP_404_NOT_FOUND,
                    fields={"code": [f"Location '{normalized_code}' does not exist."]},
                )
            if location.is_transfer_point:
                raise WarehouseAPIError(
                    "Transfer point A1 cannot be unloaded.",
                    code="transfer_point_not_storage",
                    status_code=status.HTTP_400_BAD_REQUEST,
                    fields={"code": ["Transfer point A1 cannot be unloaded."]},
                )

            pallet = (
                Pallet.objects.select_for_update()
                .filter(location=location, status=Pallet.Status.IN_STOCK)
                .first()
            )
            if pallet is None:
                raise WarehouseAPIError(
                    f"Location '{location.code}' is empty.",
                    code="location_empty",
                    status_code=status.HTTP_409_CONFLICT,
                    fields={"code": [f"Location '{location.code}' is empty."]},
                )

            now = timezone.now()
            pallet.status = Pallet.Status.UNLOADED
            pallet.unloaded_at = now
            pallet.unloaded_by = request.user
            pallet.save(update_fields=["status", "unloaded_at", "unloaded_by"])

            StockMovement.objects.create(
                pallet=pallet,
                type=StockMovement.MovementType.UNLOAD,
                location=location,
                performed_by=request.user,
                timestamp=now,
            )

        payload = StockOperationResponseSerializer(
            {"pallet": pallet, "location": location}
        ).data
        return Response(payload, status=status.HTTP_200_OK)


KOLKATA_TZ = ZoneInfo("Asia/Kolkata")
OCCUPANCY_DEFINITION = (
    "Calendar days run 00:00 to 24:00 in Asia/Kolkata. Past days report the "
    "end-of-day occupied count (pallets with loaded_at <= end of day and "
    "unloaded_at is null or > end of day; basis='end_of_day'). Today reports "
    "the live in_stock count (basis='live'). Free = 24 - occupied."
)


class InventoryPagination(LimitOffsetPagination):
    default_limit = 50
    max_limit = 100


class DashboardSummaryView(APIView):
    """Return live warehouse summary metrics."""

    permission_classes = [IsAuditorOrAdmin]

    @extend_schema(responses={200: DashboardSummarySerializer})
    def get(self, request):
        storage_locations = Location.objects.filter(is_transfer_point=False).count()
        agg = Pallet.objects.filter(status=Pallet.Status.IN_STOCK).aggregate(
            total_qty=Coalesce(Sum("quantity"), 0),
        )
        in_stock_count = Pallet.objects.filter(status=Pallet.Status.IN_STOCK).count()
        occupied = in_stock_count
        return Response(
            {
                "storage_locations": storage_locations,
                "occupied": occupied,
                "free": max(storage_locations - occupied, 0),
                "in_stock_pallets": in_stock_count,
                "total_quantity_in_stock": agg["total_qty"],
                "generated_at": timezone.now(),
            },
            status=status.HTTP_200_OK,
        )


class DashboardOccupancyHistoryView(APIView):
    """Return daily occupancy history over the last N calendar days in Asia/Kolkata."""

    permission_classes = [IsAuditorOrAdmin]

    @extend_schema(responses={200: OccupancyHistoryResponseSerializer})
    def get(self, request):
        raw_days = request.query_params.get("days", "7")
        try:
            days = int(raw_days)
        except (TypeError, ValueError):
            raise WarehouseAPIError(
                "days must be an integer between 1 and 31.",
                code="invalid",
                status_code=status.HTTP_400_BAD_REQUEST,
                fields={"days": ["days must be an integer between 1 and 31."]},
            )
        if not (1 <= days <= 31):
            raise WarehouseAPIError(
                "days must be an integer between 1 and 31.",
                code="invalid",
                status_code=status.HTTP_400_BAD_REQUEST,
                fields={"days": ["days must be an integer between 1 and 31."]},
            )

        storage_locations = Location.objects.filter(is_transfer_point=False).count()
        live_occupied = Pallet.objects.filter(status=Pallet.Status.IN_STOCK).count()

        today = timezone.now().astimezone(KOLKATA_TZ).date()
        pallet_spans: list[tuple[datetime, datetime | None]] = []
        if days > 1:
            earliest_day = today - timedelta(days=days - 1)
            yesterday = today - timedelta(days=1)
            earliest_eod = datetime.combine(
                earliest_day, time(23, 59, 59, 999999), tzinfo=KOLKATA_TZ
            )
            yesterday_eod = datetime.combine(
                yesterday, time(23, 59, 59, 999999), tzinfo=KOLKATA_TZ
            )
            pallet_spans = list(
                Pallet.objects.filter(loaded_at__lte=yesterday_eod)
                .filter(Q(unloaded_at__isnull=True) | Q(unloaded_at__gt=earliest_eod))
                .values_list("loaded_at", "unloaded_at")
            )

        history = []
        for offset in range(-(days - 1), 1):
            day = today + timedelta(days=offset)
            if offset == 0:
                occupied = live_occupied
                basis = "live"
            else:
                eod = datetime.combine(
                    day, time(23, 59, 59, 999999), tzinfo=KOLKATA_TZ
                )
                occupied = sum(
                    1
                    for loaded_at, unloaded_at in pallet_spans
                    if loaded_at <= eod and (unloaded_at is None or unloaded_at > eod)
                )
                basis = "end_of_day"

            history.append(
                {
                    "date": day.isoformat(),
                    "occupied": occupied,
                    "free": max(storage_locations - occupied, 0),
                    "basis": basis,
                }
            )

        return Response(
            {
                "definition": OCCUPANCY_DEFINITION,
                "history": history,
            },
            status=status.HTTP_200_OK,
        )


class DashboardInventoryView(APIView):
    """Return paginated current in-stock pallets ordered by location."""

    permission_classes = [IsAuditorOrAdmin]

    @extend_schema(responses={200: InventoryPalletSerializer(many=True)})
    def get(self, request):
        queryset = (
            Pallet.objects.filter(status=Pallet.Status.IN_STOCK)
            .select_related("location", "loaded_by")
            .order_by("location__row", "location__col", "id")
        )
        paginator = InventoryPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        serializer = InventoryPalletSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class DashboardActivityView(APIView):
    """Return the latest StockMovement rows, newest first."""

    permission_classes = [IsAuditorOrAdmin]

    @extend_schema(responses={200: ActivityMovementSerializer(many=True)})
    def get(self, request):
        raw_limit = request.query_params.get("limit", "20")
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            raise WarehouseAPIError(
                "limit must be an integer between 1 and 100.",
                code="invalid",
                status_code=status.HTTP_400_BAD_REQUEST,
                fields={"limit": ["limit must be an integer between 1 and 100."]},
            )
        if not (1 <= limit <= 100):
            raise WarehouseAPIError(
                "limit must be an integer between 1 and 100.",
                code="invalid",
                status_code=status.HTTP_400_BAD_REQUEST,
                fields={"limit": ["limit must be an integer between 1 and 100."]},
            )

        movements = (
            StockMovement.objects.select_related("pallet", "location", "performed_by")
            .order_by("-timestamp", "-id")[:limit]
        )
        return Response(
            {"results": ActivityMovementSerializer(movements, many=True).data},
            status=status.HTTP_200_OK,
        )


class UserListCreateView(APIView):
    """List users or create an auditor/technician account."""

    permission_classes = [IsAdmin]

    @extend_schema(responses={200: UserSerializer(many=True)})
    def get(self, request):
        users = User.objects.order_by("id")
        return Response(UserSerializer(users, many=True).data, status=status.HTTP_200_OK)

    @extend_schema(request=UserCreateSerializer, responses={201: UserSerializer})
    def post(self, request):
        raw_role = request.data.get("role") if isinstance(request.data, dict) else None
        if raw_role == User.Role.ADMIN:
            raise WarehouseAPIError(
                "Admin accounts cannot be created via this endpoint.",
                code="role_not_allowed",
                status_code=status.HTTP_400_BAD_REQUEST,
                fields={"role": ["Role must be auditor or technician."]},
            )
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        user = User.objects.create_user(
            username=data["username"],
            password=data["password"],
            role=data["role"],
        )
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class UserDetailView(APIView):
    """Retrieve or update (role/is_active) a user account."""

    permission_classes = [IsAdmin]

    def _get_user(self, user_id: int) -> User:
        user = User.objects.filter(id=user_id).first()
        if user is None:
            raise NotFound("User not found.")
        return user

    @extend_schema(responses={200: UserSerializer})
    def get(self, request, user_id: int):
        user = self._get_user(user_id)
        return Response(UserSerializer(user).data, status=status.HTTP_200_OK)

    @extend_schema(request=UserUpdateSerializer, responses={200: UserSerializer})
    def patch(self, request, user_id: int):
        target = self._get_user(user_id)
        serializer = UserUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if "role" in data:
            new_role = data["role"]
            if target.id == request.user.id and new_role != target.role:
                raise WarehouseAPIError(
                    "You cannot change your own role.",
                    code="cannot_change_own_role",
                    status_code=status.HTTP_400_BAD_REQUEST,
                    fields={"role": ["You cannot change your own role."]},
                )
            if target.role == User.Role.ADMIN and new_role != User.Role.ADMIN:
                raise WarehouseAPIError(
                    "Admin accounts cannot have their role changed.",
                    code="cannot_change_admin_role",
                    status_code=status.HTTP_400_BAD_REQUEST,
                    fields={"role": ["Admin accounts cannot have their role changed."]},
                )
            if new_role not in (User.Role.AUDITOR, User.Role.TECHNICIAN):
                if not (target.role == User.Role.ADMIN and new_role == User.Role.ADMIN):
                    raise WarehouseAPIError(
                        "Role must be auditor or technician.",
                        code="role_not_allowed",
                        status_code=status.HTTP_400_BAD_REQUEST,
                        fields={"role": ["Role must be auditor or technician."]},
                    )

        if "is_active" in data and data["is_active"] is False:
            if target.id == request.user.id:
                raise WarehouseAPIError(
                    "You cannot deactivate your own account.",
                    code="cannot_deactivate_self",
                    status_code=status.HTTP_400_BAD_REQUEST,
                    fields={"is_active": ["You cannot deactivate your own account."]},
                )
            if (
                target.role == User.Role.ADMIN
                and target.is_active
                and not User.objects.filter(role=User.Role.ADMIN, is_active=True)
                .exclude(id=target.id)
                .exists()
            ):
                raise WarehouseAPIError(
                    "The last active admin cannot be deactivated.",
                    code="cannot_deactivate_last_admin",
                    status_code=status.HTTP_400_BAD_REQUEST,
                    fields={"is_active": ["The last active admin cannot be deactivated."]},
                )

        update_fields = []
        if "role" in data and data["role"] != target.role:
            target.role = data["role"]
            update_fields.append("role")
        if "is_active" in data and data["is_active"] != target.is_active:
            target.is_active = data["is_active"]
            update_fields.append("is_active")

        if update_fields:
            target.save(update_fields=update_fields)

        return Response(UserSerializer(target).data, status=status.HTTP_200_OK)


class UserResetPasswordView(APIView):
    """Reset a user's password (admin only)."""

    permission_classes = [IsAdmin]

    @extend_schema(request=ResetPasswordSerializer, responses={204: None})
    def post(self, request, user_id: int):
        target = User.objects.filter(id=user_id).first()
        if target is None:
            raise NotFound("User not found.")

        serializer = ResetPasswordSerializer(
            data=request.data, context={"target_user": target}
        )
        serializer.is_valid(raise_exception=True)
        target.set_password(serializer.validated_data["password"])
        target.save(update_fields=["password"])
        return Response(status=status.HTTP_204_NO_CONTENT)
