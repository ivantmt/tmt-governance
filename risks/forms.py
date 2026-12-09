from django import forms

from .models import Methodology, RiskAssessment


class AssessmentForm(forms.ModelForm):
    """Likelihood and impact are picked from the active method's criteria text, not typed as numbers."""

    class Meta:
        model = RiskAssessment
        fields = [
            "kind", "assessed_on", "likelihood",
            "impact_reputation", "impact_operational", "impact_financial", "impact_legal",
            "rationale",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        method = Methodology.active()
        if method is None:
            return
        blank = [("", "–")]
        self.fields["likelihood"].widget = forms.Select(
            choices=blank + [(l.value, f"{l.value} – {l.label}: {l.criteria}") for l in method.likelihood_levels.all()]
        )
        for field, attr in (
            ("impact_reputation", "reputation"),
            ("impact_operational", "operational"),
            ("impact_financial", "financial"),
            ("impact_legal", "legal"),
        ):
            self.fields[field].widget = forms.Select(
                choices=blank + [
                    (i.value, f"{i.value} – {getattr(i, attr)}") for i in method.impact_levels.all()
                ]
            )
