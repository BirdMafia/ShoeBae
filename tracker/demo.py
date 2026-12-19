"""Sample data for demo accounts and screenshots. Deterministic for a given seed."""
from __future__ import annotations

import datetime as dt
import random
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from . import fees
from .models import Expense, Item, Listing, Lot, Sale, profile_for

CATALOG = [
    # name, brand, style, colorway, retail, typical resale
    ("Air Jordan 1 Retro High OG", "Jordan", "DZ5485-612", "Varsity Red", 180, 240),
    ("Air Jordan 4 Retro", "Jordan", "FV5029-006", "Black Cat", 215, 330),
    ("Air Jordan 11 Retro", "Jordan", "CT8012-170", "Legend Blue", 230, 270),
    ("Nike Dunk Low Retro", "Nike", "DD1391-100", "Panda", 115, 135),
    ("Nike Dunk Low SE", "Nike", "FQ8249-100", "Sail Multi", 120, 165),
    ("Nike SB Dunk Low Pro", "Nike", "FD2629-400", "Navy Gum", 120, 190),
    ("Air Max 1 '86 OG", "Nike", "DQ3989-100", "Big Bubble Red", 160, 175),
    ("New Balance 9060", "New Balance", "U9060GRY", "Rain Cloud", 150, 180),
    ("New Balance 550", "New Balance", "BB550WT1", "White Green", 110, 115),
    ("adidas Samba OG", "adidas", "B75806", "Cloud White", 100, 125),
    ("adidas Yeezy Boost 350 V2", "adidas", "HQ6316", "Onyx", 230, 210),
    ("ASICS Gel-1130", "ASICS", "1201A256-118", "White Clay Canyon", 110, 135),
    ("Travis Scott x Air Jordan 1 Low OG", "Jordan", "DM7866-162", "Medium Olive", 150, 460),
    ("Nike Kobe 6 Protro", "Nike", "CW2190-300", "Grinch", 190, 520),
]
SOURCES = ["Nike SNKRS", "Foot Locker", "Local trade", "Goodwill", "Sneaker show", "Facebook seller", "Outlet"]
MARKETS = ["stockx", "stockx", "goat", "ebay", "ebay", "local", "grailed", "mercari"]
SIZES = [Decimal(s) for s in ("7", "8", "8.5", "9", "9.5", "10", "10.5", "11", "12")]


@transaction.atomic
def seed(user, pairs: int = 48, rng_seed: int = 7) -> None:
    rng = random.Random(rng_seed)
    profile = profile_for(user)
    profile.stockx_level = 2
    profile.save()
    today = timezone.localdate()

    lot = Lot.objects.create(owner=user, name="Estate sale bundle", bought_on=today - dt.timedelta(days=120),
                             source="Estate sale", total_cost=Decimal("420.00"), notes="6 pairs, mixed condition")
    for i in range(6):
        name, brand, style, color, retail, resale = rng.choice(CATALOG[3:10])
        Item.objects.create(owner=user, lot=lot, name=name, brand=brand, style_code=style, colorway=color,
                            size=rng.choice(SIZES), condition=rng.choice(["vnds", "used"]), bought_on=lot.bought_on,
                            source=lot.source, market_value=Decimal(resale) * Decimal("0.7"))
    lot.split_cost_evenly()

    for n in range(pairs):
        name, brand, style, color, retail, resale = rng.choice(CATALOG)
        bought = today - dt.timedelta(days=rng.randint(3, 420))
        price = Decimal(retail) if rng.random() < 0.6 else (Decimal(min(retail, resale)) * Decimal(rng.uniform(0.55, 0.85))).quantize(Decimal("1"))
        item = Item.objects.create(
            owner=user, name=name, brand=brand, style_code=style, colorway=color, size=rng.choice(SIZES),
            purchase_price=price, purchase_tax=(price * Decimal("0.0825")).quantize(Decimal("0.01")) if rng.random() < 0.3 else 0,
            bought_on=bought, source=rng.choice(SOURCES), market_value=Decimal(resale),
            upc=f"19{rng.randint(10**9, 10**10 - 1)}",
        )
        days_held = (today - bought).days
        if rng.random() < 0.62 and days_held > 5:
            sold = bought + dt.timedelta(days=rng.randint(2, min(days_held, 120)))
            market = rng.choice(MARKETS)
            sale_price = (Decimal(resale) * Decimal(rng.uniform(0.95, 1.25))).quantize(Decimal("1"))
            ships = market in ("ebay", "grailed", "mercari")
            sale = Sale(item=item, marketplace=market, sold_on=sold, price=sale_price,
                        shipping_charged=Decimal("14.95") if ships and rng.random() < 0.5 else 0,
                        shipping_cost=Decimal("13.40") if ships else 0,
                        order_id=f"{market[:2].upper()}-{10000 + n}")
            sale.calculate(profile)
            sale.save()
            item.refresh_status()
        elif rng.random() < 0.5:
            Listing.objects.create(item=item, marketplace=rng.choice(["stockx", "goat", "ebay"]),
                                   price=(Decimal(resale) * Decimal("1.05")).quantize(Decimal("1")),
                                   listed_on=bought + dt.timedelta(days=1))
            item.refresh_status()

    for m in range(12):
        day = today - dt.timedelta(days=30 * m + rng.randint(0, 20))
        Expense.objects.create(owner=user, spent_on=day, category="supplies", description="Boxes, tape, bubble wrap",
                               amount=Decimal(rng.randint(18, 45)))
        if m % 3 == 0:
            e = Expense(owner=user, spent_on=day, category="mileage", description="Outlet run", miles=Decimal(rng.randint(30, 90)))
            e.apply_mileage(profile)
            e.save()
    Expense.objects.create(owner=user, spent_on=today - dt.timedelta(days=60), category="events",
                           description="Sneaker show table", amount=Decimal("150"))
    Expense.objects.create(owner=user, spent_on=today - dt.timedelta(days=15), category="software",
                           description="Raffle app subscription", amount=Decimal("19.99"))


__all__ = ["seed", "fees"]
