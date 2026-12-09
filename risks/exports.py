"""Excel exports for auditors: the risk register and the Statement of Applicability."""
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _workbook(title, headers, rows, widths=None):
    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3A5F")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    for row in rows:
        ws.append(row)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for i, _ in enumerate(headers, start=1):
        ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(i, 18)
    ws.freeze_panes = "A2"
    return wb


def _response(wb, stem):
    buf = BytesIO()
    wb.save(buf)
    stamp = timezone.localdate().isoformat()
    resp = HttpResponse(buf.getvalue(), content_type=XLSX)
    resp["Content-Disposition"] = f'attachment; filename="{stem}-{stamp}.xlsx"'
    return resp


def risk_register_xlsx(risks):
    headers = [
        "Risk ID", "Title", "Type", "Process area", "Status", "Threat", "Vulnerability", "Impact description",
        "C/I/A", "Owner", "Annex A controls", "Existing controls", "Assessed on", "Likelihood", "Impact",
        "Score", "Rating", "Acceptance", "Priority", "Treatment due", "Open treatments", "Next review",
    ]
    rows = []
    for r in risks:
        a = r.latest_assessment()
        owner = r.owner.get_full_name() or r.owner.username if r.owner else (str(r.owner_department or ""))
        rows.append([
            r.code, r.title, r.get_risk_type_display(), str(r.process_area or ""), r.get_status_display(),
            r.threat, r.vulnerability, r.consequence, r.cia, owner,
            ", ".join(c.code for c in r.controls.all()), r.existing_controls_text,
            a.assessed_on if a else None, a.likelihood if a else None, a.impact if a else None,
            a.score if a else None, a.rating.label if a and a.rating else None,
            a.rating.get_acceptance_display() if a and a.rating else None,
            a.rating.priority if a and a.rating else None,
            a.treatment_due_date if a else None,
            r.treatments.filter(status__in=["PLANNED", "IN_PROGRESS"]).count(),
            r.next_review_date,
        ])
    return _response(_workbook("Risk register", headers, rows, {2: 40, 6: 35, 7: 35, 8: 35, 12: 35}), "risk-register")


def soa_xlsx(controls):
    headers = [
        "Control", "Title", "Theme", "Applicable", "Justification", "Implementation",
        "Implementation notes", "Owner", "Linked risks",
    ]
    rows = []
    for c in sorted(controls, key=lambda c: c.sort_key()):
        rows.append([
            c.code, c.title, c.get_theme_display(), "Yes" if c.applicable else "No", c.justification,
            c.get_implementation_display(), c.implementation_notes,
            (c.owner.get_full_name() or c.owner.username) if c.owner else "",
            ", ".join(r.code for r in c.risks.all()),
        ])
    return _response(
        _workbook("Statement of Applicability", headers, rows, {2: 45, 5: 45, 7: 45}),
        "statement-of-applicability",
    )
