"""Static Indian healthcare seed constants for MedPulse AI."""

from __future__ import annotations

DEMO_PASSWORD = "MedPulse@2026"

FACILITIES_SEED = [
    {
        "code": "FAC-A", "name": "Victoria Hospital, Bengaluru",
        "location": "Fort Road, K.R. Market, Bengaluru", "facility_type": "Tertiary Teaching Hospital",
        "lead_staff_name": "Ramesh Kulkarni", "lead_staff_role": "Pharmacist",
        "latitude": 12.9634, "longitude": 77.5736,
    },
    {
        "code": "FAC-B", "name": "K.C. General Hospital, Malleswaram",
        "location": "Malleswaram, Bengaluru", "facility_type": "District General Hospital",
        "lead_staff_name": "Kavitha Nair", "lead_staff_role": "Pharmacist",
        "latitude": 12.9982, "longitude": 77.5688,
    },
    {
        "code": "FAC-C", "name": "Jayanagar General Hospital",
        "location": "4th Block, Jayanagar, Bengaluru", "facility_type": "Sub-District General Hospital",
        "lead_staff_name": "Karthik Subramanian", "lead_staff_role": "Supply Officer",
        "latitude": 12.9279, "longitude": 77.5833,
    },
    {
        "code": "FAC-D", "name": "Bowring & Lady Curzon Hospital",
        "location": "Shivajinagar, Bengaluru", "facility_type": "Regional Coordination Hub",
        "lead_staff_name": "Dr. Ananya Deshmukh", "lead_staff_role": "Regional Coordinator",
        "latitude": 12.9822, "longitude": 77.6046,
    },
]

USERS_SEED = [
    {"email": "ananya.deshmukh@medpulse.in", "full_name": "Dr. Ananya Deshmukh", "role": "Regional Coordinator", "facility_code": "FAC-D", "is_demo_user": 1},
    {"email": "ramesh.kulkarni@medpulse.in", "full_name": "Ramesh Kulkarni", "role": "Pharmacist", "facility_code": "FAC-A", "is_demo_user": 0},
    {"email": "kavitha.nair@medpulse.in", "full_name": "Kavitha Nair", "role": "Pharmacist", "facility_code": "FAC-B", "is_demo_user": 0},
    {"email": "karthik.s@medpulse.in", "full_name": "Karthik Subramanian", "role": "Supply Officer", "facility_code": "FAC-C", "is_demo_user": 0},
]

MEDICINES_SEED = [
    {"code": "MED-X", "name": "Medicine X", "category": "Critical Care Tracer", "unit": "vials", "unit_cost_inr": 420.0, "lead_time_days": 5, "safety_stock_days": 7, "target_cover_days": 30, "expiry_alert_days": 30, "ven_class": "V", "requires_cold_chain": 0, "storage_temp_range": "15°C–25°C"},
    {"code": "MED-Y", "name": "Medicine Y", "category": "Essential Formulary Tracer", "unit": "packs", "unit_cost_inr": 185.0, "lead_time_days": 6, "safety_stock_days": 7, "target_cover_days": 30, "expiry_alert_days": 30, "ven_class": "E", "requires_cold_chain": 0, "storage_temp_range": "15°C–25°C"},
    {"code": "MED-Z", "name": "Medicine Z", "category": "Acute Care Tracer", "unit": "ampoules", "unit_cost_inr": 260.0, "lead_time_days": 5, "safety_stock_days": 7, "target_cover_days": 30, "expiry_alert_days": 30, "ven_class": "E", "requires_cold_chain": 0, "storage_temp_range": "15°C–25°C"},
    {"code": "INS-GLR", "name": "Insulin Glargine", "category": "Endocrine Cold-Chain", "unit": "pens", "unit_cost_inr": 540.0, "lead_time_days": 7, "safety_stock_days": 7, "target_cover_days": 30, "expiry_alert_days": 30, "ven_class": "V", "requires_cold_chain": 1, "storage_temp_range": "2°C–8°C"},
    {"code": "CEF-IV", "name": "Ceftriaxone IV", "category": "Broad-Spectrum Antibiotic", "unit": "vials", "unit_cost_inr": 95.0, "lead_time_days": 7, "safety_stock_days": 8, "target_cover_days": 30, "expiry_alert_days": 30, "ven_class": "V", "requires_cold_chain": 0, "storage_temp_range": "15°C–25°C"},
    {"code": "EPI-1MG", "name": "Epinephrine", "category": "Emergency Resuscitation", "unit": "ampoules", "unit_cost_inr": 65.0, "lead_time_days": 6, "safety_stock_days": 7, "target_cover_days": 30, "expiry_alert_days": 30, "ven_class": "V", "requires_cold_chain": 0, "storage_temp_range": "15°C–25°C"},
    {"code": "OXY-10U", "name": "Oxytocin", "category": "Maternal Health", "unit": "ampoules", "unit_cost_inr": 48.0, "lead_time_days": 5, "safety_stock_days": 7, "target_cover_days": 28, "expiry_alert_days": 30, "ven_class": "V", "requires_cold_chain": 1, "storage_temp_range": "2°C–8°C"},
    {"code": "PCM-IV", "name": "Paracetamol IV", "category": "Inpatient Analgesic", "unit": "bottles", "unit_cost_inr": 110.0, "lead_time_days": 4, "safety_stock_days": 6, "target_cover_days": 25, "expiry_alert_days": 30, "ven_class": "E", "requires_cold_chain": 0, "storage_temp_range": "15°C–25°C"},
    {"code": "SAL-MDI", "name": "Salbutamol", "category": "Respiratory Bronchodilator", "unit": "inhalers", "unit_cost_inr": 135.0, "lead_time_days": 5, "safety_stock_days": 7, "target_cover_days": 30, "expiry_alert_days": 30, "ven_class": "E", "requires_cold_chain": 0, "storage_temp_range": "15°C–25°C"},
    {"code": "AMX-500", "name": "Amoxicillin 500mg", "category": "Oral Antibiotic", "unit": "tablets", "unit_cost_inr": 14.0, "lead_time_days": 5, "safety_stock_days": 7, "target_cover_days": 30, "expiry_alert_days": 30, "ven_class": "E", "requires_cold_chain": 0, "storage_temp_range": "15°C–25°C"},
    {"code": "AMX-250", "name": "Amoxicillin 250mg", "category": "Oral Antibiotic", "unit": "tablets", "unit_cost_inr": 8.0, "lead_time_days": 5, "safety_stock_days": 7, "target_cover_days": 30, "expiry_alert_days": 30, "ven_class": "E", "requires_cold_chain": 0, "storage_temp_range": "15°C–25°C"},
    {"code": "CFT-IV", "name": "Cefotaxime IV", "category": "Broad-Spectrum Antibiotic", "unit": "vials", "unit_cost_inr": 88.0, "lead_time_days": 6, "safety_stock_days": 7, "target_cover_days": 30, "expiry_alert_days": 30, "ven_class": "E", "requires_cold_chain": 0, "storage_temp_range": "15°C–25°C"},
    {"code": "MVI-IV", "name": "Multivitamin IV", "category": "Supportive Nutrition", "unit": "ampoules", "unit_cost_inr": 35.0, "lead_time_days": 6, "safety_stock_days": 5, "target_cover_days": 25, "expiry_alert_days": 30, "ven_class": "N", "requires_cold_chain": 0, "storage_temp_range": "15°C–25°C"},
]

INVENTORY_PLAN = [
    ("FAC-A", "Medicine X", 1.25, [("MX-VIC-01", 5, 95)]),
    ("FAC-B", "Medicine X", 1.50, [("MX-KCG-01", 55, 22), ("MX-KCG-02", 45, 150)]),
    ("FAC-C", "Medicine X", 1.00, [("MX-JAY-01", 20, 110)]),
    ("FAC-D", "Medicine X", 1.20, [("MX-BOW-01", 36, 130)]),
    ("FAC-A", "Medicine Y", 1.50, [("MY-VIC-01", 35, 24), ("MY-VIC-02", 45, 145)]),
    ("FAC-B", "Medicine Y", 2.00, [("MY-KCG-01", 10, 85)]),
    ("FAC-C", "Medicine Y", 2.50, [("MY-JAY-01", 15, 90)]),
    ("FAC-D", "Medicine Y", 1.50, [("MY-BOW-01", 40, 120)]),
    ("FAC-A", "Medicine Z", 3.00, [("MZ-VIC-01", 20, 80)]),
    ("FAC-B", "Medicine Z", 2.50, [("MZ-KCG-01", 15, 75)]),
    ("FAC-C", "Medicine Z", 2.00, [("MZ-JAY-01", 70, 20), ("MZ-JAY-02", 50, 140)]),
    ("FAC-D", "Medicine Z", 1.50, [("MZ-BOW-01", 35, 115)]),
    ("FAC-A", "Insulin Glargine", 3.00, [("IG-VIC-01", 12, 65)]),
    ("FAC-B", "Insulin Glargine", 2.00, [("IG-KCG-01", 48, 105)]),
    ("FAC-C", "Insulin Glargine", 1.80, [("IG-JAY-01", 38, 120)]),
    ("FAC-D", "Insulin Glargine", 2.00, [("IG-BOW-01", 65, 24), ("IG-BOW-02", 45, 160)]),
    ("FAC-A", "Ceftriaxone IV", 4.00, [("CF-VIC-01", 24, 95)]),
    ("FAC-B", "Ceftriaxone IV", 4.50, [("CF-KCG-01", 18, 88)]),
    ("FAC-C", "Ceftriaxone IV", 4.00, [("CF-JAY-01", 28, 110)]),
    ("FAC-D", "Ceftriaxone IV", 4.00, [("CF-BOW-01", 30, 130)]),
    ("FAC-A", "Epinephrine", 1.50, [("EP-VIC-01", 42, 160)]),
    ("FAC-B", "Epinephrine", 1.50, [("EP-KCG-01", 36, 150)]),
    ("FAC-C", "Epinephrine", 2.00, [("EP-JAY-01", 14, 140)]),
    ("FAC-D", "Epinephrine", 1.50, [("EP-BOW-01", 50, 175)]),
    ("FAC-A", "Oxytocin", 1.50, [("OX-VIC-01", 40, 16), ("OX-VIC-02", 30, 120)]),
    ("FAC-B", "Oxytocin", 2.00, [("OX-KCG-01", 8, 70)]),
    ("FAC-C", "Oxytocin", 1.20, [("OX-JAY-01", 28, 115)]),
    ("FAC-D", "Oxytocin", 1.50, [("OX-BOW-01", 36, 135)]),
    ("FAC-A", "Paracetamol IV", 3.00, [("PC-VIC-01", 68, 140)]),
    ("FAC-B", "Paracetamol IV", 2.50, [("PC-KCG-01", 55, 130)]),
    ("FAC-C", "Paracetamol IV", 2.50, [("PC-JAY-01", 60, 150)]),
    ("FAC-D", "Paracetamol IV", 3.50, [("PC-BOW-01", 45, 110)]),
    ("FAC-A", "Salbutamol", 2.00, [("SB-VIC-01", 46, 165)]),
    ("FAC-B", "Salbutamol", 2.50, [("SB-KCG-01", 12, 95)]),
    ("FAC-C", "Salbutamol", 2.00, [("SB-JAY-01", 95, 180)]),
    ("FAC-D", "Salbutamol", 1.80, [("SB-BOW-01", 44, 170)]),
    ("FAC-A", "Amoxicillin 500mg", 2.00, [("AX5-VIC-01", 6, 120)]),
    ("FAC-B", "Amoxicillin 500mg", 1.80, [("AX5-KCG-01", 20, 125)]),
    ("FAC-C", "Amoxicillin 500mg", 1.50, [("AX5-JAY-01", 18, 130)]),
    ("FAC-D", "Amoxicillin 500mg", 1.40, [("AX5-BOW-01", 16, 135)]),
    ("FAC-A", "Amoxicillin 250mg", 4.00, [("AX2-VIC-01", 120, 140)]),
    ("FAC-B", "Amoxicillin 250mg", 2.00, [("AX2-KCG-01", 60, 140)]),
    ("FAC-C", "Amoxicillin 250mg", 2.00, [("AX2-JAY-01", 55, 145)]),
    ("FAC-D", "Amoxicillin 250mg", 2.00, [("AX2-BOW-01", 64, 150)]),
    ("FAC-A", "Cefotaxime IV", 1.50, [("CT-VIC-01", 40, 130)]),
    ("FAC-B", "Cefotaxime IV", 1.50, [("CT-KCG-01", 45, 135)]),
    ("FAC-C", "Cefotaxime IV", 1.50, [("CT-JAY-01", 42, 140)]),
    ("FAC-D", "Cefotaxime IV", 1.50, [("CT-BOW-01", 48, 150)]),
    ("FAC-A", "Multivitamin IV", 2.00, [("MV-VIC-01", 12, 110)]),
    ("FAC-B", "Multivitamin IV", 1.50, [("MV-KCG-01", 32, 120)]),
    ("FAC-C", "Multivitamin IV", 1.50, [("MV-JAY-01", 30, 125)]),
    ("FAC-D", "Multivitamin IV", 1.50, [("MV-BOW-01", 40, 130)]),
]

ROUTES_SEED = [
    ("FAC-A", "FAC-B", 6.2, 3.5, 1, 12.0, "Central-North Express Cold-Chain Van"),
    ("FAC-B", "FAC-A", 6.2, 3.5, 1, 12.0, "Malleswaram-Victoria Cold-Chain Corridor"),
    ("FAC-A", "FAC-C", 5.4, 3.0, 1, 12.0, "South-Central Medical Courier"),
    ("FAC-C", "FAC-A", 5.4, 3.0, 1, 12.0, "Jayanagar-Victoria Rapid Van"),
    ("FAC-A", "FAC-D", 4.1, 2.5, 1, 12.0, "CBD Direct Cold-Chain Shuttle"),
    ("FAC-D", "FAC-A", 4.1, 2.5, 1, 12.0, "Bowring-Victoria Priority Reefer"),
    ("FAC-B", "FAC-C", 10.8, 5.5, 1, 8.0, "Outer Ring Thermal Carrier"),
    ("FAC-C", "FAC-B", 10.8, 5.5, 0, 4.0, "Ambient Courier Only (No 2-8C Reefer; 4h Passive Box)"),
    ("FAC-B", "FAC-D", 5.0, 3.0, 1, 10.0, "North-East Hospital Shuttle"),
    ("FAC-D", "FAC-B", 5.0, 3.0, 1, 10.0, "Bowring-Malleswaram Cold-Chain Van"),
    ("FAC-C", "FAC-D", 7.8, 4.5, 1, 4.0, "Cross-City Peak Corridor (4h Passive Gel Box Limit)"),
    ("FAC-D", "FAC-C", 7.8, 4.5, 1, 10.0, "Bowring-Jayanagar Reefer Van"),
]

SUBSTITUTES_SEED = [
    ("Amoxicillin 500mg", "Amoxicillin 250mg", "DOSE_SPLIT", 2.0, "Two 250 mg tablets = one 500 mg tablet", "INN equivalent oral beta-lactam; pharmacist confirms 2 x 250 mg Q8H administration and patient counseling."),
    ("Amoxicillin 250mg", "Amoxicillin 500mg", "DOSE_SPLIT", 0.5, "Half scored 500 mg tablet = one 250 mg dose", "Requires scored tablet splitter verification by ward pharmacist prior to dispensing."),
    ("Ceftriaxone IV", "Cefotaxime IV", "THERAPEUTIC_CLASS", 1.0, "1 g Cefotaxime IV Q8H-Q12H therapeutic substitution for 1 g Ceftriaxone IV", "Third-generation cephalosporin class swap; pharmacist must verify renal clearance and Q8H/Q12H nursing schedule."),
    ("Medicine X", "Medicine Y", "INN_GENERIC", 1.0, "1:1 INN formulary tracer substitution", "Approved regional clinical formulary swap when primary tracer stockout < 5 days with zero feasible transfer."),
]

SURGES_SEED = [
    ("DENGUE_SPIKE", "Dengue Spike (Monsoon Vector)", "Analgesic", 1.65, 0, "Increases Paracetamol IV & supportive inpatient hydration demand by +65%."),
    ("RESPIRATORY_SURGE", "Seasonal Respiratory Surge", "Respiratory", 1.75, 0, "Increases Salbutamol bronchodilator demand by +75%."),
    ("MONSOON_SEPSIS", "Monsoon Bacterial & Sepsis Surge", "Antibiotic", 1.40, 0, "Increases broad-spectrum antibiotic burn rate by +40%."),
]

ADMISSIONS_SEED = [
    ("FAC-A", "Paracetamol IV", "SURGERY", 18, 2.0, 4, "Scheduled orthopedic & general surgeries at Victoria Hospital"),
    ("FAC-D", "Epinephrine", "SURGERY", 8, 1.5, 4, "Scheduled emergency & trauma theater standby at Bowring"),
    ("FAC-D", "Salbutamol", "CHRONIC_CYCLE", 14, 1.5, 5, "Weekly COPD & asthma outpatient nebulization cycle"),
]
