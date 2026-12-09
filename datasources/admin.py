from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import DataProvider, DataSource


class DataSourceInline(admin.TabularInline):
    model = DataSource
    fields = ("code", "name", "category", "status", "legal_basis")
    show_change_link = True
    extra = 0


@admin.register(DataProvider)
class DataProviderAdmin(SimpleHistoryAdmin):
    list_display = ("name", "contract_reference", "contract_end", "expiring")
    search_fields = ("name", "contract_reference")
    inlines = [DataSourceInline]

    @admin.display(boolean=True, description="Expiring soon")
    def expiring(self, obj):
        return obj.contract_expiring_soon


@admin.register(DataSource)
class DataSourceAdmin(SimpleHistoryAdmin):
    list_display = ("code", "name", "provider", "category", "status", "classification", "legal_basis", "owner")
    list_filter = ("status", "category", "classification", "legal_basis", "provider")
    search_fields = ("code", "name", "description")
    autocomplete_fields = ("provider", "owner")
    fieldsets = (
        (None, {"fields": ("code", "name", "provider", "category", "status", "owner", "description")}),
        ("Data protection (UU PDP)", {"fields": ("classification", "legal_basis", "consent_scope", "retention_period")}),
        ("Delivery & commercials", {"fields": ("delivery_method", "refresh_frequency", "sla", "cost_per_call_idr")}),
        ("Notes", {"fields": ("notes",)}),
    )
