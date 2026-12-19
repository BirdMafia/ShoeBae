"""Numbers for the dashboard and the yearly tax summary."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from django.utils import timezone

from . import fees
from .models import Expense, Item, Sale

ZERO = Decimal("0")


def _sum(values) -> Decimal:
    return sum(values, ZERO)


@dataclass
class Group:
    key: str
    label: str
    count: int = 0
    revenue: Decimal = ZERO
    profit: Decimal = ZERO

    @property
    def margin(self):
        return (self.profit / self.revenue * 100).quantize(Decimal("0.1")) if self.revenue else None


@dataclass
class Dashboard:
    start: dt.date
    end: dt.date
    sales_count: int = 0
    revenue: Decimal = ZERO
    fees: Decimal = ZERO
    cogs: Decimal = ZERO
    shipping: Decimal = ZERO
    expenses: Decimal = ZERO
    gross_profit: Decimal = ZERO
    net_profit: Decimal = ZERO
    avg_days_to_sell: int | None = None
    in_stock_count: int = 0
    in_stock_cost: Decimal = ZERO
    in_stock_market: Decimal = ZERO
    needs_cost: int = 0
    sell_through: Decimal | None = None
    aging: dict = field(default_factory=dict)
    by_marketplace: list = field(default_factory=list)
    by_brand: list = field(default_factory=list)
    monthly: list = field(default_factory=list)
    stale: list = field(default_factory=list)


def dashboard(user, start: dt.date, end: dt.date) -> Dashboard:
    d = Dashboard(start, end)
    sales = list(Sale.objects.filter(item__owner=user, sold_on__range=(start, end)).select_related("item"))
    d.sales_count = len(sales)
    d.revenue = _sum(s.gross for s in sales)
    d.fees = _sum(s.fees_total for s in sales)
    d.cogs = _sum(s.item.cost_basis for s in sales)
    d.shipping = _sum(s.shipping_cost + s.other_costs for s in sales)
    d.gross_profit = _sum(s.profit for s in sales)
    d.expenses = _sum(Expense.objects.filter(owner=user, spent_on__range=(start, end)).values_list("amount", flat=True))
    d.net_profit = d.gross_profit - d.expenses
    if sales:
        d.avg_days_to_sell = round(sum(max((s.sold_on - s.item.bought_on).days, 0) for s in sales) / len(sales))

    open_items = list(Item.objects.filter(owner=user, status__in=[Item.Status.IN_STOCK, Item.Status.LISTED]))
    d.in_stock_count = len(open_items)
    d.in_stock_cost = _sum(i.cost_basis for i in open_items)
    d.in_stock_market = _sum(i.market_value or i.cost_basis for i in open_items)
    d.needs_cost = Item.objects.filter(owner=user, needs_cost=True).count()
    if d.sales_count + d.in_stock_count:
        d.sell_through = (Decimal(d.sales_count) / (d.sales_count + d.in_stock_count) * 100).quantize(Decimal("0.1"))
    today = timezone.localdate()
    buckets = {"0-30 days": 0, "31-90 days": 0, "91-180 days": 0, "180+ days": 0}
    for i in open_items:
        age = (today - i.bought_on).days
        key = "0-30 days" if age <= 30 else "31-90 days" if age <= 90 else "91-180 days" if age <= 180 else "180+ days"
        buckets[key] += 1
    d.aging = buckets
    d.stale = sorted((i for i in open_items if (today - i.bought_on).days > 90), key=lambda i: i.bought_on)[:8]

    by_mkt: dict[str, Group] = {}
    by_brand: dict[str, Group] = {}
    monthly: dict[str, Group] = {}
    for s in sales:
        for table, key, label in (
            (by_mkt, s.marketplace, s.get_marketplace_display()),
            (by_brand, (s.item.brand or "Unbranded").strip(), (s.item.brand or "Unbranded").strip()),
            (monthly, s.sold_on.strftime("%Y-%m"), s.sold_on.strftime("%b %Y")),
        ):
            g = table.setdefault(key, Group(key, label))
            g.count += 1
            g.revenue += s.gross
            g.profit += s.profit
    d.by_marketplace = sorted(by_mkt.values(), key=lambda g: g.profit, reverse=True)
    d.by_brand = sorted(by_brand.values(), key=lambda g: g.profit, reverse=True)[:8]
    d.monthly = [monthly[k] for k in sorted(monthly)]
    return d


@dataclass
class TaxSummary:
    year: int
    gross_receipts: Decimal = ZERO
    fees: Decimal = ZERO
    shipping: Decimal = ZERO
    beginning_inventory: Decimal = ZERO
    purchases: Decimal = ZERO
    ending_inventory: Decimal = ZERO
    expenses_by_category: list = field(default_factory=list)
    expenses_total: Decimal = ZERO
    miles: Decimal = ZERO
    gross_by_marketplace: list = field(default_factory=list)
    sales_count: int = 0
    missing_cost: int = 0

    @property
    def cogs(self) -> Decimal:
        return self.beginning_inventory + self.purchases - self.ending_inventory

    @property
    def gross_profit(self) -> Decimal:
        return self.gross_receipts - self.cogs

    @property
    def net_profit(self) -> Decimal:
        return self.gross_profit - self.fees - self.shipping - self.expenses_total

    def rows(self):
        """Flat rows for CSV export."""
        yield ("Tax year", self.year)
        yield ("Gross receipts (price + shipping charged)", self.gross_receipts)
        yield ("Beginning inventory (line 35)", self.beginning_inventory)
        yield ("Purchases (line 36)", self.purchases)
        yield ("Ending inventory (line 41)", self.ending_inventory)
        yield ("Cost of goods sold (line 42)", self.cogs)
        yield ("Gross profit", self.gross_profit)
        yield ("Marketplace fees and commissions", self.fees)
        yield ("Shipping and other per-sale costs", self.shipping)
        for label, amount in self.expenses_by_category:
            yield (f"Expense: {label}", amount)
        yield ("Business miles", self.miles)
        yield ("Net profit (estimate)", self.net_profit)
        for label, amount in self.gross_by_marketplace:
            yield (f"Gross paid through {label} (compare with its 1099-K)", amount)


def tax_summary(user, year: int) -> TaxSummary:
    t = TaxSummary(year)
    start, end = dt.date(year, 1, 1), dt.date(year, 12, 31)
    excluded = [Item.Status.PERSONAL, Item.Status.RETURNED]
    items = Item.objects.filter(owner=user).exclude(status__in=excluded).select_related("sale")

    def sold_before(item, day):
        return hasattr(item, "sale") and item.sale.sold_on < day

    for item in items:
        if item.bought_on < start and not sold_before(item, start):
            t.beginning_inventory += item.cost_basis
        if start <= item.bought_on <= end:
            t.purchases += item.cost_basis
        if item.bought_on <= end and not sold_before(item, end + dt.timedelta(days=1)):
            t.ending_inventory += item.cost_basis

    sales = list(Sale.objects.filter(item__owner=user, sold_on__range=(start, end)).select_related("item"))
    t.sales_count = len(sales)
    t.missing_cost = sum(1 for s in sales if s.item.needs_cost)
    t.gross_receipts = _sum(s.gross for s in sales)
    t.fees = _sum(s.fees_total for s in sales)
    t.shipping = _sum(s.shipping_cost + s.other_costs for s in sales)
    by_mkt = defaultdict(lambda: ZERO)
    for s in sales:
        by_mkt[s.get_marketplace_display()] += s.gross + s.tax_collected
    t.gross_by_marketplace = sorted(by_mkt.items(), key=lambda kv: kv[1], reverse=True)

    cats = defaultdict(lambda: ZERO)
    for e in Expense.objects.filter(owner=user, spent_on__range=(start, end)):
        cats[e.get_category_display()] += e.amount
        if e.miles:
            t.miles += e.miles
    t.expenses_by_category = sorted(cats.items(), key=lambda kv: kv[1], reverse=True)
    t.expenses_total = _sum(cats.values())
    return t


def money(v):
    return fees.money(v)
