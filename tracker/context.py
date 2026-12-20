from django.conf import settings


def app_context(request):
    return {"OPEN_SIGNUP": settings.OPEN_SIGNUP, "DEMO_ENABLED": settings.DEMO_ENABLED, "APP_VERSION": "0.1.0"}
