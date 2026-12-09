"""The risk assessment method from Risk_Register_TEMPLATE.xlsx, as data.

Rating = likelihood x impact: 1-2 Low, 3-8 Medium, 9-12 High, 16 Extreme.
Treatment deadlines from the 'Prioritas Risiko' sheet.
"""

NAME = "Trustmetric risk method v1 (from Excel template)"

LIKELIHOOD = [
    (1, "Kecil (Low)", "<10% chance of occurring within 1 year"),
    (2, "Sedang (Moderate)", "10%–50% chance of occurring within 1 year"),
    (3, "Besar (High)", "50%–90% chance of occurring within 1 year"),
    (4, "Sangat Besar (Very high)", ">90% chance of occurring within 1 year"),
]

# value, label, reputation, operational, financial, legal
IMPACT = [
    (1, "Tidak Signifikan (Insignificant)",
     "Minor, insignificant complaint",
     "Business process delayed up to <1 hour outside working hours",
     "Loss and/or cost up to Rp 5,000,000",
     "Legal issue (e.g. a violation) that has not become a lawsuit"),
    (2, "Cukup Signifikan (Moderate)",
     "Complaints raised by a number of users",
     "Business process delayed 1–4 hours during working hours",
     "Loss and/or cost of Rp 5,000,001 to Rp 10,000,000",
     "Lawsuit with relatively small impact"),
    (3, "Signifikan (Significant)",
     "Complaint reported in local media",
     "Business process delayed 4–24 hours during working hours",
     "Loss and/or cost of Rp 10,000,001 to Rp 25,000,000",
     "Lawsuit affecting organizational performance"),
    (4, "Sangat Signifikan (Very significant)",
     "Complaint reported in local and national media",
     "Business process delayed more than 24 hours",
     "Loss and/or cost above Rp 25,000,000",
     "Lawsuit threatening the existence of the organization and top management"),
]

# code, label, rank, acceptance, priority, treatment months, colour
RATINGS = [
    ("LOW", "Rendah (Low)", 1, "ACCEPT", "–", None, "#12b76a"),
    ("MEDIUM", "Sedang (Medium)", 2, "CONTROL", "3 (Sedang)", 12, "#fdb022"),
    ("HIGH", "Tinggi (High)", 3, "CONTROL", "2 (Tinggi)", 6, "#f97066"),
    ("EXTREME", "Ekstrim (Extreme)", 4, "CONTROL", "1 (Sangat Tinggi)", 3, "#b42318"),
]


def rating_for(likelihood, impact):
    score = likelihood * impact
    if score <= 2:
        return "LOW"
    if score <= 8:
        return "MEDIUM"
    if score <= 12:
        return "HIGH"
    return "EXTREME"


PROCESS_AREAS = [
    # From the template's 'Area-proses' sheet.
    ("REG", "Registration and verification"),
    ("COL", "Collection"),
    ("LHR", "Legal & HR"),
    ("APP", "Application management"),
    ("IPF", "Information processing facilities"),
    ("GEN", "General management"),
    # Added for a credit scoring business.
    ("MDV", "Model development & validation"),
    ("DSP", "Data sourcing & partners"),
    ("SSD", "Scoring service delivery"),
    ("PDP", "Personal data protection"),
]
