import calendar
import datetime

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone
from simple_history.models import HistoricalRecords

from core.models import Department, TimeStampedModel
from core.roles import APPROVER, has_role
from datasources.models import DataSource
from registry.models import ModelVersion


def add_months(day, months):
    month = day.month - 1 + months
    year = day.year + month // 12
    month = month % 12 + 1
    return datetime.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


# ---------------------------------------------------------------------------
# Method settings
# ---------------------------------------------------------------------------
class Methodology(TimeStampedModel):
    """A version of the risk assessment method. Each assessment records the one it used."""

    name = models.CharField(max_length=200, unique=True)
    effective_from = models.DateField(default=timezone.localdate)
    is_active = models.BooleanField(default=False, help_text="New assessments use the active method.")
    notes = models.TextField(blank=True)
    history = HistoricalRecords()

    class Meta:
        verbose_name_plural = "methodologies"
        ordering = ["-effective_from"]

    def __str__(self):
        return self.name

    @classmethod
    def active(cls):
        return cls.objects.filter(is_active=True).first()

    def save(self, *args, **kwargs):
        with transaction.atomic():
            if self.is_active:
                Methodology.objects.exclude(pk=self.pk).update(is_active=False)
            super().save(*args, **kwargs)

    def rating_for(self, likelihood, impact):
        cell = self.cells.select_related("rating").filter(likelihood=likelihood, impact=impact).first()
        return cell.rating if cell else None


class LikelihoodLevel(models.Model):
    methodology = models.ForeignKey(Methodology, on_delete=models.CASCADE, related_name="likelihood_levels")
    value = models.PositiveSmallIntegerField()
    label = models.CharField(max_length=80)
    criteria = models.TextField()

    class Meta:
        ordering = ["methodology", "value"]
        constraints = [models.UniqueConstraint(fields=["methodology", "value"], name="unique_likelihood")]

    def __str__(self):
        return f"{self.value} – {self.label}"


class ImpactLevel(models.Model):
    methodology = models.ForeignKey(Methodology, on_delete=models.CASCADE, related_name="impact_levels")
    value = models.PositiveSmallIntegerField()
    label = models.CharField(max_length=80)
    reputation = models.TextField()
    operational = models.TextField()
    financial = models.TextField()
    legal = models.TextField()

    class Meta:
        ordering = ["methodology", "value"]
        constraints = [models.UniqueConstraint(fields=["methodology", "value"], name="unique_impact")]

    def __str__(self):
        return f"{self.value} – {self.label}"


class RatingLevel(models.Model):
    class Acceptance(models.TextChoices):
        ACCEPT = "ACCEPT", "Accept (Terima)"
        CONTROL = "CONTROL", "Control / mitigate (Kontrol)"

    methodology = models.ForeignKey(Methodology, on_delete=models.CASCADE, related_name="ratings")
    code = models.CharField(max_length=20)
    label = models.CharField(max_length=60)
    rank = models.PositiveSmallIntegerField(help_text="1 = lowest.")
    acceptance = models.CharField(max_length=10, choices=Acceptance.choices)
    priority = models.CharField(max_length=40, blank=True)
    treatment_months = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Treatment deadline in months after assessment; empty = none.",
    )
    colour = models.CharField(max_length=7, default="#999999")

    class Meta:
        ordering = ["methodology", "rank"]
        constraints = [models.UniqueConstraint(fields=["methodology", "code"], name="unique_rating_code")]

    def __str__(self):
        return self.label


class RatingMatrixCell(models.Model):
    methodology = models.ForeignKey(Methodology, on_delete=models.CASCADE, related_name="cells")
    likelihood = models.PositiveSmallIntegerField()
    impact = models.PositiveSmallIntegerField()
    rating = models.ForeignKey(RatingLevel, on_delete=models.PROTECT)

    class Meta:
        ordering = ["methodology", "-likelihood", "impact"]
        constraints = [
            models.UniqueConstraint(fields=["methodology", "likelihood", "impact"], name="unique_cell"),
        ]

    def __str__(self):
        return f"L{self.likelihood} × I{self.impact} = {self.rating}"


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------
class ProcessArea(models.Model):
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Asset(TimeStampedModel):
    class AssetType(models.TextChoices):
        APPLICATION = "APPLICATION", "Application"
        INFORMATION = "INFORMATION", "Information / data"
        SERVER = "SERVER", "Server / infrastructure"
        NETWORK = "NETWORK", "Network"
        ENDPOINT = "ENDPOINT", "Endpoint device"
        FACILITY = "FACILITY", "Facility"
        PEOPLE = "PEOPLE", "People"
        SERVICE = "SERVICE", "External service"
        OTHER = "OTHER", "Other"

    name = models.CharField(max_length=200, unique=True)
    asset_type = models.CharField(max_length=20, choices=AssetType.choices, default=AssetType.OTHER)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="owned_assets",
    )
    description = models.TextField(blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Control(TimeStampedModel):
    """An ISO 27001:2022 Annex A control, or an internal control. Doubles as the Statement of Applicability."""

    class Theme(models.TextChoices):
        ORGANIZATIONAL = "ORGANIZATIONAL", "Organizational"
        PEOPLE = "PEOPLE", "People"
        PHYSICAL = "PHYSICAL", "Physical"
        TECHNOLOGICAL = "TECHNOLOGICAL", "Technological"
        INTERNAL = "INTERNAL", "Internal (non-Annex A)"

    class Implementation(models.TextChoices):
        NOT_STARTED = "NOT_STARTED", "Not implemented"
        PARTIAL = "PARTIAL", "Partially implemented"
        IMPLEMENTED = "IMPLEMENTED", "Implemented"

    code = models.CharField(max_length=20, unique=True, help_text="Annex A number, e.g. 5.15, or INT-xx.")
    title = models.CharField(max_length=200)
    theme = models.CharField(max_length=20, choices=Theme.choices)
    is_annex_a = models.BooleanField(default=False, editable=False)
    applicable = models.BooleanField(default=True)
    justification = models.TextField(
        blank=True, help_text="Why the control is included or excluded (Statement of Applicability).",
    )
    implementation = models.CharField(
        max_length=20, choices=Implementation.choices, default=Implementation.NOT_STARTED,
    )
    implementation_notes = models.TextField(blank=True, help_text="How it is implemented; where the evidence is.")
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="owned_controls",
    )
    history = HistoricalRecords()

    class Meta:
        ordering = ["theme", "code"]

    def __str__(self):
        return f"{self.code} {self.title}"

    def sort_key(self):
        try:
            return tuple(int(p) for p in self.code.split("."))
        except ValueError:
            return (99, self.code)

    def clean(self):
        if not self.applicable and not self.justification:
            raise ValidationError({"justification": "Excluding a control needs a justification."})


# ---------------------------------------------------------------------------
# Risks
# ---------------------------------------------------------------------------
class Risk(TimeStampedModel):
    class RiskType(models.TextChoices):
        INFOSEC = "INFOSEC", "Information security"
        MODEL = "MODEL", "Model risk"
        DATA_THIRD_PARTY = "DATA_THIRD_PARTY", "Data / third party"
        DATA_PROTECTION = "DATA_PROTECTION", "Data protection (UU PDP)"
        COMPLIANCE = "COMPLIANCE", "Compliance / regulatory"
        OPERATIONAL = "OPERATIONAL", "Operational"

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        IN_TREATMENT = "IN_TREATMENT", "In treatment"
        ACCEPTED = "ACCEPTED", "Accepted"
        CLOSED = "CLOSED", "Closed"

    code = models.CharField(max_length=20, unique=True, editable=False)
    title = models.CharField(max_length=300)
    risk_type = models.CharField(max_length=20, choices=RiskType.choices, default=RiskType.INFOSEC)
    process_area = models.ForeignKey(ProcessArea, null=True, blank=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)

    threat = models.TextField("Threat (risk event)", blank=True)
    vulnerability = models.TextField("Vulnerability (cause)", blank=True)
    consequence = models.TextField("Impact description", blank=True)

    affects_confidentiality = models.BooleanField("Confidentiality", default=False)
    affects_integrity = models.BooleanField("Integrity", default=False)
    affects_availability = models.BooleanField("Availability", default=False)

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="owned_risks",
    )
    owner_department = models.ForeignKey(
        Department, null=True, blank=True, on_delete=models.PROTECT, related_name="owned_risks",
    )
    affected_departments = models.ManyToManyField(Department, blank=True, related_name="affected_by_risks")
    assets = models.ManyToManyField(Asset, blank=True, related_name="risks")
    model_versions = models.ManyToManyField(ModelVersion, blank=True, related_name="risks")
    data_sources = models.ManyToManyField(DataSource, blank=True, related_name="risks")
    controls = models.ManyToManyField(Control, through="RiskControl", blank=True, related_name="risks")
    existing_controls_text = models.TextField(
        "Existing controls (description)", blank=True,
        help_text="Free-text description; link Annex A controls below.",
    )
    next_review_date = models.DateField(null=True, blank=True)
    legacy_notes = models.TextField(blank=True)
    history = HistoricalRecords(m2m_fields=[affected_departments, assets, model_versions, data_sources])

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.title}"

    def save(self, *args, **kwargs):
        if not self.code:
            with transaction.atomic():
                last = Risk.objects.select_for_update().order_by("-id").values_list("code", flat=True).first()
                number = int(last.split("-")[1]) + 1 if last else 1
                self.code = f"R-{number:04d}"
                return super().save(*args, **kwargs)
        return super().save(*args, **kwargs)

    @property
    def cia(self):
        return "".join(
            letter for letter, flag in (
                ("C", self.affects_confidentiality),
                ("I", self.affects_integrity),
                ("A", self.affects_availability),
            ) if flag
        ) or "–"

    def latest_assessment(self, kind=None):
        kind = kind or RiskAssessment.Kind.CURRENT
        return self.assessments.filter(kind=kind).order_by("-assessed_on", "-id").first()


class RiskControl(models.Model):
    class Status(models.TextChoices):
        EXISTING = "EXISTING", "Existing"
        PLANNED = "PLANNED", "Planned"

    risk = models.ForeignKey(Risk, on_delete=models.CASCADE)
    control = models.ForeignKey(Control, on_delete=models.PROTECT)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.EXISTING)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["risk", "control"], name="unique_risk_control")]

    def __str__(self):
        return f"{self.risk.code} ↔ {self.control.code}"


class RiskAssessment(TimeStampedModel):
    """One dated assessment. Re-assessing adds a row; old rows are kept."""

    class Kind(models.TextChoices):
        CURRENT = "CURRENT", "Current (with existing controls)"
        TARGET = "TARGET", "Target (after planned treatment)"

    risk = models.ForeignKey(Risk, on_delete=models.PROTECT, related_name="assessments")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CURRENT)
    methodology = models.ForeignKey(Methodology, on_delete=models.PROTECT, null=True, blank=True)
    assessed_on = models.DateField(default=timezone.localdate)
    assessor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="risk_assessments",
    )
    likelihood = models.PositiveSmallIntegerField()
    impact_reputation = models.PositiveSmallIntegerField("Impact: reputation", null=True, blank=True)
    impact_operational = models.PositiveSmallIntegerField("Impact: operational", null=True, blank=True)
    impact_financial = models.PositiveSmallIntegerField("Impact: financial", null=True, blank=True)
    impact_legal = models.PositiveSmallIntegerField("Impact: legal", null=True, blank=True)
    impact = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Calculated as the highest of the four dimensions. Entered directly only for imported data.",
    )
    score = models.PositiveSmallIntegerField(editable=False, null=True)
    rating = models.ForeignKey(RatingLevel, on_delete=models.PROTECT, editable=False, null=True)
    rationale = models.TextField(blank=True, help_text="Why these values were chosen.")
    history = HistoricalRecords()

    class Meta:
        ordering = ["risk", "-assessed_on", "-id"]

    def __str__(self):
        return f"{self.risk.code} {self.get_kind_display()} {self.assessed_on}: {self.rating}"

    IMPACT_FIELDS = ("impact_reputation", "impact_operational", "impact_financial", "impact_legal")

    def clean(self):
        if not self.methodology_id:
            self.methodology = Methodology.active()
        if self.methodology is None:
            raise ValidationError("No active risk methodology. Run `manage.py bootstrap`.")
        allowed_l = set(self.methodology.likelihood_levels.values_list("value", flat=True))
        allowed_i = set(self.methodology.impact_levels.values_list("value", flat=True))
        errors = {}
        if self.likelihood not in allowed_l:
            errors["likelihood"] = f"Choose one of {sorted(allowed_l)}."
        dims = [getattr(self, f) for f in self.IMPACT_FIELDS]
        for field, value in zip(self.IMPACT_FIELDS, dims):
            if value is not None and value not in allowed_i:
                errors[field] = f"Choose one of {sorted(allowed_i)}."
        if all(v is None for v in dims) and self.impact is None:
            errors["impact_reputation"] = "Score at least one impact dimension."
        if self.impact is not None and all(v is None for v in dims) and self.impact not in allowed_i:
            errors["impact"] = f"Choose one of {sorted(allowed_i)}."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.methodology_id:
            self.methodology = Methodology.active()
        dims = [v for v in (getattr(self, f) for f in self.IMPACT_FIELDS) if v is not None]
        if dims:
            self.impact = max(dims)
        self.score = self.likelihood * self.impact
        self.rating = self.methodology.rating_for(self.likelihood, self.impact)
        super().save(*args, **kwargs)

    @property
    def treatment_due_date(self):
        if self.rating is None or self.rating.treatment_months is None:
            return None
        return add_months(self.assessed_on, self.rating.treatment_months)


class TreatmentAction(TimeStampedModel):
    class Status(models.TextChoices):
        PLANNED = "PLANNED", "Planned"
        IN_PROGRESS = "IN_PROGRESS", "In progress"
        DONE = "DONE", "Done"
        CANCELLED = "CANCELLED", "Cancelled"

    risk = models.ForeignKey(Risk, on_delete=models.PROTECT, related_name="treatments")
    description = models.TextField("Additional control / action")
    control = models.ForeignKey(
        Control, null=True, blank=True, on_delete=models.PROTECT, help_text="Annex A control this implements.",
    )
    responsible = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="risk_treatments",
    )
    responsible_department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT)
    due_date = models.DateField(
        null=True, blank=True, help_text="Leave empty to use the deadline set by the risk rating.",
    )
    resources_needed = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PLANNED)
    completed_on = models.DateField(null=True, blank=True)
    evidence = models.FileField(upload_to="treatment-evidence/%Y/", blank=True)
    legacy_target = models.CharField(max_length=200, blank=True, help_text="Target text from the old spreadsheet.")
    history = HistoricalRecords()

    class Meta:
        ordering = ["due_date", "risk"]

    def __str__(self):
        return f"{self.risk.code}: {self.description[:60]}"

    def clean(self):
        if self.status == self.Status.DONE and not self.completed_on:
            raise ValidationError({"completed_on": "Give the completion date."})

    def save(self, *args, **kwargs):
        if self.due_date is None and self.risk_id:
            current = self.risk.latest_assessment()
            if current:
                self.due_date = current.treatment_due_date
        super().save(*args, **kwargs)

    @property
    def overdue(self):
        return (
            self.status in (self.Status.PLANNED, self.Status.IN_PROGRESS)
            and self.due_date is not None
            and self.due_date < timezone.localdate()
        )


class RiskAcceptance(TimeStampedModel):
    """A recorded decision to accept a risk. Risks rated above the acceptance criteria need an Approver."""

    risk = models.ForeignKey(Risk, on_delete=models.PROTECT, related_name="acceptances")
    assessment = models.ForeignKey(RiskAssessment, on_delete=models.PROTECT, related_name="acceptances")
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="risk_acceptances")
    decided_on = models.DateField(default=timezone.localdate)
    rationale = models.TextField()
    valid_until = models.DateField(help_text="Acceptance must be reviewed by this date.")
    history = HistoricalRecords()

    class Meta:
        ordering = ["-decided_on"]

    def __str__(self):
        return f"{self.risk.code} accepted {self.decided_on}"

    @property
    def outside_criteria(self):
        rating = self.assessment.rating
        return rating is not None and rating.acceptance == RatingLevel.Acceptance.CONTROL

    def clean(self):
        if not (self.assessment_id and self.decided_by_id and self.risk_id):
            return
        if self.assessment.risk_id != self.risk_id:
            raise ValidationError({"assessment": "Choose an assessment of this risk."})
        if self.outside_criteria and not (self.decided_by.is_superuser or has_role(self.decided_by, APPROVER)):
            raise ValidationError(
                f"This risk is rated {self.assessment.rating}, above the acceptance criteria. "
                "Only an Approver can accept it."
            )
        if self.valid_until and self.valid_until <= self.decided_on:
            raise ValidationError({"valid_until": "Must be after the decision date."})
