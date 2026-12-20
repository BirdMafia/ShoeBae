from __future__ import annotations

import uuid
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from . import fees

MONEY = {"max_digits": 10, "decimal_places": 2}
ALLOWED_UPLOADS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".pdf"}


def validate_upload(f):
    ext = Path(f.name).suffix.lower()
    if ext not in ALLOWED_UPLOADS:
        raise ValidationError("Upload a JPG, PNG, WEBP, HEIC or PDF file.")
    if f.size > settings.MAX_UPLOAD_BYTES:
        raise ValidationError("Files must be 8 MB or smaller.")


def private_upload_path(instance, filename):
    """Random names inside a per-user folder. Files are only served by an owner-checked view."""
    ext = Path(filename).suffix.lower()
    return f"u{instance.owner_id}/{uuid.uuid4().hex}{ext}"


def validate_half_size(value):
    if value is not None and (value * 2) % 1 != 0:
        raise ValidationError("Sizes go in half steps (e.g. 9 or 9.5).")


class Profile(models.Model):
    """Per-user preferences that feed the fee engine and reports."""

    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    stockx_level = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1), MaxValueValidator(5)])
    goat_tier = models.CharField(max_length=6, default="90+", choices=[(k, f"Rating {k}") for k in fees.GOAT_TIERS])
    goat_prepaid_label = models.BooleanField(default=True, help_text="Use GOAT's prepaid label ($5 seller fee) instead of drop-off.")
    goat_cash_out = models.BooleanField(default=True, help_text="Include GOAT's 2.9% cash-out fee.")
    grailed_label = models.BooleanField(default=True, help_text="Use Grailed labels (commission on item price only).")
    consignment_pct = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("20"),
                                          validators=[MinValueValidator(0), MaxValueValidator(100)])
    mileage_rate = models.DecimalField(max_digits=5, decimal_places=3, default=Decimal("0.760"),
                                       help_text="Dollars per business mile (IRS: $0.725 Jan-Jun 2026, $0.76 from July 1, 2026).")
    default_marketplace = models.CharField(max_length=20, choices=fees.MARKETPLACE_CHOICES, default="stockx")
    is_demo = models.BooleanField(default=False)

    def fee_options(self) -> fees.FeeOptions:
        return fees.FeeOptions(
            stockx_level=self.stockx_level,
            goat_tier=self.goat_tier,
            goat_prepaid_label=self.goat_prepaid_label,
            goat_cash_out=self.goat_cash_out,
            grailed_label=self.grailed_label,
            consignment_pct=self.consignment_pct,
        )

    def __str__(self):
        return f"Profile({self.owner_id})"


class Lot(models.Model):
    """A bulk buy (e.g. 6 pairs for $900). Its cost can be split across its pairs."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="lots")
    name = models.CharField(max_length=120)
    bought_on = models.DateField(default=timezone.localdate)
    source = models.CharField(max_length=120, blank=True)
    total_cost = models.DecimalField(**MONEY, validators=[MinValueValidator(0)])
    notes = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-bought_on", "-id"]

    def __str__(self):
        return self.name

    def split_cost_evenly(self) -> int:
        """Set each pair's purchase price to an equal share; the last pair absorbs rounding."""
        items = list(self.items.order_by("id"))
        if not items:
            return 0
        share = fees.money(self.total_cost / len(items))
        for item in items[:-1]:
            item.purchase_price = share
        items[-1].purchase_price = self.total_cost - share * (len(items) - 1)
        Item.objects.bulk_update(items, ["purchase_price"])
        return len(items)


class Item(models.Model):
    class Status(models.TextChoices):
        IN_STOCK = "in_stock", "In stock"
        LISTED = "listed", "Listed"
        SOLD = "sold", "Sold"
        RETURNED = "returned", "Returned to seller"
        PERSONAL = "personal", "Kept / personal"

    class Condition(models.TextChoices):
        NEW = "new", "New (DS)"
        VNDS = "vnds", "Very near deadstock"
        USED = "used", "Used"

    class Box(models.TextChoices):
        GOOD = "good", "Good box"
        DAMAGED = "damaged", "Damaged box"
        NONE = "none", "No box"
        REPLACEMENT = "replacement", "Replacement box"

    class SizeSystem(models.TextChoices):
        US_M = "us_m", "US Men"
        US_W = "us_w", "US Women"
        GS = "gs", "Grade school"
        PS = "ps", "Preschool"
        TD = "td", "Toddler"
        UK = "uk", "UK"
        EU = "eu", "EU"
        OTHER = "other", "Other / apparel"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="items")
    lot = models.ForeignKey(Lot, null=True, blank=True, on_delete=models.SET_NULL, related_name="items")
    name = models.CharField(max_length=160, help_text="e.g. Air Jordan 1 Retro High OG")
    brand = models.CharField(max_length=60, blank=True)
    style_code = models.CharField("Style code / SKU", max_length=40, blank=True, db_index=True, help_text="e.g. DZ5485-612")
    colorway = models.CharField(max_length=120, blank=True)
    size = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True, validators=[validate_half_size])
    size_system = models.CharField(max_length=6, choices=SizeSystem.choices, default=SizeSystem.US_M)
    size_label = models.CharField(max_length=20, blank=True, help_text="For apparel or odd sizes (e.g. L, 10C).")
    condition = models.CharField(max_length=6, choices=Condition.choices, default=Condition.NEW)
    box = models.CharField(max_length=12, choices=Box.choices, default=Box.GOOD)
    upc = models.CharField("UPC / barcode", max_length=20, blank=True, db_index=True)
    purchase_price = models.DecimalField(**MONEY, default=Decimal("0"), validators=[MinValueValidator(0)])
    purchase_tax = models.DecimalField("Sales tax paid", **MONEY, default=Decimal("0"), validators=[MinValueValidator(0)])
    purchase_shipping = models.DecimalField("Shipping paid", **MONEY, default=Decimal("0"), validators=[MinValueValidator(0)])
    bought_on = models.DateField(default=timezone.localdate)
    source = models.CharField(max_length=120, blank=True, help_text="Where you bought it (Nike SNKRS, Foot Locker, a person...).")
    market_value = models.DecimalField("Your market estimate", **MONEY, null=True, blank=True, validators=[MinValueValidator(0)])
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.IN_STOCK, db_index=True)
    needs_cost = models.BooleanField(default=False, help_text="Imported without a purchase price.")
    photo = models.FileField(upload_to=private_upload_path, blank=True, validators=[validate_upload])
    receipt = models.FileField(upload_to=private_upload_path, blank=True, validators=[validate_upload])
    notes = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-bought_on", "-id"]
        indexes = [models.Index(fields=["owner", "status"])]

    def __str__(self):
        return f"{self.name} {self.size_display}".strip()

    @property
    def size_display(self) -> str:
        if self.size_label:
            return self.size_label
        if self.size is None:
            return ""
        num = f"{self.size.normalize():f}"
        suffix = {"us_w": "W", "gs": "Y", "ps": "C", "td": "C", "uk": " UK", "eu": " EU"}.get(self.size_system, "")
        return f"{num}{suffix}"

    @property
    def cost_basis(self) -> Decimal:
        return self.purchase_price + self.purchase_tax + self.purchase_shipping

    @property
    def days_held(self) -> int:
        end = self.sale.sold_on if self.status == self.Status.SOLD and hasattr(self, "sale") else timezone.localdate()
        return max((end - self.bought_on).days, 0)

    @property
    def is_open(self) -> bool:
        return self.status in (self.Status.IN_STOCK, self.Status.LISTED)

    def refresh_status(self):
        """Keep status in step with sales and active listings."""
        if hasattr(self, "sale"):
            self.status = self.Status.SOLD
        elif self.status in (self.Status.IN_STOCK, self.Status.LISTED, self.Status.SOLD):
            self.status = self.Status.LISTED if self.listings.filter(active=True).exists() else self.Status.IN_STOCK
        self.save(update_fields=["status", "updated"])


class Listing(models.Model):
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name="listings")
    marketplace = models.CharField(max_length=20, choices=fees.MARKETPLACE_CHOICES)
    price = models.DecimalField(**MONEY, validators=[MinValueValidator(0)])
    url = models.URLField(blank=True, max_length=500)
    listed_on = models.DateField(default=timezone.localdate)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-active", "-listed_on"]

    def __str__(self):
        return f"{self.get_marketplace_display()} ${self.price}"

    def estimate(self, profile: Profile) -> fees.FeeResult:
        return fees.compute(self.marketplace, self.price, options=profile.fee_options())


class Sale(models.Model):
    item = models.OneToOneField(Item, on_delete=models.CASCADE, related_name="sale")
    marketplace = models.CharField(max_length=20, choices=fees.MARKETPLACE_CHOICES)
    sold_on = models.DateField(default=timezone.localdate)
    price = models.DecimalField("Sale price", **MONEY, validators=[MinValueValidator(0)])
    shipping_charged = models.DecimalField("Shipping the buyer paid", **MONEY, default=Decimal("0"), validators=[MinValueValidator(0)])
    tax_collected = models.DecimalField("Sales tax the marketplace collected", **MONEY, default=Decimal("0"),
                                        validators=[MinValueValidator(0)])
    shipping_cost = models.DecimalField("Your shipping cost (label)", **MONEY, default=Decimal("0"), validators=[MinValueValidator(0)])
    other_costs = models.DecimalField("Other costs (cleaning, box...)", **MONEY, default=Decimal("0"), validators=[MinValueValidator(0)])
    fee_override = models.DecimalField("Actual fees (if you know them)", **MONEY, null=True, blank=True,
                                       validators=[MinValueValidator(0)],
                                       help_text="Leave blank to use the calculated fees.")
    fees_total = models.DecimalField(**MONEY, default=Decimal("0"))
    fee_breakdown = models.JSONField(default=dict, blank=True)
    payout = models.DecimalField(**MONEY, default=Decimal("0"))
    order_id = models.CharField(max_length=80, blank=True, db_index=True)
    notes = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-sold_on", "-id"]

    def __str__(self):
        return f"Sale of {self.item}"

    def calculate(self, profile: Profile):
        result = fees.compute(self.marketplace, self.price, self.shipping_charged, self.tax_collected, profile.fee_options())
        self.fee_breakdown = result.as_dict()
        rule = fees.RULES[self.marketplace]
        gross = self.price + (self.shipping_charged if rule.buyer_shipping_to_seller else Decimal("0"))
        if self.fee_override is not None:
            self.fees_total = self.fee_override
            self.fee_breakdown["override"] = str(self.fee_override)
        else:
            self.fees_total = result.total
        self.payout = fees.money(gross - self.fees_total)

    @property
    def gross(self) -> Decimal:
        """Gross receipts as reported to tax authorities (price + shipping the buyer paid)."""
        return self.price + self.shipping_charged

    @property
    def profit(self) -> Decimal:
        return self.payout - self.item.cost_basis - self.shipping_cost - self.other_costs

    @property
    def roi(self) -> Decimal | None:
        basis = self.item.cost_basis
        if basis <= 0:
            return None
        return (self.profit / basis * 100).quantize(Decimal("0.1"))


class Expense(models.Model):
    class Category(models.TextChoices):
        SUPPLIES = "supplies", "Shipping supplies"
        POSTAGE = "postage", "Postage not tied to a sale"
        SOFTWARE = "software", "Apps, bots, subscriptions"
        RAFFLES = "raffles", "Raffle / draw entries"
        AUTHENTICATION = "authentication", "Authentication / cleaning"
        TRAVEL = "travel", "Travel (not mileage)"
        MILEAGE = "mileage", "Mileage"
        EVENTS = "events", "Sneaker show tables / events"
        FEES = "fees", "Other platform fees"
        OTHER = "other", "Other"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="expenses")
    spent_on = models.DateField(default=timezone.localdate)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.SUPPLIES)
    description = models.CharField(max_length=200, blank=True)
    amount = models.DecimalField(**MONEY, default=Decimal("0"), validators=[MinValueValidator(0)])
    miles = models.DecimalField(max_digits=8, decimal_places=1, null=True, blank=True, validators=[MinValueValidator(0)])
    mileage_rate = models.DecimalField(max_digits=5, decimal_places=3, null=True, blank=True)
    receipt = models.FileField(upload_to=private_upload_path, blank=True, validators=[validate_upload])
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-spent_on", "-id"]

    def __str__(self):
        return f"{self.get_category_display()} ${self.amount}"

    def apply_mileage(self, profile: Profile):
        if self.category == self.Category.MILEAGE and self.miles is not None:
            self.mileage_rate = self.mileage_rate or profile.mileage_rate
            self.amount = fees.money(self.miles * self.mileage_rate)


class AuditEvent(models.Model):
    """Security-relevant actions, visible to the account owner."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="audit_events")
    at = models.DateTimeField(auto_now_add=True)
    action = models.CharField(max_length=40)
    detail = models.CharField(max_length=300, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-at"]


def audit(request, action: str, detail: str = "", user=None):
    user = user or request.user
    AuditEvent.objects.create(owner=user, action=action, detail=detail[:300], ip=client_ip(request))


def client_ip(request) -> str | None:
    if settings.SECURE_PROXY_SSL_HEADER:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def profile_for(user) -> Profile:
    profile, _ = Profile.objects.get_or_create(owner=user)
    return profile
