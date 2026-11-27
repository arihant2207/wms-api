from django.db.models import Prefetch
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Location, Pallet, Shuttle
from .serializers import (
    AuthMeSerializer,
    LocationSerializer,
    LocationsResponseSerializer,
    ShuttleSerializer,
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
