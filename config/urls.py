from django.urls import path

from accounts import views as accounts
from warehouse import views as warehouse

urlpatterns = [
    path("health/", warehouse.health),
    path("api/auth/login/", accounts.login),
    path("api/auth/logout/", accounts.logout),
    path("api/auth/me/", accounts.me),
    path("api/users/", accounts.UserList.as_view()),
    path("api/users/<int:pk>/", accounts.UserDetail.as_view()),
    path("api/users/<int:pk>/set-password/", accounts.set_password),
    path("api/warehouse/", warehouse.warehouse),
    path("api/pallets/", warehouse.pallets),
    path("api/pallets/load/", warehouse.load),
    path("api/locations/<str:code>/unload/", warehouse.unload),
    path("api/dashboard/", warehouse.dashboard),
    path("api/shuttle/", warehouse.shuttle),
]
