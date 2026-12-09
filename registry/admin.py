from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import path, reverse
from django.utils.html import format_html, format_html_join
from simple_history.admin import SimpleHistoryAdmin

from core.roles import APPROVER, has_role

from .models import (
    ApprovalStage,
    Client,
    DatasetSnapshot,
    Deployment,
    Document,
    Model,
    ModelApproval,
    ModelVersion,
    PerformanceMetric,
)

# Moves that only an Approver may make. Submitting and sending back are open
# to anyone who can edit versions.
APPROVER_ONLY = {
    ModelVersion.Status.APPROVED,
    ModelVersion.Status.REJECTED,
    ModelVersion.Status.PRODUCTION,
    ModelVersion.Status.SUSPENDED,
    ModelVersion.Status.RETIRED,
}


def may_transition(user, new_status):
    return user.is_superuser or new_status not in APPROVER_ONLY or has_role(user, APPROVER)


@admin.register(Client)
class ClientAdmin(SimpleHistoryAdmin):
    list_display = ("code", "name", "is_active")
    search_fields = ("code", "name")
    list_filter = ("is_active",)


class VersionInline(admin.TabularInline):
    model = ModelVersion
    fields = ("version", "status", "algorithm", "developer", "production_date", "next_review_date")
    readonly_fields = fields
    show_change_link = True
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Model)
class ModelAdmin(SimpleHistoryAdmin):
    list_display = ("code", "name", "risk_tier", "business_owner", "live_versions")
    list_filter = ("risk_tier",)
    search_fields = ("code", "name", "purpose", "legacy_id")
    autocomplete_fields = ("business_owner",)
    inlines = [VersionInline]

    @admin.display(description="In production")
    def live_versions(self, obj):
        return ", ".join(v.version for v in obj.production_versions) or "–"


@admin.register(DatasetSnapshot)
class DatasetSnapshotAdmin(SimpleHistoryAdmin):
    list_display = ("name", "observation_start", "observation_end", "row_count", "bad_rate")
    search_fields = ("name", "description")
    filter_horizontal = ("data_sources",)


class ApprovalInline(admin.TabularInline):
    model = ModelApproval
    fields = ("stage", "decision", "approver", "decided_on", "conditions", "superseded", "imported")
    readonly_fields = fields
    extra = 0
    can_delete = False
    verbose_name_plural = "Approvals (record new decisions with the button above)"

    def has_add_permission(self, request, obj=None):
        return False


class MetricInline(admin.TabularInline):
    model = PerformanceMetric
    fields = ("stage", "metric", "metric_name", "segment", "value", "threshold", "measured_on")
    extra = 0


class DocumentInline(admin.TabularInline):
    model = Document
    fields = ("doc_type", "title", "file", "link", "uploaded_by")
    readonly_fields = ("uploaded_by",)
    extra = 0


class DeploymentInline(admin.TabularInline):
    model = Deployment
    fields = ("client", "role", "traffic_share", "start_date", "end_date")
    autocomplete_fields = ("client",)
    extra = 0


@admin.register(ModelVersion)
class ModelVersionAdmin(SimpleHistoryAdmin):
    change_form_template = "admin/registry/modelversion/change_form.html"
    list_display = ("__str__", "status", "algorithm", "developer", "production_date", "next_review_date", "gap_count")
    list_filter = ("status", "algorithm", "model__risk_tier", "model")
    search_fields = ("model__code", "model__name", "version", "target_definition")
    autocomplete_fields = ("model", "developer", "dataset_snapshot")
    filter_horizontal = ("data_sources",)
    readonly_fields = ("status", "gaps_display")
    inlines = [ApprovalInline, MetricInline, DocumentInline, DeploymentInline]
    fieldsets = (
        (None, {"fields": ("model", "version", "status", "gaps_display")}),
        ("Development", {"fields": (
            "developer", "development_start_date", "algorithm", "target_definition",
            "dataset_snapshot", "data_sources", "feature_list", "explainability_method", "known_limitations",
        )}),
        ("Artifact", {"fields": ("artifact_uri", "artifact_sha256")}),
        ("Lifecycle", {"fields": (
            "production_date", "next_review_date", "retirement_date", "retirement_reason",
        )}),
        ("Legacy", {"fields": ("legacy_notes",), "classes": ("collapse",)}),
    )

    @admin.display(description="Gaps")
    def gap_count(self, obj):
        n = len(obj.gaps())
        return format_html('<span style="color:{}">{}</span>', "#b42318" if n else "#067647", n)

    @admin.display(description="Missing information")
    def gaps_display(self, obj):
        if not obj.pk:
            return "–"
        gaps = obj.gaps()
        if not gaps:
            return "Complete"
        return format_html("<ul style='margin:0'>{}</ul>", format_html_join("", "<li>{}</li>", ((g,) for g in gaps)))

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for obj in instances:
            if isinstance(obj, Document) and not obj.uploaded_by_id:
                obj.uploaded_by = request.user
            obj.save()
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()

    # ---- status buttons ----------------------------------------------
    def get_urls(self):
        custom = [
            path(
                "<int:pk>/transition/<str:status>/",
                self.admin_site.admin_view(self.transition_view),
                name="registry_modelversion_transition",
            ),
        ]
        return custom + super().get_urls()

    def transition_view(self, request, pk, status):
        if request.method != "POST":
            raise PermissionDenied
        version = get_object_or_404(ModelVersion, pk=pk)
        if not self.has_change_permission(request, version) or not may_transition(request.user, status):
            raise PermissionDenied
        if status not in ModelVersion.Status.values:
            raise PermissionDenied
        try:
            version.transition_to(status, user=request.user)
        except ValidationError as exc:
            for msg in exc.messages:
                messages.error(request, msg)
        else:
            messages.success(request, f"{version} is now {version.get_status_display()}.")
        return redirect(reverse("admin:registry_modelversion_change", args=[pk]))

    def change_view(self, request, object_id, form_url="", extra_context=None):
        extra_context = extra_context or {}
        version = self.get_object(request, object_id)
        if version is not None:
            buttons = []
            for status in sorted(version.TRANSITIONS[ModelVersion.Status(version.status)]):
                if may_transition(request.user, status):
                    buttons.append({
                        "status": status,
                        "label": ModelVersion.Status(status).label,
                        "blockers": version.check_transition(status),
                    })
            extra_context["transitions"] = buttons
            extra_context["approval_add_url"] = (
                reverse("admin:registry_modelapproval_add") + f"?version={version.pk}"
            )
            extra_context["can_record_decision"] = version.status == ModelVersion.Status.IN_VALIDATION
        return super().change_view(request, object_id, form_url, extra_context)


@admin.register(ApprovalStage)
class ApprovalStageAdmin(SimpleHistoryAdmin):
    list_display = ("order", "name", "required_role", "applies_to_high", "applies_to_medium", "applies_to_low", "is_active")
    list_display_links = ("name",)
    ordering = ("order",)


@admin.register(ModelApproval)
class ModelApprovalAdmin(SimpleHistoryAdmin):
    """Decisions are recorded by the approver, in their own name, and are not edited afterwards."""

    list_display = ("version", "stage", "decision", "approver", "decided_on", "superseded", "imported")
    list_filter = ("decision", "stage", "superseded", "imported")
    search_fields = ("version__model__code", "version__version", "approver__username")
    autocomplete_fields = ("version",)
    fields = ("version", "stage", "decision", "decided_on", "conditions", "comments", "evidence")

    def get_readonly_fields(self, request, obj=None):
        if obj is not None:
            return self.fields + ("approver", "superseded", "imported")
        return ()

    def get_fields(self, request, obj=None):
        if obj is not None:
            return self.fields + ("approver", "superseded", "imported")
        return self.fields

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj, change=change, **kwargs)

        class ApproverForm(form):
            def __init__(self, *args, **kw):
                super().__init__(*args, **kw)
                if self.instance.pk is None:
                    self.instance.approver = request.user

        return ApproverForm

    def has_change_permission(self, request, obj=None):
        if obj is not None:
            return request.user.is_superuser
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def response_add(self, request, obj, post_url_continue=None):
        messages.success(request, f"Decision recorded for {obj.version}.")
        return redirect(reverse("admin:registry_modelversion_change", args=[obj.version_id]))


@admin.register(PerformanceMetric)
class PerformanceMetricAdmin(SimpleHistoryAdmin):
    list_display = ("version", "stage", "metric", "segment", "value", "threshold", "measured_on", "breach")
    list_filter = ("stage", "metric")
    search_fields = ("version__model__code", "segment")

    @admin.display(boolean=True, description="Breach")
    def breach(self, obj):
        return obj.breaches_threshold


@admin.register(Deployment)
class DeploymentAdmin(SimpleHistoryAdmin):
    list_display = ("version", "client", "role", "traffic_share", "start_date", "end_date")
    list_filter = ("role", "client")
    autocomplete_fields = ("version", "client")
