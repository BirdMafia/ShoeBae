from django.urls import path

from . import views

app_name = "accounts"
urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("login/verify/", views.verify_view, name="verify"),
    path("logout/", views.logout_view, name="logout"),
    path("signup/", views.signup_view, name="signup"),
    path("demo/", views.demo_view, name="demo"),
    path("security/", views.security_view, name="security"),
    path("security/2fa/", views.twofa_setup, name="twofa_setup"),
    path("security/2fa/off/", views.twofa_disable, name="twofa_disable"),
    path("delete/", views.delete_account, name="delete"),
]
