"""CSV exports. Text cells that a spreadsheet would run as a formula are escaped."""
from __future__ import annotations

import csv
import io
import zipfile
from decimal import Decimal

from .models import Expense, Item, Sale
from .stats import tax_summary

FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe(value):
    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value
    return "" if value is None else value


def _csv(header, rows) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for row in rows:
        w.writerow([safe(v) for v in row])
    return buf.getvalue()


def items_csv(user) -> str:
    header = ["id", "name", "brand", "style_code", "colorway", "size", "size_system", "condition", "box", "upc",
              "purchase_price", "purchase_tax", "purchase_shipping", "cost_basis", "bought_on", "source", "lot",
              "market_value", "status", "needs_cost", "notes"]
    rows = (
        [i.id, i.name, i.brand, i.style_code, i.colorway, i.size_display, i.size_system, i.condition, i.box, i.upc,
         i.purchase_price, i.purchase_tax, i.purchase_shipping, i.cost_basis, i.bought_on, i.source,
         i.lot.name if i.lot else "", i.market_value, i.status, i.needs_cost, i.notes]
        for i in Item.objects.filter(owner=user).select_related("lot")
    )
    return _csv(header, rows)


def sales_csv(user, year: int | None = None) -> str:
    header = ["sold_on", "marketplace", "order_id", "item_id", "name", "style_code", "size", "price", "shipping_charged",
              "tax_collected", "fees", "payout", "cost_basis", "shipping_cost", "other_costs", "profit", "days_held"]
    qs = Sale.objects.filter(item__owner=user).select_related("item")
    if year:
        qs = qs.filter(sold_on__year=year)
    rows = (
        [s.sold_on, s.marketplace, s.order_id, s.item_id, s.item.name, s.item.style_code, s.item.size_display, s.price,
         s.shipping_charged, s.tax_collected, s.fees_total, s.payout, s.item.cost_basis, s.shipping_cost, s.other_costs,
         s.profit, max((s.sold_on - s.item.bought_on).days, 0)]
        for s in qs
    )
    return _csv(header, rows)


def expenses_csv(user, year: int | None = None) -> str:
    header = ["spent_on", "category", "description", "amount", "miles", "mileage_rate"]
    qs = Expense.objects.filter(owner=user)
    if year:
        qs = qs.filter(spent_on__year=year)
    return _csv(header, ([e.spent_on, e.category, e.description, e.amount, e.miles, e.mileage_rate] for e in qs))


def tax_csv(user, year: int) -> str:
    return _csv(["line", "amount"], ([label, amount] for label, amount in tax_summary(user, year).rows()))


def everything_zip(user) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("items.csv", items_csv(user))
        z.writestr("sales.csv", sales_csv(user))
        z.writestr("expenses.csv", expenses_csv(user))
        years = sorted({d.year for d in Sale.objects.filter(item__owner=user).dates("sold_on", "year")})
        for y in years:
            z.writestr(f"tax-summary-{y}.csv", tax_csv(user, y))
    return buf.getvalue()


__all__ = ["items_csv", "sales_csv", "expenses_csv", "tax_csv", "everything_zip", "safe", "Decimal"]
