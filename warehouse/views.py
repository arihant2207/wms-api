from django.db import IntegrityError, transaction
from django.db.models import Prefetch
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .exceptions import WarehouseAPIError
from .models import Location, Pallet, Shuttle, StockMovement
from .permissions import IsTechnicianOrAdmin
from .serializers import (
    AuthMeSerializer,
    LoadPalletSerializer,
    LocationSerializer,
    LocationsResponseSerializer,
    ShuttleSerializer,
    StockOperationResponseSerializer,
)


class HealthView(APIView):
    """Unauthenticated health check endpoint."""

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(responses={200: dict})
    def get(self, request):
        return Response({"status": "ok"}, status=status.HTTP_200_OK)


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

    @extend_schema(responses={200: StockOperationResponseSerializer})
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
