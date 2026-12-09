import datetime

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from simple_history.models import HistoricalRecords

from core.models import TimeStampedModel
from datasources.models import DataSource


class RiskTier(models.TextChoices):
    HIGH = "HIGH", "High"
    MEDIUM = "MEDIUM", "Medium"
    LOW = "LOW", "Low"


class Client(TimeStampedModel):
    """A lender or other customer that receives scores."""

    code = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=200)
    is_active = models.BooleanField(default=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Model(TimeStampedModel):
    """A long-lived scoring model, e.g. the telco score. Its releases are ModelVersions."""

    code = models.SlugField(
        max_length=60, unique=True,
        help_text="Stable code in capitals, e.g. TMT-TELCO-SCORE.",
        allow_unicode=False,
    )
    name = models.CharField(max_length=200)
    purpose = models.TextField(help_text="What decision the score supports, and for whom.")
    target_product = models.CharField(max_length=200, blank=True, help_text="e.g. cash loan, BNPL, MSME.")
    business_owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="owned_models",
    )
    risk_tier = models.CharField(max_length=10, choices=RiskTier.choices, blank=True)
    legacy_id = models.CharField(
        max_length=40, blank=True, help_text="ID used in the old spreadsheet, kept for reference.",
    )
    history = HistoricalRecords()

    class Meta:
        ordering = ["code"]
        verbose_name = "model"

    def __str__(self):
        return f"{self.code} – {self.name}"

    @property
    def production_versions(self):
        return self.versions.filter(status=ModelVersion.Status.PRODUCTION)


class DatasetSnapshot(TimeStampedModel):
    """The exact data a version was trained on, so it can be rebuilt."""

    name = models.CharField(max_length=200)
    data_sources = models.ManyToManyField(DataSource, blank=True, related_name="snapshots")
    description = models.TextField(blank=True)
    observation_start = models.DateField(null=True, blank=True)
    observation_end = models.DateField(null=True, blank=True)
    performance_window = models.CharField(max_length=120, blank=True, help_text="e.g. 6 months after disbursement.")
    row_count = models.PositiveBigIntegerField(null=True, blank=True)
    bad_rate = models.DecimalField(
        max_digits=6, decimal_places=4, null=True, blank=True, help_text="Share of bads, 0–1.",
    )
    storage_uri = models.CharField(max_length=500, blank=True, help_text="Where the snapshot is stored.")
    sha256 = models.CharField(max_length=64, blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name


class ModelVersion(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        IN_DEVELOPMENT = "IN_DEVELOPMENT", "In development"
        IN_VALIDATION = "IN_VALIDATION", "In validation"
        REJECTED = "REJECTED", "Rejected"
        APPROVED = "APPROVED", "Approved"
        PRODUCTION = "PRODUCTION", "Production"
        SUSPENDED = "SUSPENDED", "Suspended"
        RETIRED = "RETIRED", "Retired"

    class Algorithm(models.TextChoices):
        LOGISTIC_REGRESSION = "LOGREG", "Logistic regression / scorecard"
        XGBOOST = "XGBOOST", "XGBoost"
        LIGHTGBM = "LIGHTGBM", "LightGBM"
        CATBOOST = "CATBOOST", "CatBoost"
        RANDOM_FOREST = "RANDOM_FOREST", "Random forest"
        NEURAL_NETWORK = "NEURAL_NETWORK", "Neural network"
        RULES = "RULES", "Rule-based"
        ENSEMBLE = "ENSEMBLE", "Ensemble"
        OTHER = "OTHER", "Other"

    # Which status may follow which.
    TRANSITIONS = {
        Status.DRAFT: {Status.IN_DEVELOPMENT, Status.IN_VALIDATION},
        Status.IN_DEVELOPMENT: {Status.IN_VALIDATION, Status.DRAFT},
        Status.IN_VALIDATION: {Status.APPROVED, Status.REJECTED, Status.IN_DEVELOPMENT},
        Status.REJECTED: {Status.IN_DEVELOPMENT},
        Status.APPROVED: {Status.PRODUCTION, Status.RETIRED},
        Status.PRODUCTION: {Status.SUSPENDED, Status.RETIRED},
        Status.SUSPENDED: {Status.PRODUCTION, Status.RETIRED},
        Status.RETIRED: set(),
    }

    model = models.ForeignKey(Model, on_delete=models.PROTECT, related_name="versions")
    version = models.CharField(max_length=30, help_text="e.g. v1, v1.1, 2026.03.")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)

    developer = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
        related_name="developed_versions",
    )
    development_start_date = models.DateField(null=True, blank=True)
    algorithm = models.CharField(max_length=20, choices=Algorithm.choices, blank=True)
    target_definition = models.CharField(
        max_length=300, blank=True, help_text="e.g. 90+ days past due within 6 months of disbursement.",
    )
    dataset_snapshot = models.ForeignKey(
        DatasetSnapshot, null=True, blank=True, on_delete=models.PROTECT, related_name="versions",
    )
    data_sources = models.ManyToManyField(DataSource, blank=True, related_name="model_versions")
    feature_list = models.TextField(blank=True, help_text="Features used, one per line, or a link to the list.")
    artifact_uri = models.CharField(max_length=500, blank=True, help_text="Where the trained model file is stored.")
    artifact_sha256 = models.CharField(max_length=64, blank=True, help_text="SHA-256 of the model file.")
    explainability_method = models.CharField(max_length=200, blank=True, help_text="e.g. SHAP reason codes, top 4.")
    known_limitations = models.TextField(blank=True)

    production_date = models.DateField(null=True, blank=True)
    retirement_date = models.DateField(null=True, blank=True)
    retirement_reason = models.TextField(blank=True)
    next_review_date = models.DateField(null=True, blank=True)
    legacy_notes = models.TextField(blank=True, help_text="Values carried over from the old spreadsheet.")
    history = HistoricalRecords(m2m_fields=[data_sources])

    class Meta:
        ordering = ["model__code", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["model", "version"], name="unique_version_per_model"),
        ]

    def __str__(self):
        return f"{self.model.code} {self.version}"

    def clean(self):
        if self.artifact_sha256 and len(self.artifact_sha256) != 64:
            raise ValidationError({"artifact_sha256": "A SHA-256 hash is 64 hexadecimal characters."})
        if self.retirement_date and self.production_date and self.retirement_date < self.production_date:
            raise ValidationError({"retirement_date": "Retirement cannot be before production."})

    # ---- completeness -------------------------------------------------
    COMPLETENESS_FIELDS = [
        ("developer", "Developer"),
        ("development_start_date", "Development start date"),
        ("algorithm", "Algorithm"),
        ("target_definition", "Target definition"),
        ("dataset_snapshot", "Dataset snapshot"),
        ("feature_list", "Feature list"),
        ("artifact_uri", "Model file location"),
        ("artifact_sha256", "Model file hash"),
        ("explainability_method", "Explainability method"),
        ("next_review_date", "Next review date"),
    ]

    def gaps(self):
        """Human-readable list of missing information."""
        missing = [label for field, label in self.COMPLETENESS_FIELDS if not getattr(self, field)]
        if self.pk:
            if not self.data_sources.exists():
                missing.append("Linked data sources")
            if not self.metrics.exists():
                missing.append("Performance metrics")
            if not self.documents.filter(doc_type=Document.DocType.MODEL_CARD).exists():
                missing.append("Model card")
            if self.status in (self.Status.APPROVED, self.Status.PRODUCTION):
                for stage in ApprovalStage.required_for(self.model.risk_tier):
                    if not self.approvals.filter(stage=stage, decision__in=ModelApproval.POSITIVE, superseded=False).exists():
                        missing.append(f"Approval: {stage.name}")
        if not self.model.risk_tier:
            missing.append("Model risk tier")
        return missing

    @property
    def review_overdue(self):
        return (
            self.status == self.Status.PRODUCTION
            and self.next_review_date is not None
            and self.next_review_date < timezone.localdate()
        )

    # ---- workflow -----------------------------------------------------
    def check_transition(self, new_status):
        """Return a list of reasons the move is blocked; empty if allowed."""
        S = self.Status
        if new_status not in self.TRANSITIONS[S(self.status)]:
            return [f"Cannot move from {self.get_status_display()} to {S(new_status).label}."]
        problems = []
        if new_status == S.IN_VALIDATION:
            if not self.developer_id:
                problems.append("Set the developer before submitting for validation.")
            if not self.target_definition:
                problems.append("Set the target definition before submitting for validation.")
        elif new_status == S.APPROVED:
            if not self.model.risk_tier:
                problems.append("Set the model's risk tier first.")
            for stage in ApprovalStage.required_for(self.model.risk_tier):
                if not self.approvals.filter(stage=stage, decision__in=ModelApproval.POSITIVE, superseded=False).exists():
                    problems.append(f"Missing approval: {stage.name}.")
            if self.approvals.filter(decision=ModelApproval.Decision.REJECTED, superseded=False).exists():
                problems.append("A stage rejected this version. Send it back to development.")
        elif new_status == S.PRODUCTION:
            if not self.production_date:
                problems.append("Set the production date.")
            if not self.artifact_sha256:
                problems.append("Record the model file hash so the deployed model can be verified.")
            if not self.next_review_date:
                problems.append("Set the next review date.")
        elif new_status == S.RETIRED:
            if not self.retirement_date:
                problems.append("Set the retirement date.")
            if not self.retirement_reason:
                problems.append("Give a retirement reason.")
        return problems

    def transition_to(self, new_status, user=None):
        problems = self.check_transition(new_status)
        if problems:
            raise ValidationError(problems)
        if new_status == self.Status.IN_DEVELOPMENT and self.status in (
            self.Status.IN_VALIDATION, self.Status.REJECTED,
        ):
            # A new round of validation starts from scratch.
            self.approvals.update(superseded=True)
        self.status = new_status
        if user is not None:
            self._history_user = user
        self.save(update_fields=["status", "updated_at"])


class ApprovalStage(TimeStampedModel):
    """A step in the approval workflow. Configurable without code changes."""

    name = models.CharField(max_length=100, unique=True)
    order = models.PositiveSmallIntegerField(help_text="Stages are completed in ascending order.")
    required_role = models.ForeignKey(
        "auth.Group", on_delete=models.PROTECT,
        help_text="Approvers must belong to this group.",
    )
    applies_to_high = models.BooleanField("High tier", default=True)
    applies_to_medium = models.BooleanField("Medium tier", default=True)
    applies_to_low = models.BooleanField("Low tier", default=True)
    is_active = models.BooleanField(default=True)
    guidance = models.TextField(blank=True, help_text="What the approver should check.")
    history = HistoricalRecords()

    class Meta:
        ordering = ["order"]

    def __str__(self):
        return self.name

    def applies_to(self, tier):
        return {
            RiskTier.HIGH: self.applies_to_high,
            RiskTier.MEDIUM: self.applies_to_medium,
            RiskTier.LOW: self.applies_to_low,
        }.get(tier, True)

    @classmethod
    def required_for(cls, tier):
        return [s for s in cls.objects.filter(is_active=True) if s.applies_to(tier)]


class ModelApproval(TimeStampedModel):
    class Decision(models.TextChoices):
        APPROVED = "APPROVED", "Approved"
        CONDITIONAL = "CONDITIONAL", "Approved with conditions"
        REJECTED = "REJECTED", "Rejected"

    POSITIVE = [Decision.APPROVED, Decision.CONDITIONAL]

    version = models.ForeignKey(ModelVersion, on_delete=models.PROTECT, related_name="approvals")
    stage = models.ForeignKey(ApprovalStage, on_delete=models.PROTECT, related_name="approvals")
    approver = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="model_approvals")
    decision = models.CharField(max_length=20, choices=Decision.choices)
    decided_on = models.DateField(default=timezone.localdate)
    conditions = models.TextField(blank=True, help_text="Required when approving with conditions.")
    comments = models.TextField(blank=True)
    evidence = models.FileField(upload_to="approvals/%Y/", blank=True)
    superseded = models.BooleanField(
        default=False, help_text="Set when the version went back to development after this decision.",
    )
    imported = models.BooleanField(
        default=False, help_text="Carried over from the old spreadsheet without workflow checks.",
    )
    history = HistoricalRecords()

    class Meta:
        ordering = ["version", "stage__order", "decided_on"]

    def __str__(self):
        return f"{self.version} – {self.stage}: {self.get_decision_display()}"

    def clean(self):
        if self.imported or not (self.version_id and self.stage_id and self.approver_id):
            return
        errors = []
        version = self.version
        if self._state.adding and version.status != ModelVersion.Status.IN_VALIDATION:
            errors.append("Decisions can only be recorded while the version is In validation.")
        if version.developer_id and self.approver_id == version.developer_id:
            errors.append("The developer of a version cannot approve it.")
        if not self.approver.groups.filter(pk=self.stage.required_role_id).exists():
            errors.append(f"The approver must be in the '{self.stage.required_role}' group.")
        others = version.approvals.filter(superseded=False).exclude(pk=self.pk)
        if others.filter(approver_id=self.approver_id).exclude(stage=self.stage).exists():
            errors.append("One person cannot approve more than one stage of the same version.")
        if others.filter(stage=self.stage).exists():
            errors.append("This stage already has a decision for this version.")
        earlier = [
            s for s in ApprovalStage.required_for(version.model.risk_tier) if s.order < self.stage.order
        ]
        for stage in earlier:
            if not others.filter(stage=stage, decision__in=self.POSITIVE).exists():
                errors.append(f"'{stage.name}' must be approved first.")
        if self.decision == self.Decision.CONDITIONAL and not self.conditions:
            errors.append("Describe the conditions.")
        if errors:
            raise ValidationError(errors)


class PerformanceMetric(TimeStampedModel):
    class Stage(models.TextChoices):
        DEVELOPMENT = "DEV", "Development (train/test)"
        OUT_OF_TIME = "OOT", "Out-of-time"
        VALIDATION = "VALIDATION", "Independent validation"
        PRODUCTION = "PRODUCTION", "Production monitoring"

    class Metric(models.TextChoices):
        GINI = "GINI", "Gini"
        KS = "KS", "KS"
        AUC = "AUC", "AUC"
        PSI = "PSI", "PSI"
        BAD_RATE = "BAD_RATE", "Bad rate"
        OTHER = "OTHER", "Other"

    version = models.ForeignKey(ModelVersion, on_delete=models.CASCADE, related_name="metrics")
    stage = models.CharField(max_length=20, choices=Stage.choices)
    metric = models.CharField(max_length=20, choices=Metric.choices)
    metric_name = models.CharField(max_length=60, blank=True, help_text="Name when metric is Other.")
    segment = models.CharField(max_length=120, blank=True, help_text="Client or population segment, if any.")
    value = models.DecimalField(max_digits=10, decimal_places=4)
    threshold = models.DecimalField(
        max_digits=10, decimal_places=4, null=True, blank=True, help_text="Alert threshold, if any.",
    )
    measured_on = models.DateField(default=timezone.localdate)
    notes = models.TextField(blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["version", "-measured_on"]

    def __str__(self):
        return f"{self.version} {self.get_metric_display()} {self.value}"

    @property
    def breaches_threshold(self):
        if self.threshold is None:
            return False
        # Stability metrics are bad when high; discrimination metrics when low.
        if self.metric in (self.Metric.PSI, self.Metric.BAD_RATE):
            return self.value > self.threshold
        return self.value < self.threshold


class Document(TimeStampedModel):
    class DocType(models.TextChoices):
        MODEL_CARD = "MODEL_CARD", "Model card"
        DEVELOPMENT_REPORT = "DEV_REPORT", "Development report"
        VALIDATION_REPORT = "VALIDATION_REPORT", "Validation report"
        MONITORING_REPORT = "MONITORING_REPORT", "Monitoring report"
        OTHER = "OTHER", "Other"

    version = models.ForeignKey(ModelVersion, on_delete=models.CASCADE, related_name="documents")
    doc_type = models.CharField(max_length=20, choices=DocType.choices)
    title = models.CharField(max_length=200)
    file = models.FileField(upload_to="model-docs/%Y/", blank=True)
    link = models.CharField(max_length=500, blank=True, help_text="Or a path on the NAS / intranet.")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, editable=False,
    )
    history = HistoricalRecords()

    class Meta:
        ordering = ["version", "doc_type"]

    def __str__(self):
        return self.title

    def clean(self):
        if not self.file and not self.link:
            raise ValidationError("Upload a file or give a link.")


class Deployment(TimeStampedModel):
    class Role(models.TextChoices):
        CHAMPION = "CHAMPION", "Champion"
        CHALLENGER = "CHALLENGER", "Challenger"
        SHADOW = "SHADOW", "Shadow (not used for decisions)"

    version = models.ForeignKey(ModelVersion, on_delete=models.PROTECT, related_name="deployments")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="deployments")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CHAMPION)
    traffic_share = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Percent of requests.")
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["client", "-start_date"]

    def __str__(self):
        return f"{self.version} → {self.client} ({self.get_role_display()})"

    @property
    def is_active(self):
        today = timezone.localdate()
        return self.start_date <= today and (self.end_date is None or self.end_date >= today)

    def clean(self):
        if self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": "End date is before start date."})
        if self.version_id and self.role != self.Role.SHADOW and not self.end_date:
            allowed = (ModelVersion.Status.PRODUCTION, ModelVersion.Status.APPROVED)
            if self.version.status not in allowed:
                raise ValidationError("Only approved or production versions can make live decisions.")
        if self.traffic_share is not None and not 0 < self.traffic_share <= 100:
            raise ValidationError({"traffic_share": "Between 1 and 100."})
