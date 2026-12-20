from django.urls import path

from . import views

app_name = "tracker"
urlpatterns = [
    path("", views.home, name="home"),
    path("fees/", views.calculator, name="calculator"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("pairs/", views.item_list, name="items"),
    path("pairs/new/", views.item_new, name="item_new"),
    path("pairs/<int:pk>/", views.item_detail, name="item"),
    path("pairs/<int:pk>/edit/", views.item_edit, name="item_edit"),
    path("pairs/<int:pk>/delete/", views.item_delete, name="item_delete"),
    path("pairs/<int:pk>/file/<str:kind>/", views.item_file, name="item_file"),
    path("pairs/<int:pk>/list/", views.listing_add, name="listing_add"),
    path("pairs/<int:pk>/sell/", views.sell, name="sell"),
    path("listings/<int:pk>/end/", views.listing_end, name="listing_end"),
    path("sales/", views.sale_list, name="sales"),
    path("sales/preview/", views.sale_preview, name="sale_preview"),
    path("sales/<int:pk>/", views.sale_edit, name="sale_edit"),
    path("sales/<int:pk>/delete/", views.sale_delete, name="sale_delete"),
    path("lots/", views.lot_list, name="lots"),
    path("lots/new/", views.lot_new, name="lot_new"),
    path("lots/<int:pk>/", views.lot_detail, name="lot"),
    path("lots/<int:pk>/split/", views.lot_split, name="lot_split"),
    path("expenses/", views.expense_list, name="expenses"),
    path("expenses/<int:pk>/delete/", views.expense_delete, name="expense_delete"),
    path("expenses/<int:pk>/receipt/", views.expense_file, name="expense_file"),
    path("taxes/", views.tax_report, name="taxes"),
    path("taxes/<int:year>/", views.tax_report, name="taxes_year"),
    path("import/", views.import_csv, name="import"),
    path("import/template/<str:kind>.csv", views.import_template, name="import_template"),
    path("export/", views.export, name="export"),
    path("export/<str:what>/", views.export, name="export_what"),
    path("scan/", views.scan, name="scan"),
    path("settings/", views.settings_view, name="settings"),
]
