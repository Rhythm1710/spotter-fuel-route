from django.urls import path

from fuel import views

urlpatterns = [
    path("", views.home, name="home"),
    path("api/route/", views.route_api, name="route_api"),
    path("map/", views.map_page, name="map"),
]
