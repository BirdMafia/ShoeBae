from django.contrib import admin
from django.urls import include, path
from django_otp.admin import OTPAdminSite

from tracker import pwa

# The admin requires a two-factor code (set one up under Settings > Security first).
admin.site.__class__ = OTPAdminSite

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("manifest.webmanifest", pwa.manifest, name="manifest"),
    path("sw.js", pwa.service_worker, name="service-worker"),
    path("offline/", pwa.offline, name="offline"),
    path("", include("tracker.urls")),
]
