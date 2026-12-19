"""Root URL configuration."""
from django.urls import include, path, re_path

from routing.exceptions import not_found_view

handler404 = "routing.exceptions.not_found_view"
handler500 = "routing.exceptions.server_error_view"

urlpatterns = [
    path("api/", include("routing.urls")),
    # Catch-all so unknown URLs get the JSON envelope even when DEBUG is on.
    re_path(r"^.*$", not_found_view, {"exception": None}),
]
