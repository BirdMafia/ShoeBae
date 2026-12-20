from django import forms

from . import fees
from .models import Expense, Item, Listing, Lot, Profile, Sale

DATE = forms.DateInput(attrs={"type": "date"})
MONEY_ATTRS = {"inputmode": "decimal", "step": "0.01", "min": "0"}


class MoneyMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field, forms.DecimalField):
                field.widget.attrs.update(MONEY_ATTRS)


class ItemForm(MoneyMixin, forms.ModelForm):
    class Meta:
        model = Item
        fields = ["name", "brand", "style_code", "colorway", "size", "size_system", "size_label", "condition", "box",
                  "upc", "purchase_price", "purchase_tax", "purchase_shipping", "bought_on", "source", "lot",
                  "market_value", "status", "photo", "receipt", "notes"]
        widgets = {"bought_on": DATE, "notes": forms.Textarea(attrs={"rows": 3}),
                   "upc": forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off"})}

    def __init__(self, *args, owner=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["lot"].queryset = Lot.objects.filter(owner=owner)
        self.fields["size"].widget.attrs.update({"step": "0.5", "min": "0", "inputmode": "decimal"})
        self.fields["photo"].widget.attrs["accept"] = "image/*"
        self.fields["receipt"].widget.attrs["accept"] = "image/*,application/pdf"
        if not self.instance.pk:
            self.fields["status"].choices = [c for c in Item.Status.choices if c[0] != Item.Status.SOLD]

    def clean_status(self):
        status = self.cleaned_data["status"]
        has_sale = self.instance.pk and hasattr(self.instance, "sale")
        if status == Item.Status.SOLD and not has_sale:
            raise forms.ValidationError("Use the Sell button to record a sale.")
        if has_sale and status != Item.Status.SOLD:
            raise forms.ValidationError("Delete the sale first to put this pair back in stock.")
        return status

    def save(self, commit=True):
        item = super().save(commit=False)
        if item.purchase_price:
            item.needs_cost = False
        if commit:
            item.save()
        return item


class QuickItemForm(MoneyMixin, forms.ModelForm):
    """The short form used on the phone and when offline."""

    class Meta:
        model = Item
        fields = ["name", "style_code", "size", "size_system", "upc", "purchase_price", "bought_on", "source"]
        widgets = {"bought_on": DATE, "upc": forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off"})}


class LotForm(MoneyMixin, forms.ModelForm):
    pairs = forms.IntegerField(min_value=0, max_value=200, required=False, initial=0,
                               help_text="Add this many placeholder pairs now (you can fill in details later).")

    class Meta:
        model = Lot
        fields = ["name", "bought_on", "source", "total_cost", "notes"]
        widgets = {"bought_on": DATE, "notes": forms.Textarea(attrs={"rows": 2})}


class ListingForm(MoneyMixin, forms.ModelForm):
    class Meta:
        model = Listing
        fields = ["marketplace", "price", "url", "listed_on"]
        widgets = {"listed_on": DATE}


class SaleForm(MoneyMixin, forms.ModelForm):
    class Meta:
        model = Sale
        fields = ["marketplace", "sold_on", "price", "shipping_charged", "tax_collected", "shipping_cost", "other_costs",
                  "fee_override", "order_id", "notes"]
        widgets = {"sold_on": DATE, "notes": forms.Textarea(attrs={"rows": 2})}


class ExpenseForm(MoneyMixin, forms.ModelForm):
    class Meta:
        model = Expense
        fields = ["spent_on", "category", "description", "amount", "miles", "receipt"]
        widgets = {"spent_on": DATE}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["amount"].required = False
        self.fields["amount"].help_text = "Leave blank for mileage; it's worked out from your rate."
        self.fields["receipt"].widget.attrs["accept"] = "image/*,application/pdf"

    def clean(self):
        data = super().clean()
        if data.get("category") == Expense.Category.MILEAGE:
            if not data.get("miles"):
                self.add_error("miles", "Enter the miles driven.")
        elif data.get("amount") in (None, ""):
            self.add_error("amount", "Enter the amount.")
        if data.get("amount") is None:
            data["amount"] = 0
        return data


class ProfileForm(MoneyMixin, forms.ModelForm):
    class Meta:
        model = Profile
        fields = ["default_marketplace", "stockx_level", "goat_tier", "goat_prepaid_label", "goat_cash_out",
                  "grailed_label", "consignment_pct", "mileage_rate"]
        labels = {"stockx_level": "StockX seller level", "goat_tier": "GOAT seller rating",
                  "consignment_pct": "Consignment shop cut (%)"}


class CalculatorForm(forms.Form):
    price = forms.DecimalField(min_value=0, max_value=1_000_000, decimal_places=2, initial=200,
                               widget=forms.NumberInput(attrs=MONEY_ATTRS | {"autofocus": True}))
    shipping = forms.DecimalField(label="Shipping the buyer pays", min_value=0, max_value=10_000, decimal_places=2,
                                  required=False, initial=0, widget=forms.NumberInput(attrs=MONEY_ATTRS))
    cost = forms.DecimalField(label="What you paid (optional)", min_value=0, max_value=1_000_000, decimal_places=2,
                              required=False, widget=forms.NumberInput(attrs=MONEY_ATTRS))
    stockx_level = forms.TypedChoiceField(label="StockX level", coerce=int, initial=1,
                                          choices=[(k, f"Level {k}") for k in fees.STOCKX_LEVELS])


class ImportForm(forms.Form):
    kind = forms.ChoiceField(choices=[("sales", "Sales / payouts"), ("inventory", "Inventory")], widget=forms.RadioSelect,
                             initial="sales")
    marketplace = forms.ChoiceField(label="Marketplace (if the file doesn't say)", choices=fees.MARKETPLACE_CHOICES)
    file = forms.FileField(widget=forms.ClearableFileInput(attrs={"accept": ".csv,text/csv"}))

    def clean_file(self):
        f = self.cleaned_data["file"]
        if f.size > 5 * 1024 * 1024:
            raise forms.ValidationError("CSV files are limited to 5 MB.")
        return f
