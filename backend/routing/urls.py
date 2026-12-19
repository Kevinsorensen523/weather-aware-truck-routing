from django.urls import path

from routing.views import HealthView, PlaceSuggestView, RoutePlanView, RulesCheckView

urlpatterns = [
    path("health/", HealthView.as_view(), name="health"),
    path("routes/plan/", RoutePlanView.as_view(), name="route-plan"),
    path("rules/check/", RulesCheckView.as_view(), name="rules-check"),
    path("places/suggest/", PlaceSuggestView.as_view(), name="place-suggest"),
]
