import datetime

from django.conf import settings
from django.db import models
from django.utils import timezone
from simple_history.models import HistoricalRecords

from core.models import TimeStampedModel


class DataProvider(TimeStampedModel):
    """A company that supplies data to Trustmetric."""

    name = models.CharField(max_length=200, unique=True)
    contact = models.TextField(blank=True, help_text="Account manager, email, phone.")
    contract_reference = models.CharField(max_length=120, blank=True)
    contract_start = models.DateField(null=True, blank=True)
    contract_end = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def contract_expiring_soon(self):
        if not self.contract_end:
            return False
        warn = timezone.localdate() + datetime.timedelta(days=settings.GOVERNANCE_WARNING_DAYS)
        return self.contract_end <= warn


class DataSource(TimeStampedModel):
    """One feed or dataset, internal or from a provider."""

    class Category(models.TextChoices):
        TELCO = "TELCO", "Telecommunication"
        EWALLET = "EWALLET", "E-wallet / payments"
        ECOMMERCE = "ECOMMERCE", "E-commerce"
        UTILITY = "UTILITY", "Utility"
        DEVICE = "DEVICE", "Device / app data"
        PSYCHOMETRIC = "PSYCHOMETRIC", "Psychometric"
        BUREAU = "BUREAU", "Credit bureau (e.g. SLIK)"
        INTERNAL = "INTERNAL", "Internal"
        OTHER = "OTHER", "Other"

    class LegalBasis(models.TextChoices):
        # Lawful bases for processing under UU PDP (Law 27/2022), Article 20.
        CONSENT = "CONSENT", "Explicit consent"
        CONTRACT = "CONTRACT", "Performance of a contract"
        LEGAL_OBLIGATION = "LEGAL_OBLIGATION", "Legal obligation"
        VITAL_INTEREST = "VITAL_INTEREST", "Vital interest"
        PUBLIC_INTEREST = "PUBLIC_INTEREST", "Public interest / official authority"
        LEGITIMATE_INTEREST = "LEGITIMATE_INTEREST", "Legitimate interest"
        NOT_APPLICABLE = "NOT_APPLICABLE", "Not applicable (no personal data)"

    class Classification(models.TextChoices):
        PUBLIC = "PUBLIC", "Public"
        INTERNAL = "INTERNAL", "Internal"
        CONFIDENTIAL = "CONFIDENTIAL", "Confidential"
        PERSONAL = "PERSONAL", "Personal data"
        SPECIFIC_PERSONAL = "SPECIFIC_PERSONAL", "Specific personal data (incl. financial)"

    class Status(models.TextChoices):
        TRIAL = "TRIAL", "Trial"
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspended"
        RETIRED = "RETIRED", "Retired"

    code = models.SlugField(max_length=60, unique=True, help_text="Short stable code, e.g. telco-xyz-usage.")
    name = models.CharField(max_length=200)
    provider = models.ForeignKey(
        DataProvider, null=True, blank=True, on_delete=models.PROTECT, related_name="sources",
        help_text="Leave empty for internal data.",
    )
    category = models.CharField(max_length=20, choices=Category.choices)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="owned_data_sources",
    )

    classification = models.CharField(max_length=20, choices=Classification.choices)
    legal_basis = models.CharField(max_length=30, choices=LegalBasis.choices)
    consent_scope = models.TextField(
        blank=True, help_text="Purposes covered by the consent or contract, and who collects it.",
    )
    retention_period = models.CharField(max_length=120, blank=True, help_text="e.g. 5 years after last score.")

    delivery_method = models.CharField(max_length=120, blank=True, help_text="API, SFTP batch, manual upload...")
    refresh_frequency = models.CharField(max_length=120, blank=True)
    sla = models.TextField(blank=True, help_text="Availability, latency and support commitments.")
    cost_per_call_idr = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    history = HistoricalRecords()

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} – {self.name}"
