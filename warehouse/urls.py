from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.permissions import AllowAny
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .views import (
    AuthMeView,
    HealthView,
    LocationListView,
    LocationUnloadView,
    PalletLoadView,
    ShuttleDetailView,
)

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("api/auth/login/", TokenObtainPairView.as_view(), name="auth-login"),
    path("api/auth/refresh/", TokenRefreshView.as_view(), name="auth-refresh"),
    path("api/auth/me/", AuthMeView.as_view(), name="auth-me"),
    path("api/locations/", LocationListView.as_view(), name="location-list"),
    path(
        "api/locations/<str:code>/unload/",
        LocationUnloadView.as_view(),
        name="location-unload",
    ),
    path("api/pallets/load/", PalletLoadView.as_view(), name="pallet-load"),
    path("api/shuttle/", ShuttleDetailView.as_view(), name="shuttle-detail"),
    path(
        "api/schema/",
        SpectacularAPIView.as_view(permission_classes=[AllowAny]),
        name="schema",
    ),
    path(
        "api/docs/",
        SpectacularSwaggerView.as_view(
            url_name="schema", permission_classes=[AllowAny]
        ),
        name="swagger-ui",
    ),
]
