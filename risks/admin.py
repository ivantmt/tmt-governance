from django.contrib import admin
from django.utils.html import format_html
from simple_history.admin import SimpleHistoryAdmin

from .exports import risk_register_xlsx, soa_xlsx
from .forms import AssessmentForm
from .models import (
    Asset,
    Control,
    ImpactLevel,
    LikelihoodLevel,
    Methodology,
    ProcessArea,
    RatingLevel,
    RatingMatrixCell,
    Risk,
    RiskAcceptance,
    RiskAssessment,
    RiskControl,
    TreatmentAction,
)


def rating_badge(rating):
    if rating is None:
        return "–"
    return format_html(
        '<span style="background:{};color:#fff;padding:2px 8px;border-radius:10px;white-space:nowrap">{}</span>',
        rating.colour, rating.label,
    )


def with_current_user(formset_class, request, attr):
    """Fill `attr` (assessor, decided_by) with the signed-in user on new inline rows, before validation."""

    class Formset(formset_class):
        def _construct_form(self, i, **kwargs):
            form = super()._construct_form(i, **kwargs)
            if form.instance.pk is None:
                setattr(form.instance, attr, request.user)
            return form

    return Formset


# ---- method settings ------------------------------------------------------
class LikelihoodInline(admin.TabularInline):
    model = LikelihoodLevel
    extra = 0


class ImpactInline(admin.StackedInline):
    model = ImpactLevel
    extra = 0


class RatingInline(admin.TabularInline):
    model = RatingLevel
    extra = 0


class CellInline(admin.TabularInline):
    model = RatingMatrixCell
    extra = 0


@admin.register(Methodology)
class MethodologyAdmin(SimpleHistoryAdmin):
    list_display = ("name", "effective_from", "is_active")
    inlines = [LikelihoodInline, ImpactInline, RatingInline, CellInline]


@admin.register(ProcessArea)
class ProcessAreaAdmin(admin.ModelAdmin):
    list_display = ("code", "name")
    search_fields = ("code", "name")


@admin.register(Asset)
class AssetAdmin(SimpleHistoryAdmin):
    list_display = ("name", "asset_type", "owner")
    list_filter = ("asset_type",)
    search_fields = ("name", "description")
    autocomplete_fields = ("owner",)


@admin.register(Control)
class ControlAdmin(SimpleHistoryAdmin):
    list_display = ("code", "title", "theme", "applicable", "implementation", "owner", "risk_count")
    list_filter = ("theme", "applicable", "implementation", "is_annex_a")
    list_editable = ("applicable", "implementation")
    search_fields = ("code", "title", "justification", "implementation_notes")
    autocomplete_fields = ("owner",)
    actions = ["export_soa"]
    readonly_fields = ("is_annex_a",)

    @admin.display(description="Risks")
    def risk_count(self, obj):
        return obj.risks.count()

    @admin.action(description="Export Statement of Applicability (Excel)")
    def export_soa(self, request, queryset):
        return soa_xlsx(queryset.prefetch_related("risks").select_related("owner"))


# ---- risks ------------------------------------------------------------------
class RiskControlInline(admin.TabularInline):
    model = RiskControl
    autocomplete_fields = ("control",)
    extra = 0
    verbose_name_plural = "Annex A / internal controls"


class AssessmentHistoryInline(admin.TabularInline):
    model = RiskAssessment
    fields = ("kind", "assessed_on", "likelihood", "impact", "score", "badge", "due", "assessor", "methodology")
    readonly_fields = fields
    extra = 0
    can_delete = False
    verbose_name_plural = "Assessment history"

    def has_add_permission(self, request, obj=None):
        return False

    @admin.display(description="Rating")
    def badge(self, obj):
        return rating_badge(obj.rating)

    @admin.display(description="Treatment due")
    def due(self, obj):
        return obj.treatment_due_date or "–"


class NewAssessmentInline(admin.StackedInline):
    model = RiskAssessment
    form = AssessmentForm
    extra = 0
    verbose_name = "new assessment"
    verbose_name_plural = "Add an assessment"

    def get_queryset(self, request):
        return super().get_queryset(request).none()

    def get_formset(self, request, obj=None, **kwargs):
        return with_current_user(super().get_formset(request, obj, **kwargs), request, "assessor")


class TreatmentInline(admin.StackedInline):
    model = TreatmentAction
    fields = (
        ("description", "control"),
        ("responsible", "responsible_department"),
        ("due_date", "status", "completed_on"),
        ("resources_needed", "evidence"),
        "legacy_target",
    )
    autocomplete_fields = ("control", "responsible")
    extra = 0


class AcceptanceHistoryInline(admin.TabularInline):
    model = RiskAcceptance
    fields = ("decided_on", "decided_by", "assessment", "rationale", "valid_until")
    readonly_fields = fields
    extra = 0
    can_delete = False
    verbose_name_plural = "Acceptance decisions"

    def has_add_permission(self, request, obj=None):
        return False


class NewAcceptanceInline(admin.StackedInline):
    model = RiskAcceptance
    fields = ("assessment", "decided_on", "rationale", "valid_until")
    extra = 0
    verbose_name = "acceptance decision"
    verbose_name_plural = "Record an acceptance decision"

    def get_queryset(self, request):
        return super().get_queryset(request).none()

    def get_formset(self, request, obj=None, **kwargs):
        return with_current_user(super().get_formset(request, obj, **kwargs), request, "decided_by")

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "assessment":
            risk_id = request.resolver_match.kwargs.get("object_id")
            kwargs["queryset"] = RiskAssessment.objects.filter(risk_id=risk_id)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class RatingFilter(admin.SimpleListFilter):
    title = "current rating"
    parameter_name = "rating"

    def lookups(self, request, model_admin):
        method = Methodology.active()
        return [(r.code, r.label) for r in method.ratings.all()] if method else []

    def queryset(self, request, queryset):
        if not self.value():
            return queryset
        ids = [r.pk for r in queryset if (a := r.latest_assessment()) and a.rating and a.rating.code == self.value()]
        return queryset.filter(pk__in=ids)


@admin.register(Risk)
class RiskAdmin(SimpleHistoryAdmin):
    list_display = ("code", "title", "risk_type", "process_area", "status", "cia", "owner", "current_rating", "open_actions")
    list_filter = ("status", "risk_type", "process_area", RatingFilter)
    search_fields = ("code", "title", "threat", "vulnerability", "consequence")
    autocomplete_fields = ("owner", "owner_department", "process_area")
    filter_horizontal = ("affected_departments", "assets", "model_versions", "data_sources")
    readonly_fields = ("code",)
    actions = ["export_register"]
    inlines = [
        RiskControlInline, AssessmentHistoryInline, NewAssessmentInline,
        TreatmentInline, AcceptanceHistoryInline, NewAcceptanceInline,
    ]
    fieldsets = (
        (None, {"fields": ("code", "title", "risk_type", "process_area", "status")}),
        ("Identification", {"fields": (
            "threat", "vulnerability", "consequence",
            ("affects_confidentiality", "affects_integrity", "affects_availability"),
        )}),
        ("Ownership", {"fields": ("owner", "owner_department", "affected_departments")}),
        ("Linked items", {"fields": ("assets", "model_versions", "data_sources"), "classes": ("collapse",)}),
        ("Controls & review", {"fields": ("existing_controls_text", "next_review_date")}),
        ("Legacy", {"fields": ("legacy_notes",), "classes": ("collapse",)}),
    )

    @admin.display(description="Rating")
    def current_rating(self, obj):
        a = obj.latest_assessment()
        return rating_badge(a.rating if a else None)

    @admin.display(description="Open actions")
    def open_actions(self, obj):
        return obj.treatments.filter(status__in=["PLANNED", "IN_PROGRESS"]).count()

    @admin.action(description="Export risk register (Excel)")
    def export_register(self, request, queryset):
        return risk_register_xlsx(
            queryset.select_related("owner", "owner_department", "process_area").prefetch_related("controls")
        )


@admin.register(TreatmentAction)
class TreatmentActionAdmin(SimpleHistoryAdmin):
    list_display = ("risk", "short", "responsible", "responsible_department", "due_date", "status", "is_overdue")
    list_filter = ("status", "responsible_department")
    search_fields = ("risk__code", "description")
    autocomplete_fields = ("risk", "control", "responsible")

    @admin.display(description="Action")
    def short(self, obj):
        return obj.description[:80]

    @admin.display(boolean=True, description="Overdue")
    def is_overdue(self, obj):
        return obj.overdue
