from django.urls import path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.permissions import AllowAny
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from .views import (
    AuthMeView,
    DashboardActivityView,
    DashboardInventoryView,
    DashboardOccupancyHistoryView,
    DashboardSummaryView,
    HealthView,
    LocationListView,
    LocationUnloadView,
    PalletLoadView,
    ShuttleDetailView,
    UserDetailView,
    UserListCreateView,
    UserResetPasswordView,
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
        "api/dashboard/summary/",
        DashboardSummaryView.as_view(),
        name="dashboard-summary",
    ),
    path(
        "api/dashboard/occupancy-history/",
        DashboardOccupancyHistoryView.as_view(),
        name="dashboard-occupancy-history",
    ),
    path(
        "api/dashboard/inventory/",
        DashboardInventoryView.as_view(),
        name="dashboard-inventory",
    ),
    path(
        "api/dashboard/activity/",
        DashboardActivityView.as_view(),
        name="dashboard-activity",
    ),
    path("api/users/", UserListCreateView.as_view(), name="user-list-create"),
    path("api/users/<int:user_id>/", UserDetailView.as_view(), name="user-detail"),
    path(
        "api/users/<int:user_id>/reset-password/",
        UserResetPasswordView.as_view(),
        name="user-reset-password",
    ),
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
