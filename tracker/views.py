from __future__ import annotations

import datetime as dt
import mimetypes
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import exports, fees, importers, stats
from .forms import (CalculatorForm, ExpenseForm, ImportForm, ItemForm, ListingForm, LotForm, ProfileForm,
                    QuickItemForm, SaleForm)
from .models import Expense, Item, Listing, Lot, Sale, audit, profile_for


def _is_htmx(request) -> bool:
    return request.headers.get("HX-Request") == "true"


# --- Public ------------------------------------------------------------------------

def home(request):
    if request.user.is_authenticated:
        return redirect("tracker:dashboard")
    return render(request, "tracker/home.html", {"calc": fees.compare(Decimal("220"))})


def calculator(request):
    form = CalculatorForm(request.GET or None)
    results, cost = [], None
    if form.is_valid():
        d = form.cleaned_data
        opts = profile_for(request.user).fee_options() if request.user.is_authenticated else fees.FeeOptions()
        opts.stockx_level = d["stockx_level"]
        cost = d.get("cost")
        results = fees.compare(d["price"], d.get("shipping") or 0, options=opts)
        for r in results:
            r.profit = (r.payout - cost) if cost is not None else None
    ctx = {"form": form, "results": results, "cost": cost, "rules": fees.RULES, "version": fees.RULES_VERSION}
    template = "tracker/_calc_results.html" if _is_htmx(request) else "tracker/calculator.html"
    return render(request, template, ctx)


# --- Dashboard ---------------------------------------------------------------------

def _period(request):
    today = timezone.localdate()
    period = request.GET.get("period", "year")
    if period == "30d":
        start = today - dt.timedelta(days=30)
    elif period == "90d":
        start = today - dt.timedelta(days=90)
    elif period == "all":
        start = dt.date(2000, 1, 1)
    elif period.isdigit() and len(period) == 4:
        year = int(period)
        return period, dt.date(year, 1, 1), dt.date(year, 12, 31)
    else:
        period, start = "year", dt.date(today.year, 1, 1)
    return period, start, today


@login_required
def dashboard(request):
    period, start, end = _period(request)
    d = stats.dashboard(request.user, start, end)
    max_month = max((m.profit for m in d.monthly), default=Decimal("0"))
    for m in d.monthly:
        m.bar = int(max(m.profit, 0) / max_month * 100) if max_month > 0 else 0
    return render(request, "tracker/dashboard.html", {
        "d": d, "period": period,
        "recent_sales": Sale.objects.filter(item__owner=request.user).select_related("item")[:6],
        "years": sorted({x.year for x in Sale.objects.filter(item__owner=request.user).dates("sold_on", "year")}, reverse=True),
    })


# --- Inventory ---------------------------------------------------------------------

@login_required
def item_list(request):
    qs = Item.objects.filter(owner=request.user).select_related("sale")
    status = request.GET.get("status", "open")
    if status == "open":
        qs = qs.filter(status__in=[Item.Status.IN_STOCK, Item.Status.LISTED])
    elif status in Item.Status.values:
        qs = qs.filter(status=status)
    if request.GET.get("needs_cost"):
        qs = qs.filter(needs_cost=True)
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(style_code__icontains=q) | Q(brand__icontains=q)
                       | Q(colorway__icontains=q) | Q(upc=q))
    sort = request.GET.get("sort", "newest")
    qs = qs.order_by({"oldest": "bought_on", "cost": "-purchase_price", "name": "name"}.get(sort, "-bought_on"), "-id")
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    ctx = {"page": page, "status": status, "q": q, "sort": sort, "statuses": Item.Status.choices}
    return render(request, "tracker/_item_rows.html" if _is_htmx(request) else "tracker/item_list.html", ctx)


def _limit_reached(user) -> bool:
    limit = settings.FREE_ITEM_LIMIT
    return bool(limit) and Item.objects.filter(owner=user, status__in=[Item.Status.IN_STOCK, Item.Status.LISTED]).count() >= limit


@login_required
def item_new(request):
    if _limit_reached(request.user):
        messages.error(request, f"The free plan holds {settings.FREE_ITEM_LIMIT} open pairs. Sell or archive some first.")
        return redirect("tracker:items")
    quick = request.GET.get("quick") == "1" or request.POST.get("quick") == "1"
    form_class = QuickItemForm if quick else ItemForm
    kwargs = {} if quick else {"owner": request.user}
    initial = {}
    for key in ("upc", "style_code", "name"):
        if request.GET.get(key):
            initial[key] = request.GET[key][:160]
    if request.GET.get("lot"):
        lot = Lot.objects.filter(owner=request.user, pk=request.GET["lot"]).first()
        if lot:
            initial.update({"lot": lot, "bought_on": lot.bought_on, "source": lot.source})
    if initial.get("upc"):  # reuse details from an earlier pair with the same barcode
        prev = Item.objects.filter(owner=request.user, upc=initial["upc"]).order_by("-id").first()
        if prev:
            for f in ("name", "brand", "style_code", "colorway", "size", "size_system", "size_label"):
                initial.setdefault(f, getattr(prev, f))
    form = form_class(request.POST or None, request.FILES or None, initial=initial, **kwargs)
    if request.method == "POST" and form.is_valid():
        item = form.save(commit=False)
        item.owner = request.user
        item.needs_cost = not item.purchase_price
        item.save()
        if request.headers.get("X-Offline-Sync") == "1":
            return JsonResponse({"ok": True, "id": item.id})
        messages.success(request, f"Added {item}.")
        if "add_another" in request.POST:
            return redirect(f"{request.path}?{'quick=1&' if quick else ''}")
        return redirect("tracker:item", pk=item.pk)
    if request.method == "POST" and request.headers.get("X-Offline-Sync") == "1":
        return JsonResponse({"ok": False, "errors": form.errors.get_json_data()}, status=400)
    return render(request, "tracker/item_form.html", {"form": form, "quick": quick})


@login_required
def item_detail(request, pk):
    item = get_object_or_404(Item.objects.select_related("lot"), owner=request.user, pk=pk)
    profile = profile_for(request.user)
    listings = list(item.listings.all())
    for listing in listings:
        est = listing.estimate(profile)
        listing.est_payout = est.payout
        listing.est_profit = est.payout - item.cost_basis
    return render(request, "tracker/item_detail.html", {
        "item": item, "listings": listings, "listing_form": ListingForm(initial={"marketplace": profile.default_marketplace}),
        "sale": getattr(item, "sale", None),
    })


@login_required
def item_edit(request, pk):
    item = get_object_or_404(Item, owner=request.user, pk=pk)
    form = ItemForm(request.POST or None, request.FILES or None, instance=item, owner=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Saved.")
        return redirect("tracker:item", pk=item.pk)
    return render(request, "tracker/item_form.html", {"form": form, "item": item})


@login_required
@require_POST
def item_delete(request, pk):
    item = get_object_or_404(Item, owner=request.user, pk=pk)
    name = str(item)
    for f in (item.photo, item.receipt):
        if f:
            f.delete(save=False)
    item.delete()
    audit(request, "item.delete", name)
    messages.success(request, f"Deleted {name}.")
    return redirect("tracker:items")


@login_required
def item_file(request, pk, kind):
    """Serve a pair's photo or receipt to its owner only."""
    item = get_object_or_404(Item, owner=request.user, pk=pk)
    f = {"photo": item.photo, "receipt": item.receipt}.get(kind)
    return _serve_private(f)


@login_required
def expense_file(request, pk):
    e = get_object_or_404(Expense, owner=request.user, pk=pk)
    return _serve_private(e.receipt)


def _serve_private(f):
    if not f:
        raise Http404
    try:
        handle = f.open("rb")
    except FileNotFoundError:
        raise Http404 from None
    ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
    resp = FileResponse(handle, content_type=ctype)
    resp["Content-Disposition"] = f'inline; filename="{Path(f.name).name}"'
    resp["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
    resp["Cache-Control"] = "private, max-age=3600"
    return resp


# --- Listings ----------------------------------------------------------------------

@login_required
@require_POST
def listing_add(request, pk):
    item = get_object_or_404(Item, owner=request.user, pk=pk)
    form = ListingForm(request.POST)
    if form.is_valid():
        listing = form.save(commit=False)
        listing.item = item
        listing.save()
        item.refresh_status()
        messages.success(request, f"Listed on {listing.get_marketplace_display()}.")
    else:
        messages.error(request, "Couldn't add that listing: " + "; ".join(e for errs in form.errors.values() for e in errs))
    return redirect("tracker:item", pk=item.pk)


@login_required
@require_POST
def listing_end(request, pk):
    listing = get_object_or_404(Listing, item__owner=request.user, pk=pk)
    if request.POST.get("delete"):
        listing.delete()
    else:
        listing.active = False
        listing.save(update_fields=["active"])
    listing.item.refresh_status()
    return redirect("tracker:item", pk=listing.item_id)


# --- Sales -------------------------------------------------------------------------

@login_required
def sell(request, pk):
    item = get_object_or_404(Item, owner=request.user, pk=pk)
    if hasattr(item, "sale"):
        return redirect("tracker:sale_edit", pk=item.sale.pk)
    profile = profile_for(request.user)
    active = item.listings.filter(active=True).first()
    initial = {"marketplace": active.marketplace if active else profile.default_marketplace,
               "price": active.price if active else item.market_value}
    form = SaleForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            sale = form.save(commit=False)
            sale.item = item
            sale.calculate(profile)
            sale.save()
            item.listings.filter(active=True).update(active=False)
            item.refresh_status()
        messages.success(request, f"Sold for ${sale.price}. Profit ${sale.profit}.")
        return redirect("tracker:item", pk=item.pk)
    return render(request, "tracker/sale_form.html", {"form": form, "item": item})


@login_required
def sale_edit(request, pk):
    sale = get_object_or_404(Sale.objects.select_related("item"), item__owner=request.user, pk=pk)
    form = SaleForm(request.POST or None, instance=sale)
    if request.method == "POST" and form.is_valid():
        sale = form.save(commit=False)
        sale.calculate(profile_for(request.user))
        sale.save()
        messages.success(request, "Sale updated.")
        return redirect("tracker:item", pk=sale.item_id)
    return render(request, "tracker/sale_form.html", {"form": form, "item": sale.item, "sale": sale})


@login_required
@require_POST
def sale_delete(request, pk):
    sale = get_object_or_404(Sale, item__owner=request.user, pk=pk)
    item = sale.item
    sale.delete()
    item = Item.objects.get(pk=item.pk)
    item.status = Item.Status.IN_STOCK
    item.save(update_fields=["status", "updated"])
    item.refresh_status()
    audit(request, "sale.delete", str(item))
    messages.success(request, "Sale removed; the pair is back in stock.")
    return redirect("tracker:item", pk=item.pk)


@login_required
def sale_preview(request):
    """Live fee breakdown while filling in the sale form (htmx)."""
    form = SaleForm(request.GET)
    result = None
    if form.is_valid():
        d = form.cleaned_data
        result = fees.compute(d["marketplace"], d["price"], d["shipping_charged"] or 0, d["tax_collected"] or 0,
                              profile_for(request.user).fee_options())
        cost = Decimal(request.GET.get("cost_basis") or 0)
        result.profit = result.payout - cost - (d["shipping_cost"] or 0) - (d["other_costs"] or 0)
        if d.get("fee_override") is not None:
            result.override = d["fee_override"]
    return render(request, "tracker/_sale_preview.html", {"result": result})


@login_required
def sale_list(request):
    qs = Sale.objects.filter(item__owner=request.user).select_related("item")
    mkt = request.GET.get("marketplace", "")
    if mkt in fees.RULES:
        qs = qs.filter(marketplace=mkt)
    year = request.GET.get("year", "")
    if year.isdigit():
        qs = qs.filter(sold_on__year=int(year))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "tracker/sale_list.html", {
        "page": page, "marketplace": mkt, "year": year, "marketplaces": fees.MARKETPLACE_CHOICES,
        "years": sorted({x.year for x in Sale.objects.filter(item__owner=request.user).dates("sold_on", "year")}, reverse=True),
    })


# --- Lots --------------------------------------------------------------------------

@login_required
def lot_list(request):
    lots = Lot.objects.filter(owner=request.user).prefetch_related("items")
    return render(request, "tracker/lot_list.html", {"lots": lots})


@login_required
def lot_new(request):
    form = LotForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            lot = form.save(commit=False)
            lot.owner = request.user
            lot.save()
            n = form.cleaned_data.get("pairs") or 0
            Item.objects.bulk_create([
                Item(owner=request.user, lot=lot, name=f"{lot.name} #{i + 1}", bought_on=lot.bought_on, source=lot.source)
                for i in range(n)
            ])
            if n:
                lot.split_cost_evenly()
        messages.success(request, f"Created lot {lot.name}.")
        return redirect("tracker:lot", pk=lot.pk)
    return render(request, "tracker/lot_form.html", {"form": form})


@login_required
def lot_detail(request, pk):
    lot = get_object_or_404(Lot, owner=request.user, pk=pk)
    form = LotForm(request.POST or None, instance=lot)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Lot saved.")
        return redirect("tracker:lot", pk=lot.pk)
    items = list(lot.items.select_related("sale"))
    allocated = sum((i.purchase_price for i in items), Decimal("0"))
    return render(request, "tracker/lot_detail.html", {"lot": lot, "items": items, "form": form, "allocated": allocated})


@login_required
@require_POST
def lot_split(request, pk):
    lot = get_object_or_404(Lot, owner=request.user, pk=pk)
    n = lot.split_cost_evenly()
    messages.success(request, f"Split ${lot.total_cost} across {n} pairs.")
    return redirect("tracker:lot", pk=lot.pk)


# --- Expenses ----------------------------------------------------------------------

@login_required
def expense_list(request):
    profile = profile_for(request.user)
    form = ExpenseForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        e = form.save(commit=False)
        e.owner = request.user
        e.apply_mileage(profile)
        e.save()
        messages.success(request, f"Added ${e.amount} {e.get_category_display().lower()}.")
        return redirect("tracker:expenses")
    qs = Expense.objects.filter(owner=request.user)
    year = request.GET.get("year", str(timezone.localdate().year))
    if year.isdigit():
        qs = qs.filter(spent_on__year=int(year))
    total = sum((e.amount for e in qs), Decimal("0"))
    return render(request, "tracker/expense_list.html", {"form": form, "expenses": qs[:300], "total": total, "year": year,
                                                         "profile": profile})


@login_required
@require_POST
def expense_delete(request, pk):
    e = get_object_or_404(Expense, owner=request.user, pk=pk)
    if e.receipt:
        e.receipt.delete(save=False)
    e.delete()
    messages.success(request, "Expense deleted.")
    return redirect("tracker:expenses")


# --- Reports, import, export ------------------------------------------------------

@login_required
def tax_report(request, year=None):
    year = year or timezone.localdate().year
    if request.GET.get("format") == "csv":
        audit(request, "export.tax", str(year))
        return _csv_response(exports.tax_csv(request.user, year), f"shoebae-tax-summary-{year}.csv")
    years = sorted({x.year for x in Sale.objects.filter(item__owner=request.user).dates("sold_on", "year")} | {year}, reverse=True)
    return render(request, "tracker/tax_report.html", {"t": stats.tax_summary(request.user, year), "years": years})


def _csv_response(text: str, filename: str) -> HttpResponse:
    resp = HttpResponse(text, content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


@login_required
def export(request, what=None):
    if what is None:
        return render(request, "tracker/export.html")
    audit(request, f"export.{what}")
    if what == "items":
        return _csv_response(exports.items_csv(request.user), "shoebae-items.csv")
    if what == "sales":
        return _csv_response(exports.sales_csv(request.user), "shoebae-sales.csv")
    if what == "expenses":
        return _csv_response(exports.expenses_csv(request.user), "shoebae-expenses.csv")
    if what == "all":
        resp = HttpResponse(exports.everything_zip(request.user), content_type="application/zip")
        resp["Content-Disposition"] = f'attachment; filename="shoebae-export-{timezone.localdate()}.zip"'
        return resp
    raise Http404


@login_required
def import_csv(request):
    profile = profile_for(request.user)
    if request.method == "POST" and request.POST.get("confirm"):
        stash = request.session.pop("import_stash", None)
        if not stash:
            messages.error(request, "That preview expired. Upload the file again.")
            return redirect("tracker:import")
        preview = importers.parse(stash["kind"], stash["raw"].encode("utf-8"), stash["marketplace"])
        result = importers.apply(request.user, preview)
        audit(request, f"import.{preview.kind}", f"{result}")
        messages.success(request, f"Imported {result['sales']} sales and {result['items']} new pairs "
                                  f"({result['matched']} matched to pairs you had, {result['skipped']} duplicates skipped).")
        return redirect("tracker:sales" if preview.kind == "sales" else "tracker:items")
    form = ImportForm(request.POST or None, request.FILES or None, initial={"marketplace": profile.default_marketplace})
    preview = None
    if request.method == "POST" and form.is_valid():
        raw = form.cleaned_data["file"].read()
        try:
            preview = importers.parse(form.cleaned_data["kind"], raw, form.cleaned_data["marketplace"])
        except importers.ImportError_ as exc:
            form.add_error("file", str(exc))
        else:
            request.session["import_stash"] = {"kind": preview.kind, "marketplace": form.cleaned_data["marketplace"],
                                               "raw": raw.decode("utf-8-sig", errors="replace")}
    return render(request, "tracker/import.html", {"form": form, "preview": preview})


def import_template(request, kind):
    text = {"inventory": importers.INVENTORY_TEMPLATE, "sales": importers.SALES_TEMPLATE}.get(kind)
    if not text:
        raise Http404
    return _csv_response(text, f"shoebae-{kind}-template.csv")


# --- Scan and settings ------------------------------------------------------------

@login_required
def scan(request):
    code = request.GET.get("code", "").strip()
    matches = []
    if code:
        matches = Item.objects.filter(owner=request.user).filter(Q(upc=code) | Q(style_code__iexact=code))[:20]
    return render(request, "tracker/scan.html", {"code": code, "matches": matches})


@login_required
def settings_view(request):
    profile = profile_for(request.user)
    form = ProfileForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Settings saved. New sales use these fees; past sales keep theirs.")
        return redirect("tracker:settings")
    return render(request, "tracker/settings.html", {"form": form, "rules": fees.RULES.values(), "version": fees.RULES_VERSION})
