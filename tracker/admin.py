from django.contrib import admin

from .models import AuditEvent, Expense, Item, Listing, Lot, Profile, Sale


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ("name", "style_code", "size", "status", "owner", "bought_on")
    list_filter = ("status",)
    search_fields = ("name", "style_code", "upc")


admin.site.register([Profile, Lot, Listing, Sale, Expense])


@admin.register(AuditEvent)
class AuditAdmin(admin.ModelAdmin):
    list_display = ("at", "owner", "action", "detail", "ip")
    readonly_fields = ("at", "owner", "action", "detail", "ip")
