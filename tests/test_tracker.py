import datetime as dt
import io
import zipfile
from decimal import Decimal as D

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from tracker import exports, importers, stats
from tracker.models import Expense, Item, Listing, Lot, Sale, profile_for

pytestmark = pytest.mark.django_db


def make_item(owner, **kw):
    defaults = dict(name="Air Jordan 1", style_code="DZ5485-612", size=D("10"), purchase_price=D("180"),
                    bought_on=dt.date(2026, 3, 1))
    defaults.update(kw)
    return Item.objects.create(owner=owner, **defaults)


def sell(item, price="250", marketplace="stockx", **kw):
    s = Sale(item=item, marketplace=marketplace, price=D(price), sold_on=kw.pop("sold_on", dt.date(2026, 4, 1)), **kw)
    s.calculate(profile_for(item.owner))
    s.save()
    item.refresh_status()
    return s


def test_anonymous_is_sent_to_login(client):
    r = client.get(reverse("tracker:dashboard"))
    assert r.status_code == 302 and "/accounts/login/" in r["Location"]


def test_public_pages(client):
    assert client.get("/").status_code == 200
    r = client.get("/fees/?price=200&shipping=0&stockx_level=1")
    assert r.status_code == 200 and b"$176.00" in r.content


@pytest.mark.parametrize("path", ["dashboard/", "pairs/", "pairs/new/", "pairs/new/?quick=1", "sales/", "lots/", "lots/new/",
                                  "expenses/", "taxes/", "taxes/2026/", "import/", "export/", "scan/?code=123", "settings/",
                                  "accounts/security/", "accounts/security/2fa/"])
def test_pages_render(client_a, alice, path):
    make_item(alice)
    assert client_a.get("/" + path).status_code == 200


def test_add_sell_and_undo(client_a, alice):
    r = client_a.post(reverse("tracker:item_new"), {
        "name": "Dunk Low", "style_code": "DD1391-100", "size": "9.5", "size_system": "us_m", "condition": "new",
        "box": "good", "purchase_price": "110", "purchase_tax": "0", "purchase_shipping": "0", "bought_on": "2026-05-01",
        "status": "in_stock"})
    item = Item.objects.get(owner=alice)
    assert r.status_code == 302 and item.size_display == "9.5"
    client_a.post(reverse("tracker:listing_add", args=[item.pk]),
                  {"marketplace": "ebay", "price": "160", "listed_on": "2026-05-02"})
    item.refresh_from_db()
    assert item.status == Item.Status.LISTED
    client_a.post(reverse("tracker:sell", args=[item.pk]), {
        "marketplace": "ebay", "sold_on": "2026-05-10", "price": "160", "shipping_charged": "15", "tax_collected": "0",
        "shipping_cost": "14", "other_costs": "0", "fee_override": "", "order_id": "E1", "notes": ""})
    item.refresh_from_db()
    sale = item.sale
    assert item.status == Item.Status.SOLD
    assert sale.fees_total == D("14.00")  # 8% of 175
    assert sale.payout == D("161.00") and sale.profit == D("37.00")
    assert not Listing.objects.filter(item=item, active=True).exists()
    client_a.post(reverse("tracker:sale_delete", args=[sale.pk]))
    item.refresh_from_db()
    assert item.status == Item.Status.IN_STOCK and not Sale.objects.exists()


def test_fee_override_wins(alice):
    s = sell(make_item(alice), fee_override=D("20"))
    assert s.fees_total == D("20") and s.payout == D("230.00")


def test_sold_status_needs_a_sale(client_a, alice):
    item = make_item(alice)
    r = client_a.post(reverse("tracker:item_edit", args=[item.pk]), {
        "name": "x", "size_system": "us_m", "condition": "new", "box": "good", "purchase_price": "1", "purchase_tax": "0",
        "purchase_shipping": "0", "bought_on": "2026-01-01", "status": "sold"})
    assert r.status_code == 200 and b"Use the Sell button" in r.content


def test_half_sizes_only(client_a):
    r = client_a.post(reverse("tracker:item_new") + "?quick=1", {"quick": "1", "name": "x", "size": "9.3",
                                                                  "size_system": "us_m", "purchase_price": "1",
                                                                  "bought_on": "2026-01-01"})
    assert b"half steps" in r.content


# --- Isolation: one account can never see or touch another's data ------------------------

def test_other_users_data_is_404(client, alice, bob):
    item = make_item(alice, photo=SimpleUploadedFile("p.jpg", b"\xff\xd8\xff fake", content_type="image/jpeg"))
    sale = sell(make_item(alice, style_code="OTHER"))
    lot = Lot.objects.create(owner=alice, name="L", total_cost=10)
    listing = Listing.objects.create(item=item, marketplace="ebay", price=1)
    exp = Expense.objects.create(owner=alice, amount=5,
                                 receipt=SimpleUploadedFile("r.pdf", b"%PDF-1.4", content_type="application/pdf"))
    client.force_login(bob)
    gets = [("tracker:item", [item.pk]), ("tracker:item_edit", [item.pk]), ("tracker:item_file", [item.pk, "photo"]),
            ("tracker:sell", [item.pk]), ("tracker:sale_edit", [sale.pk]), ("tracker:lot", [lot.pk]),
            ("tracker:expense_file", [exp.pk])]
    for name, args in gets:
        assert client.get(reverse(name, args=args)).status_code == 404, name
    posts = [("tracker:item_delete", [item.pk]), ("tracker:sale_delete", [sale.pk]), ("tracker:lot_split", [lot.pk]),
             ("tracker:listing_end", [listing.pk]), ("tracker:expense_delete", [exp.pk]), ("tracker:listing_add", [item.pk])]
    for name, args in posts:
        assert client.post(reverse(name, args=args), {"marketplace": "ebay", "price": "1"}).status_code == 404, name
    assert Item.objects.filter(owner=alice).count() == 2 and Sale.objects.count() == 1 and Expense.objects.count() == 1
    # Lists and exports only show your own data.
    assert b"Air Jordan" not in client.get(reverse("tracker:items")).content
    assert "Air Jordan" not in client.get(reverse("tracker:export_what", args=["items"])).content.decode()
    assert client.get("/pairs/new/?upc=&lot=%d" % lot.pk).status_code == 200


def test_owner_gets_private_file_with_safe_headers(client_a, alice):
    item = make_item(alice, photo=SimpleUploadedFile("p.jpg", b"\xff\xd8\xff fake", content_type="image/jpeg"))
    r = client_a.get(reverse("tracker:item_file", args=[item.pk, "photo"]))
    assert r.status_code == 200 and r["Content-Type"] == "image/jpeg"
    assert "sandbox" in r["Content-Security-Policy"]
    assert item.photo.name.startswith(f"u{alice.pk}/") and "p.jpg" not in item.photo.name


def test_upload_type_is_checked(client_a):
    r = client_a.post(reverse("tracker:item_new"), {
        "name": "x", "size_system": "us_m", "condition": "new", "box": "good", "purchase_price": "1", "purchase_tax": "0",
        "purchase_shipping": "0", "bought_on": "2026-01-01", "status": "in_stock",
        "photo": SimpleUploadedFile("evil.html", b"<script>alert(1)</script>", content_type="text/html")})
    assert r.status_code == 200 and not Item.objects.exists()


# --- Lots, expenses, stats --------------------------------------------------------------

def test_lot_split_absorbs_rounding(client_a, alice):
    client_a.post(reverse("tracker:lot_new"), {"name": "Bundle", "bought_on": "2026-02-01", "total_cost": "100", "pairs": "3"})
    lot = Lot.objects.get(owner=alice)
    prices = sorted(i.purchase_price for i in lot.items.all())
    assert prices == [D("33.33"), D("33.33"), D("33.34")] and sum(prices) == D("100")


def test_mileage_expense_uses_rate(client_a, alice):
    client_a.post(reverse("tracker:expenses"), {"spent_on": "2026-08-01", "category": "mileage", "miles": "100",
                                               "description": "outlet"})
    e = Expense.objects.get(owner=alice)
    assert e.amount == D("76.00") and e.mileage_rate == D("0.760")


def test_tax_summary_cogs_matches_items_sold(alice):
    old = make_item(alice, purchase_price=D("100"), bought_on=dt.date(2025, 11, 1))
    new = make_item(alice, purchase_price=D("200"), bought_on=dt.date(2026, 2, 1), style_code="B")
    make_item(alice, purchase_price=D("50"), bought_on=dt.date(2026, 6, 1), style_code="C")  # still in stock
    make_item(alice, purchase_price=D("75"), bought_on=dt.date(2026, 6, 1), status="personal")  # excluded
    sold_last_year = make_item(alice, purchase_price=D("10"), bought_on=dt.date(2025, 1, 1), style_code="D")
    sell(sold_last_year, "20", sold_on=dt.date(2025, 6, 1))
    sell(old, "150", sold_on=dt.date(2026, 3, 1))
    sell(new, "300", "local", sold_on=dt.date(2026, 4, 1))
    t = stats.tax_summary(alice, 2026)
    assert t.beginning_inventory == D("100") and t.purchases == D("250") and t.ending_inventory == D("50")
    assert t.cogs == D("300") == old.cost_basis + new.cost_basis
    assert t.gross_receipts == D("450")
    d = stats.dashboard(alice, dt.date(2026, 1, 1), dt.date(2026, 12, 31))
    assert d.cogs == t.cogs and d.sales_count == 2 and d.in_stock_count == 1


# --- Import / export ---------------------------------------------------------------------

SALES_CSV = (
    "Order Number,Sale Date,Item,Style,Size,Sale Price,Total Payout\n"
    "SX-1,2026-11-02,Air Jordan 1,DZ5485-612,10,250.00,220.00\n"
    "SX-2,11/03/2026,Mystery Pair,ZZ1,9.5,\"$1,050.00\",\n"
    "SX-3,not a date,Broken,ZZ2,9,100,\n"
)


def test_sales_import_matches_oldest_pair_and_skips_duplicates(alice):
    older = make_item(alice, bought_on=dt.date(2026, 1, 1))
    make_item(alice, bought_on=dt.date(2026, 2, 1))
    preview = importers.parse("sales", SALES_CSV.encode(), "stockx")
    assert len(preview.ok_rows) == 2 and "date" in preview.error_rows[0].error
    result = importers.apply(alice, preview)
    assert result == {"items": 1, "sales": 2, "matched": 1, "skipped": 0}
    older.refresh_from_db()
    assert older.status == "sold" and older.sale.fees_total == D("30.00") and older.sale.payout == D("220.00")
    mystery = Item.objects.get(owner=alice, style_code="ZZ1")
    assert mystery.needs_cost and mystery.sale.price == D("1050.00")
    assert mystery.sale.fees_total == fees_for("stockx", "1050")
    again = importers.apply(alice, importers.parse("sales", SALES_CSV.encode(), "stockx"))
    assert again["skipped"] == 2 and again["sales"] == 0


def fees_for(m, price):
    from tracker import fees
    return fees.compute(m, D(price)).total


def test_inventory_import_and_template(alice):
    preview = importers.parse("inventory", importers.INVENTORY_TEMPLATE.encode(), "stockx")
    importers.apply(alice, preview)
    item = Item.objects.get(owner=alice)
    assert item.purchase_price == D("180.00") and item.size == D("10.5") and item.upc == "196975411111"


def test_import_rejects_unusable_file():
    with pytest.raises(importers.ImportError_):
        importers.parse("sales", b"foo,bar\n1,2\n", "stockx")


def test_import_flow_through_views(client_a, alice):
    f = SimpleUploadedFile("s.csv", SALES_CSV.encode(), content_type="text/csv")
    r = client_a.post(reverse("tracker:import"), {"kind": "sales", "marketplace": "goat", "file": f})
    assert r.status_code == 200 and b"Check before importing" in r.content
    client_a.post(reverse("tracker:import"), {"confirm": "1"})
    assert Sale.objects.filter(item__owner=alice).count() == 2


def test_size_parsing():
    assert importers.parse_size("US 10.5") == (D("10.5"), "us_m", "")
    assert importers.parse_size("7W") == (D("7"), "us_w", "")
    assert importers.parse_size("5.5Y") == (D("5.5"), "gs", "")
    assert importers.parse_size("XL")[2] == "XL"


def test_csv_export_escapes_formulas(alice):
    make_item(alice, name="=HYPERLINK(\"http://evil\")", notes="+1")
    text = exports.items_csv(alice)
    assert "'=HYPERLINK" in text and ",'+1" in text


def test_zip_export(client_a, alice):
    sell(make_item(alice))
    r = client_a.get(reverse("tracker:export_what", args=["all"]))
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert {"items.csv", "sales.csv", "expenses.csv", "tax-summary-2026.csv"} <= set(names)


# --- PWA + offline sync ------------------------------------------------------------------

def test_pwa_endpoints(client):
    assert client.get("/manifest.webmanifest").json()["short_name"] == "ShoeBae"
    sw = client.get("/sw.js")
    assert sw["Content-Type"] == "application/javascript" and b"offline" in sw.content
    assert client.get("/offline/").status_code == 200


def test_offline_sync_post_returns_json(client_a, alice):
    r = client_a.post("/pairs/new/?quick=1", {"quick": "1", "name": "Show pickup", "size": "11", "size_system": "us_m",
                                              "purchase_price": "90", "bought_on": "2026-12-01"},
                      HTTP_X_OFFLINE_SYNC="1")
    assert r.json()["ok"] and Item.objects.get(owner=alice).name == "Show pickup"
    bad = client_a.post("/pairs/new/?quick=1", {"quick": "1"}, HTTP_X_OFFLINE_SYNC="1")
    assert bad.status_code == 400


def test_demo_seed_is_consistent(django_user_model):
    from tracker.demo import seed
    u = django_user_model.objects.create_user("d")
    seed(u)
    assert Item.objects.filter(owner=u).count() == 54
    for s in Sale.objects.filter(item__owner=u):
        assert s.item.status == "sold" and s.payout == s.price + (s.shipping_charged if s.marketplace not in ("stockx", "goat", "poshmark") else 0) - s.fees_total
