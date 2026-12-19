import pytest
from django.test import override_settings
from django.urls import reverse
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from tracker.models import AuditEvent, Item

pytestmark = pytest.mark.django_db


def test_passwords_use_argon2(alice):
    assert alice.password.startswith("argon2")


def test_security_headers(client):
    r = client.get("/")
    csp = r["Content-Security-Policy"]
    assert "default-src 'self'" in csp and "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert "frame-ancestors 'none'" in csp
    assert r["X-Frame-Options"] == "DENY" and r["X-Content-Type-Options"] == "nosniff"
    assert "camera=(self)" in r["Permissions-Policy"]


def test_private_pages_are_not_cached(client_a):
    assert "no-store" in client_a.get(reverse("tracker:dashboard"))["Cache-Control"]


def test_login_and_audit(client, alice):
    r = client.post(reverse("accounts:login"), {"username": "alice", "password": "correct-horse-battery"})
    assert r.status_code == 302 and AuditEvent.objects.filter(owner=alice, action="login").exists()


def test_login_rate_limit(client, alice):
    for _ in range(10):
        client.post(reverse("accounts:login"), {"username": "alice", "password": "wrong"})
    r = client.post(reverse("accounts:login"), {"username": "alice", "password": "correct-horse-battery"})
    assert b"Too many attempts" in r.content and "_auth_user_id" not in client.session


def test_open_redirect_blocked(client, alice):
    r = client.post(reverse("accounts:login") + "?next=https://evil.example/",
                    {"username": "alice", "password": "correct-horse-battery", "next": "https://evil.example/"})
    assert r["Location"] == reverse("tracker:dashboard")


def code(device):
    return f"{totp(device.bin_key, step=device.step, t0=device.t0, digits=device.digits):06d}"


def test_two_factor_setup_and_login(client_a, client, alice):
    client_a.get(reverse("accounts:twofa_setup"))
    device = TOTPDevice.objects.get(user=alice)
    client_a.post(reverse("accounts:twofa_setup"), {"token": code(device)})
    device.refresh_from_db()
    assert device.confirmed
    client_a.logout()

    r = client.post(reverse("accounts:login"), {"username": "alice", "password": "correct-horse-battery"})
    assert r["Location"] == reverse("accounts:verify") and "_auth_user_id" not in client.session
    assert client.get(reverse("tracker:dashboard")).status_code == 302  # not signed in yet
    r = client.post(reverse("accounts:verify"), {"token": "000000"})
    assert b"didn" in r.content
    device.refresh_from_db()
    device.last_t = -1  # setup used this time step's code
    device.throttle_reset(commit=False)  # django-otp also slows down retries after a wrong code
    device.save()
    r = client.post(reverse("accounts:verify"), {"token": code(device)})
    assert r.status_code == 302 and client.get(reverse("tracker:dashboard")).status_code == 200


def test_signup_can_be_closed(client):
    with override_settings(OPEN_SIGNUP=False):
        assert client.get(reverse("accounts:signup")).status_code == 404
    r = client.post(reverse("accounts:signup"), {"username": "newbie", "password1": "a-long-enough-pass!",
                                                 "password2": "a-long-enough-pass!"})
    assert r.status_code == 302


def test_demo_account(client):
    r = client.post(reverse("accounts:demo"))
    assert r.status_code == 302 and Item.objects.count() == 54
    assert client.get(reverse("tracker:dashboard")).status_code == 200


def test_delete_account_needs_password(client_a, alice):
    client_a.post(reverse("accounts:delete"), {"password": "nope"})
    assert type(alice).objects.filter(pk=alice.pk).exists()
    client_a.post(reverse("accounts:delete"), {"password": "correct-horse-battery"})
    assert not type(alice).objects.filter(pk=alice.pk).exists()


def test_logout_is_post_only(client_a):
    assert client_a.get(reverse("accounts:logout")).status_code == 405


def test_no_card_data_anywhere():
    """The old class project stored raw card numbers and CVVs. Nothing like that may come back."""
    from django.apps import apps
    names = {f.name.lower() for m in apps.get_models() for f in m._meta.get_fields()}
    assert not names & {"cardnumber", "card_number", "cvv", "cvc"}
