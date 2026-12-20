from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def usd(value, places=2):
    if value is None or value == "":
        return "—"
    try:
        d = Decimal(value)
    except (InvalidOperation, TypeError):
        return value
    sign = "-" if d < 0 else ""
    fmt = f"{{:,.{int(places)}f}}"
    return f"{sign}${fmt.format(abs(d))}"


@register.filter
def pos_neg(value):
    try:
        d = Decimal(value)
    except (InvalidOperation, TypeError):
        return ""
    return "pos" if d > 0 else "neg" if d < 0 else ""


@register.simple_tag(takes_context=True)
def qs(context, **kwargs):
    """Current query string with some keys replaced: {% qs page=2 %}"""
    params = context["request"].GET.copy()
    for k, v in kwargs.items():
        if v in (None, ""):
            params.pop(k, None)
        else:
            params[k] = v
    return "?" + params.urlencode() if params else "?"
