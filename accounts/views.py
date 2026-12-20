from __future__ import annotations

import base64
import io
import secrets

import qrcode
import qrcode.image.svg
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django_otp import login as otp_login
from django_otp.plugins.otp_totp.models import TOTPDevice

from tracker.models import AuditEvent, audit, client_ip, profile_for

from . import ratelimit
from .forms import LoginForm, PasswordConfirmForm, SignupForm, TokenForm

PENDING = "pending_2fa_user"


def _next(request, default="tracker:dashboard"):
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, {request.get_host()}, require_https=request.is_secure()):
        return nxt
    return default


def _device(user):
    return TOTPDevice.objects.filter(user=user, confirmed=True).first()


def login_view(request):
    if request.user.is_authenticated:
        return redirect("tracker:dashboard")
    form = LoginForm(request.POST or None)
    ip = client_ip(request) or ""
    if request.method == "POST" and form.is_valid():
        username = form.cleaned_data["username"].strip().lower()
        if ratelimit.blocked("login", ip, username):
            form.add_error(None, "Too many attempts. Wait 15 minutes and try again.")
        else:
            user = authenticate(request, username=form.cleaned_data["username"], password=form.cleaned_data["password"])
            if user is None:
                ratelimit.hit("login", ip, username)
                form.add_error(None, "That username and password don't match.")
            else:
                ratelimit.reset("login", username)
                if _device(user):
                    request.session.cycle_key()
                    request.session[PENDING] = user.pk
                    request.session["pending_next"] = _next(request, "")
                    return redirect("accounts:verify")
                login(request, user)
                audit(request, "login")
                return redirect(_next(request))
    return render(request, "accounts/login.html", {"form": form, "next": request.GET.get("next", "")})


def verify_view(request):
    user_id = request.session.get(PENDING)
    if not user_id:
        return redirect("accounts:login")
    user = get_user_model().objects.filter(pk=user_id).first()
    device = _device(user) if user else None
    if not device:
        request.session.pop(PENDING, None)
        return redirect("accounts:login")
    form = TokenForm(request.POST or None)
    ip = client_ip(request) or ""
    if request.method == "POST" and form.is_valid():
        if ratelimit.blocked("otp", ip, str(user.pk)):
            form.add_error(None, "Too many attempts. Wait 15 minutes and try again.")
        elif device.verify_token(form.cleaned_data["token"]):
            nxt = request.session.pop("pending_next", "") or "tracker:dashboard"
            request.session.pop(PENDING, None)
            user.backend = "django.contrib.auth.backends.ModelBackend"
            login(request, user)
            otp_login(request, device)
            ratelimit.reset("otp", str(user.pk))
            audit(request, "login", "with two-factor code")
            return redirect(nxt)
        else:
            ratelimit.hit("otp", ip, str(user.pk))
            form.add_error("token", "That code didn't work. Codes change every 30 seconds.")
    return render(request, "accounts/verify.html", {"form": form})


@require_POST
def logout_view(request):
    logout(request)
    return redirect("tracker:home")


def signup_view(request):
    if not settings.OPEN_SIGNUP:
        raise Http404
    if request.user.is_authenticated:
        return redirect("tracker:dashboard")
    form = SignupForm(request.POST or None)
    if request.method == "POST":
        ip = client_ip(request) or ""
        if ratelimit.blocked("signup", ip):
            form.add_error(None, "Too many sign-ups from here. Try again later.")
        elif form.is_valid():
            ratelimit.hit("signup", ip)
            user = form.save()
            profile_for(user)
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            audit(request, "signup")
            messages.success(request, "Welcome! Add your first pair, or import a sales report.")
            return redirect("tracker:dashboard")
    return render(request, "accounts/signup.html", {"form": form})


@require_POST
def demo_view(request):
    """Start a throwaway account filled with sample data (deleted after a day)."""
    if not settings.DEMO_ENABLED:
        raise Http404
    ip = client_ip(request) or ""
    if ratelimit.blocked("demo", ip):
        messages.error(request, "Too many demo accounts from here. Try again later.")
        return redirect("tracker:home")
    ratelimit.hit("demo", ip)
    from tracker.demo import seed

    User = get_user_model()
    user = User.objects.create_user(username=f"demo-{secrets.token_hex(4)}")
    user.set_unusable_password()
    user.save()
    profile = profile_for(user)
    profile.is_demo = True
    profile.save()
    seed(user)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    messages.info(request, "This is a demo account with sample data. It's deleted after 24 hours.")
    return redirect("tracker:dashboard")


@login_required
def security_view(request):
    device = _device(request.user)
    pw_form = PasswordChangeForm(request.user, request.POST or None) if request.user.has_usable_password() else None
    if request.method == "POST" and pw_form is not None and pw_form.is_valid():
        pw_form.save()
        update_session_auth_hash(request, pw_form.user)
        audit(request, "password.change")
        messages.success(request, "Password changed.")
        return redirect("accounts:security")
    return render(request, "accounts/security.html", {
        "device": device, "pw_form": pw_form,
        "events": AuditEvent.objects.filter(owner=request.user)[:30],
    })


def _qr_svg(uri: str) -> str:
    img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


@login_required
def twofa_setup(request):
    if _device(request.user):
        return redirect("accounts:security")
    device = TOTPDevice.objects.filter(user=request.user, confirmed=False).first()
    if device is None:
        device = TOTPDevice.objects.create(user=request.user, name="Authenticator app", confirmed=False)
    form = TokenForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if device.verify_token(form.cleaned_data["token"]):
            device.confirmed = True
            device.save()
            otp_login(request, device)
            audit(request, "2fa.enable")
            messages.success(request, "Two-factor login is on. You'll need a code from your app each time you sign in.")
            return redirect("accounts:security")
        form.add_error("token", "That code didn't match. Check your phone's clock and try the newest code.")
    secret = base64.b32encode(device.bin_key).decode().rstrip("=")
    return render(request, "accounts/twofa_setup.html", {
        "form": form, "qr": _qr_svg(device.config_url), "secret": " ".join(secret[i:i + 4] for i in range(0, len(secret), 4)),
    })


@login_required
def twofa_disable(request):
    form = PasswordConfirmForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if request.user.check_password(form.cleaned_data["password"]):
            TOTPDevice.objects.filter(user=request.user).delete()
            audit(request, "2fa.disable")
            messages.success(request, "Two-factor login is off.")
            return redirect("accounts:security")
        form.add_error("password", "Wrong password.")
    return render(request, "accounts/confirm_password.html", {"form": form, "title": "Turn off two-factor login",
                                                              "button": "Turn off"})


@login_required
def delete_account(request):
    form = PasswordConfirmForm(request.POST or None)
    is_demo = profile_for(request.user).is_demo
    if is_demo:
        form.fields["password"].required = False
    if request.method == "POST" and form.is_valid():
        if is_demo or request.user.check_password(form.cleaned_data["password"]):
            user = request.user
            from tracker.models import Expense, Item

            for item in Item.objects.filter(owner=user):
                for f in (item.photo, item.receipt):
                    if f:
                        f.delete(save=False)
            for e in Expense.objects.filter(owner=user).exclude(receipt=""):
                e.receipt.delete(save=False)
            logout(request)
            user.delete()
            messages.success(request, "Your account and all its data are deleted.")
            return redirect("tracker:home")
        form.add_error("password", "Wrong password.")
    return render(request, "accounts/confirm_password.html", {
        "form": form, "title": "Delete your account", "danger": True, "button": "Delete everything",
        "warning": "This deletes every pair, sale, expense, photo and receipt. Export first if you want a copy.",
    })
