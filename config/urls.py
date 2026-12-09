from django.contrib import admin
from django.urls import path

from core import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("audit-log/", views.audit_log, name="audit_log"),
    path("media/<path:path>", views.protected_media, name="protected_media"),
    path("admin/", admin.site.urls),
]
