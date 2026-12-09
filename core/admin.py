from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Department

admin.site.site_header = "Trustmetric Governance Hub"
admin.site.site_title = "Governance Hub"
admin.site.index_title = "Registers"
admin.site.site_url = "/"


@admin.register(Department)
class DepartmentAdmin(SimpleHistoryAdmin):
    list_display = ("code", "name")
    search_fields = ("code", "name")
