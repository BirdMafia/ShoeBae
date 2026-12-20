"""CSV imports: inventory and sales.

Marketplace exports name their columns differently, so each field has a list of
header aliases. The import runs in two steps: ``parse`` builds a preview (what
matched, what didn't, row problems) and ``apply`` writes it. Nothing is saved
until the person confirms the preview.

Sales are matched to a pair already in stock by style code + size (oldest first).
If there is none, a pair is created with ``needs_cost`` set so the dashboard asks
for its purchase price.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction

from . import fees
from .models import Item, Sale, profile_for

MAX_ROWS = 5000

ALIASES = {
    "name": ["name", "item", "item name", "product", "product name", "title", "item title", "shoe", "description"],
    "brand": ["brand"],
    "style_code": ["style", "style code", "style id", "sku", "style_code", "product code", "style number", "custom label (sku)", "custom label"],
    "colorway": ["colorway", "color", "colour"],
    "size": ["size", "shoe size", "us size", "size (us)", "variation"],
    "condition": ["condition"],
    "upc": ["upc", "barcode", "ean", "gtin"],
    "purchase_price": ["purchase price", "cost", "cost basis", "bought for", "buy price", "retail", "retail price", "price paid"],
    "bought_on": ["purchase date", "bought on", "date bought", "bought", "acquired"],
    "source": ["source", "store", "bought from", "where bought"],
    "price": ["sale price", "price", "sold for", "sold price", "item price", "listing price", "sold for price", "item subtotal"],
    "shipping_charged": ["shipping", "shipping charged", "shipping and handling", "shipping paid by buyer", "buyer shipping"],
    "tax_collected": ["sales tax", "tax", "ebay collected tax", "tax collected"],
    "fees": ["fees", "total fees", "seller fees", "fee", "transaction fee", "final value fee"],
    "payout": ["payout", "total payout", "net", "net payout", "earnings", "your earnings", "order earnings"],
    "sold_on": ["sale date", "sold date", "date sold", "sold on", "order date", "date", "paid on date", "transaction date"],
    "order_id": ["order number", "order id", "order #", "order no", "sales record number", "order"],
    "marketplace": ["marketplace", "platform", "site", "channel"],
}

MARKETPLACE_NAMES = {key: key for key in fees.RULES} | {
    "fb": "facebook", "facebook marketplace": "facebook", "cash": "local", "local": "local", "in person": "local",
    "goat": "goat", "stock x": "stockx", "posh": "poshmark", "consign": "consignment",
}


def _norm(h: str) -> str:
    return re.sub(r"\s+", " ", h.replace("\ufeff", "").strip().lower())


def map_headers(headers: list[str]) -> dict[str, str]:
    """field -> header for every field we recognise."""
    normed = {_norm(h): h for h in headers}
    mapping = {}
    for fld, aliases in ALIASES.items():
        for alias in aliases:
            if alias in normed and normed[alias] not in mapping.values():
                mapping[fld] = normed[alias]
                break
    return mapping


def parse_money(value) -> Decimal | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text in {"-", "--", "n/a", "N/A"}:
        return None
    negative = text.startswith("(") and text.endswith(")") or text.startswith("-")
    text = re.sub(r"[^\d.,]", "", text)
    if text.count(",") and text.count(".") == 0 and re.search(r",\d{2}$", text):
        text = text.replace(",", ".")  # 12,50 -> 12.50
    text = text.replace(",", "")
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"not a money amount: {value!r}") from None
    return fees.money(-amount if negative else amount)


DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d-%b-%y", "%d-%b-%Y", "%b %d, %Y", "%B %d, %Y", "%Y/%m/%d", "%m-%d-%Y"]


def parse_date(value) -> dt.date | None:
    text = str(value or "").strip()
    if not text:
        return None
    text = re.sub(r"(T|\s)\d{1,2}:\d{2}.*$", "", text).strip()  # drop times
    for fmt in DATE_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date: {value!r}")


SIZE_RE = re.compile(r"(\d{1,2}(?:\.5)?)\s*(W|Y|C|K)?\b", re.I)


def parse_size(value) -> tuple[Decimal | None, str, str]:
    """-> (size, size_system, size_label)"""
    text = str(value or "").strip()
    if not text:
        return None, "us_m", ""
    m = SIZE_RE.search(text.replace("US", "").replace("Size", ""))
    if not m:
        return None, "other", text[:20]
    size = Decimal(m.group(1))
    suffix = (m.group(2) or "").upper()
    system = {"W": "us_w", "Y": "gs", "C": "ps", "K": "ps"}.get(suffix, "us_m")
    if "women" in text.lower():
        system = "us_w"
    return size, system, ""


def parse_marketplace(value, default: str) -> str:
    key = _norm(str(value or ""))
    return MARKETPLACE_NAMES.get(key, default) if key else default


@dataclass
class Row:
    line: int
    data: dict
    error: str = ""
    note: str = ""


@dataclass
class Preview:
    kind: str
    mapping: dict
    rows: list[Row] = field(default_factory=list)
    unmatched_headers: list[str] = field(default_factory=list)

    @property
    def ok_rows(self):
        return [r for r in self.rows if not r.error]

    @property
    def error_rows(self):
        return [r for r in self.rows if r.error]


class ImportError_(ValueError):
    pass


def read_csv(raw: bytes) -> tuple[list[str], list[dict]]:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise ImportError_("That file has no header row.")
    rows = []
    for i, row in enumerate(reader):
        if i >= MAX_ROWS:
            raise ImportError_(f"Files are limited to {MAX_ROWS} rows. Split it and import in parts.")
        if any((v or "").strip() for v in row.values() if isinstance(v, str)):
            rows.append(row)
    return list(reader.fieldnames), rows


def parse(kind: str, raw: bytes, default_marketplace: str = "stockx") -> Preview:
    if kind not in {"inventory", "sales"}:
        raise ImportError_("Unknown import type.")
    headers, rows = read_csv(raw)
    mapping = map_headers(headers)
    preview = Preview(kind, mapping, unmatched_headers=[h for h in headers if h not in mapping.values()])
    need = ["name"] if kind == "inventory" else ["price"]
    missing = [f for f in need if f not in mapping]
    if kind == "sales" and "name" not in mapping and "style_code" not in mapping:
        missing.append("name or style code")
    if missing:
        raise ImportError_("Couldn't find these columns: " + ", ".join(missing) + ". Found: " + ", ".join(headers))

    for n, raw_row in enumerate(rows, start=2):
        get = lambda f: (raw_row.get(mapping[f]) or "").strip() if f in mapping else ""  # noqa: E731
        data: dict = {}
        row = Row(n, data)
        try:
            data["name"] = get("name")[:160]
            data["brand"] = get("brand")[:60]
            data["style_code"] = get("style_code")[:40].upper()
            data["colorway"] = get("colorway")[:120]
            data["upc"] = re.sub(r"\D", "", get("upc"))[:20]
            data["size"], data["size_system"], data["size_label"] = parse_size(get("size"))
            if not data["name"]:
                data["name"] = data["style_code"] or "Unnamed item"
            if kind == "inventory":
                data["purchase_price"] = parse_money(get("purchase_price"))
                data["bought_on"] = parse_date(get("bought_on"))
                data["source"] = get("source")[:120]
            else:
                data["marketplace"] = parse_marketplace(get("marketplace"), default_marketplace)
                data["price"] = parse_money(get("price"))
                if data["price"] is None:
                    raise ValueError("no sale price")
                data["shipping_charged"] = parse_money(get("shipping_charged")) or Decimal("0")
                data["tax_collected"] = parse_money(get("tax_collected")) or Decimal("0")
                data["fees"] = parse_money(get("fees"))
                payout = parse_money(get("payout"))
                if data["fees"] is not None:
                    data["fees"] = abs(data["fees"])
                elif payout is not None:
                    gross = data["price"] + (data["shipping_charged"] if fees.RULES[data["marketplace"]].buyer_shipping_to_seller else 0)
                    data["fees"] = max(fees.money(gross - payout), Decimal("0"))
                data["sold_on"] = parse_date(get("sold_on")) or dt.date.today()
                data["order_id"] = get("order_id")[:80]
                data["purchase_price"] = parse_money(get("purchase_price"))
        except ValueError as exc:
            row.error = str(exc)
        preview.rows.append(row)
    return preview


@transaction.atomic
def apply(user, preview: Preview) -> dict:
    profile = profile_for(user)
    created_items = created_sales = matched = skipped = 0
    for row in preview.ok_rows:
        d = row.data
        item_fields = {k: d[k] for k in ("name", "brand", "style_code", "colorway", "upc", "size", "size_system", "size_label")}
        if preview.kind == "inventory":
            Item.objects.create(
                owner=user, **item_fields,
                purchase_price=d["purchase_price"] or Decimal("0"),
                needs_cost=d["purchase_price"] is None,
                bought_on=d["bought_on"] or dt.date.today(),
                source=d["source"],
            )
            created_items += 1
            continue
        if d["order_id"] and Sale.objects.filter(item__owner=user, order_id=d["order_id"], marketplace=d["marketplace"]).exists():
            skipped += 1
            continue
        item = None
        if d["style_code"]:
            q = Item.objects.filter(owner=user, style_code__iexact=d["style_code"],
                                    status__in=[Item.Status.IN_STOCK, Item.Status.LISTED])
            if d["size"] is not None:
                q = q.filter(size=d["size"])
            item = q.order_by("bought_on", "id").first()
        if item:
            matched += 1
        else:
            item = Item.objects.create(
                owner=user, **item_fields, purchase_price=d["purchase_price"] or Decimal("0"),
                needs_cost=d["purchase_price"] is None, bought_on=d["sold_on"],
                notes="Created by sales import; add the purchase details.",
            )
            created_items += 1
        sale = Sale(item=item, marketplace=d["marketplace"], sold_on=d["sold_on"], price=d["price"],
                    shipping_charged=d["shipping_charged"], tax_collected=d["tax_collected"],
                    fee_override=d["fees"], order_id=d["order_id"])
        sale.calculate(profile)
        sale.save()
        item.listings.update(active=False)
        item.refresh_status()
        created_sales += 1
    return {"items": created_items, "sales": created_sales, "matched": matched, "skipped": skipped}


INVENTORY_TEMPLATE = (
    "Name,Brand,Style Code,Colorway,Size,UPC,Purchase Price,Purchase Date,Source\r\n"
    "Air Jordan 1 Retro High OG,Jordan,DZ5485-612,Varsity Red,10.5,196975411111,180.00,2026-11-02,Nike SNKRS\r\n"
)
SALES_TEMPLATE = (
    "Sale Date,Marketplace,Name,Style Code,Size,Sale Price,Shipping,Fees,Order Number\r\n"
    "2026-12-01,stockx,Air Jordan 1 Retro High OG,DZ5485-612,10.5,245.00,0,,SX-1001\r\n"
)
