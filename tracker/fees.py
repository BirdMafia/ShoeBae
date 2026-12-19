"""Marketplace fee engine.

Pure functions, no Django. Each marketplace's rules live in ``RULES`` with the date
they were checked and where they come from, so they're easy to update when a
marketplace changes its fees. A sale stores the breakdown it was computed with
(``RULES_VERSION``), so old sales never change when the rules do.

All money is ``Decimal``; each fee line is rounded to the cent, half up.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

RULES_VERSION = "2026-12-19"
CENT = Decimal("0.01")
ZERO = Decimal("0")


def money(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def pct(rate: str) -> Decimal:
    return Decimal(rate) / Decimal(100)


@dataclass(frozen=True)
class Rule:
    key: str
    label: str
    summary: str
    source: str
    checked: str = RULES_VERSION
    buyer_shipping_to_seller: bool = True  # does the seller receive shipping the buyer paid?


RULES: dict[str, Rule] = {
    r.key: r
    for r in [
        Rule("stockx", "StockX", "Seller level fee 9% (L1) to 7% (L5) + 3% processing; $5 minimum transaction fee.",
             "https://stockx.com/help/en-US/articles/What-are-StockXs-fees-for-sellers", buyer_shipping_to_seller=False),
        Rule("goat", "GOAT", "9.5% commission at rating 90+ (15/20/25% lower) + $5 seller fee if prepaid label ($0 drop-off) + 2.9% cash-out.",
             "https://www.goat.com/fees", buyer_shipping_to_seller=False),
        Rule("ebay", "eBay", "Athletic shoes: 8% at $150+ with no per-order fee; under $150: 13.6% + $0.40 per order ($0.30 if $10 or less), on the total incl. shipping and tax.",
             "https://www.underpriced.app/blog/platform-fees-comparison-2026"),
        Rule("mercari", "Mercari", "10% of item price plus buyer-paid shipping.",
             "https://www.underpriced.app/blog/platform-fees-comparison-2026"),
        Rule("poshmark", "Poshmark", "20% of the price; $2.95 flat under $15. Buyer pays the label.",
             "https://www.underpriced.app/blog/platform-fees-comparison-2026", buyer_shipping_to_seller=False),
        Rule("depop", "Depop", "No selling fee; 3.3% + $0.45 payment processing on the whole order.",
             "https://www.underpriced.app/blog/platform-fees-comparison-2026"),
        Rule("grailed", "Grailed", "9% commission at $120+, 6% ($1.99 min) under $120; + 3.49% + $0.49 processing.",
             "https://support.grailed.com/hc/en-us/articles/30282580172045-What-are-the-fees"),
        Rule("facebook", "Facebook Marketplace (shipped)", "10% of the whole order, $0.80 minimum. Local pickup is free (use Local).",
             "https://www.underpriced.app/blog/platform-fees-comparison-2026"),
        Rule("whatnot", "Whatnot", "8% commission on the item + 2.9% + $0.30 processing on the whole order.",
             "https://www.voolist.com/blog/whatnot-fees-2026"),
        Rule("local", "Local / cash", "No fees.", ""),
        Rule("consignment", "Consignment shop", "The shop keeps your consignment percentage (set in Settings).", ""),
        Rule("other", "Other", "No fees unless you enter them.", ""),
    ]
}

MARKETPLACE_CHOICES = [(r.key, r.label) for r in RULES.values()]

STOCKX_LEVELS = {1: "9", 2: "8.5", 3: "8", 4: "7.5", 5: "7"}
GOAT_TIERS = {"90+": "9.5", "70-89": "15", "50-69": "20", "<50": "25"}


@dataclass
class FeeOptions:
    stockx_level: int = 1
    goat_tier: str = "90+"
    goat_prepaid_label: bool = True
    goat_cash_out: bool = True
    grailed_label: bool = True
    consignment_pct: Decimal = Decimal("20")


@dataclass
class FeeLine:
    label: str
    amount: Decimal

    def as_dict(self) -> dict:
        return {"label": self.label, "amount": str(self.amount)}


@dataclass
class FeeResult:
    marketplace: str
    price: Decimal
    shipping_charged: Decimal
    tax: Decimal
    lines: list[FeeLine] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        return sum((line.amount for line in self.lines), ZERO)

    @property
    def payout(self) -> Decimal:
        """What lands in the seller's account (before their own shipping costs)."""
        shipping = self.shipping_charged if RULES[self.marketplace].buyer_shipping_to_seller else ZERO
        return money(self.price + shipping - self.total)

    def as_dict(self) -> dict:
        return {
            "rules_version": RULES_VERSION,
            "marketplace": self.marketplace,
            "lines": [line.as_dict() for line in self.lines],
            "total": str(self.total),
            "payout": str(self.payout),
        }


def compute(
    marketplace: str,
    price,
    shipping_charged=ZERO,
    tax=ZERO,
    options: FeeOptions | None = None,
) -> FeeResult:
    """Fees for one sale. ``price`` is the item price, ``shipping_charged`` what the
    buyer paid for shipping, ``tax`` sales tax the marketplace collected (some
    marketplaces charge their percentage on it)."""
    if marketplace not in RULES:
        raise ValueError(f"unknown marketplace: {marketplace}")
    opts = options or FeeOptions()
    price, ship, tax = Decimal(price), Decimal(shipping_charged), Decimal(tax)
    if price < 0 or ship < 0 or tax < 0:
        raise ValueError("amounts cannot be negative")
    res = FeeResult(marketplace, money(price), money(ship), money(tax))
    add = lambda label, amount: res.lines.append(FeeLine(label, money(amount)))  # noqa: E731
    order_total = price + ship + tax

    if marketplace == "stockx":
        level = opts.stockx_level if opts.stockx_level in STOCKX_LEVELS else 1
        rate = STOCKX_LEVELS[level]
        add(f"Transaction fee (Level {level}, {rate}%)", max(price * pct(rate), Decimal("5.00")))
        add("Payment processing (3%)", price * pct("3"))
    elif marketplace == "goat":
        tier = opts.goat_tier if opts.goat_tier in GOAT_TIERS else "90+"
        rate = GOAT_TIERS[tier]
        commission = money(price * pct(rate))
        add(f"Commission ({rate}%, rating {tier})", commission)
        seller_fee = Decimal("5.00") if opts.goat_prepaid_label else ZERO
        if seller_fee:
            add("Seller fee (prepaid label)", seller_fee)
        if opts.goat_cash_out:
            add("Cash-out fee (2.9%)", (price - commission - seller_fee) * pct("2.9"))
    elif marketplace == "ebay":
        if price >= 150:
            add("Final value fee (athletic shoes $150+, 8%)", order_total * pct("8"))
        else:
            add("Final value fee (13.6%)", order_total * pct("13.6"))
            add("Per-order fee", Decimal("0.30") if order_total <= 10 else Decimal("0.40"))
    elif marketplace == "mercari":
        add("Selling fee (10%)", (price + ship) * pct("10"))
    elif marketplace == "poshmark":
        add("Commission" + (" (flat $2.95)" if price < 15 else " (20%)"),
            Decimal("2.95") if price < 15 else price * pct("20"))
    elif marketplace == "depop":
        add("Payment processing (3.3% + $0.45)", order_total * pct("3.3") + Decimal("0.45"))
    elif marketplace == "grailed":
        base = price if opts.grailed_label else price + ship
        if base >= 120:
            add("Commission (9%)", base * pct("9"))
        else:
            add("Commission (6%, $1.99 min)", max(base * pct("6"), Decimal("1.99")))
        add("Payment processing (3.49% + $0.49)", order_total * pct("3.49") + Decimal("0.49"))
    elif marketplace == "facebook":
        add("Selling fee (10%, $0.80 min)", max(order_total * pct("10"), Decimal("0.80")))
    elif marketplace == "whatnot":
        add("Commission (8%)", price * pct("8"))
        add("Payment processing (2.9% + $0.30)", order_total * pct("2.9") + Decimal("0.30"))
    elif marketplace == "consignment":
        rate = Decimal(opts.consignment_pct)
        add(f"Consignment split ({rate.normalize()}%)", price * rate / 100)
    # local / other: no fees
    return res


def compare(price, shipping_charged=ZERO, tax=ZERO, options: FeeOptions | None = None,
            include=("stockx", "goat", "ebay", "grailed", "mercari", "poshmark", "depop", "facebook", "whatnot")):
    """Payout at each marketplace for the same price, best first."""
    results = [compute(m, price, shipping_charged, tax, options) for m in include]
    return sorted(results, key=lambda r: r.payout, reverse=True)
