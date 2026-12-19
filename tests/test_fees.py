from decimal import Decimal as D

import pytest

from tracker import fees


def total(m, price, ship=0, tax=0, **opts):
    return fees.compute(m, price, ship, tax, fees.FeeOptions(**opts)).total


def test_stockx_levels_and_minimum():
    assert total("stockx", 200) == D("24.00")  # 9% + 3%
    assert total("stockx", 200, stockx_level=5) == D("20.00")  # 7% + 3%
    assert total("stockx", 40) == D("6.20")  # $5 minimum transaction fee + 3%
    assert fees.compute("stockx", 200, shipping_charged=15).payout == D("176.00")  # shipping isn't the seller's


def test_goat_commission_seller_fee_and_cash_out():
    r = fees.compute("goat", 200)
    assert [l.amount for l in r.lines] == [D("19.00"), D("5.00"), D("5.10")]  # 2.9% of 176
    assert total("goat", 200, goat_prepaid_label=False, goat_cash_out=False) == D("19.00")
    assert total("goat", 200, goat_tier="<50", goat_cash_out=False, goat_prepaid_label=False) == D("50.00")


def test_ebay_sneaker_threshold():
    assert total("ebay", 150) == D("12.00")  # 8% at $150+, no per-order fee
    assert total("ebay", 149.99) == D("20.80")  # 13.6% + $0.40
    assert total("ebay", 100, ship=10, tax=8) == D("16.45")  # 13.6% of 118 + 0.40
    assert total("ebay", 8) == D("1.39")  # per-order fee is $0.30 at $10 or less
    assert fees.compute("ebay", 200, shipping_charged=15).payout == D("197.80")


def test_grailed_tiers():
    assert total("grailed", 200) == D("25.47")  # 9% + 3.49% + 0.49
    assert total("grailed", 100) == D("9.98")  # 6% + 3.49% + 0.49
    assert total("grailed", 20) == D("3.18")  # $1.99 minimum commission + 0.70 + 0.49
    assert total("grailed", 110, ship=15, grailed_label=False) == D("16.10")  # 9% of 125 + 3.49% of 125 + .49


def test_flat_and_percentage_marketplaces():
    assert total("poshmark", 14.99) == D("2.95")
    assert total("poshmark", 100) == D("20.00")
    assert total("mercari", 100, ship=10) == D("11.00")
    assert total("depop", 100) == D("3.75")
    assert total("facebook", 5) == D("0.80")
    assert total("facebook", 100) == D("10.00")
    assert total("whatnot", 100, ship=10) == D("11.49")  # 8% + 2.9% of 110 + 0.30
    assert total("local", 100) == D("0")
    assert total("consignment", 300, consignment_pct=D("15")) == D("45.00")


def test_compare_is_sorted_best_first():
    results = fees.compare(200)
    payouts = [r.payout for r in results]
    assert payouts == sorted(payouts, reverse=True)


def test_rejects_bad_input():
    with pytest.raises(ValueError):
        fees.compute("nope", 10)
    with pytest.raises(ValueError):
        fees.compute("ebay", -1)


def test_breakdown_is_serialisable_and_versioned():
    d = fees.compute("stockx", 100).as_dict()
    assert d["rules_version"] == fees.RULES_VERSION and d["payout"] == "88.00"
