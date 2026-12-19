"""Root URL configuration."""
from django.urls import include, path

handler404 = "routing.exceptions.not_found_view"
handler500 = "routing.exceptions.server_error_view"

urlpatterns = [
    path("api/", include("routing.urls")),
]
