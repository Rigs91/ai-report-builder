from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
import random

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


SHOWCASE_SEED = 20260327
SHOWCASE_ROW_COUNT = 1000


@dataclass(frozen=True)
class FacilityProfile:
    name: str
    wait_bias_minutes: int
    night_wait_bonus: int
    boarding_bias_minutes: int
    zip_prefixes: tuple[int, ...]


@dataclass(frozen=True)
class PayerPlanProfile:
    insurance_type: str
    plan_name: str
    allowed_ratio: float
    denial_bias: float


@dataclass(frozen=True)
class ComplaintProfile:
    group_name: str
    complaints: tuple[str, ...]
    base_weight: float
    winter_multiplier: float
    admit_probability: float
    observation_probability: float
    surgery_probability: float
    base_charge: float
    base_los_minutes: int
    department_hint: str
    surgery_service: str | None = None
    procedures: tuple[str, ...] = ()


FACILITIES: tuple[FacilityProfile, ...] = (
    FacilityProfile("Harbor View Medical Center", wait_bias_minutes=18, night_wait_bonus=22, boarding_bias_minutes=18, zip_prefixes=(941, 946, 947)),
    FacilityProfile("North Medical Center", wait_bias_minutes=6, night_wait_bonus=8, boarding_bias_minutes=12, zip_prefixes=(907, 908, 910)),
    FacilityProfile("River Valley Hospital", wait_bias_minutes=8, night_wait_bonus=6, boarding_bias_minutes=15, zip_prefixes=(850, 851, 852)),
    FacilityProfile("South Pavilion", wait_bias_minutes=-6, night_wait_bonus=3, boarding_bias_minutes=4, zip_prefixes=(900, 902, 905)),
    FacilityProfile("Summit Regional Hospital", wait_bias_minutes=10, night_wait_bonus=9, boarding_bias_minutes=58, zip_prefixes=(960, 961, 962)),
)

PAYER_PLANS: tuple[PayerPlanProfile, ...] = (
    PayerPlanProfile("Commercial", "Premier PPO", allowed_ratio=0.55, denial_bias=0.08),
    PayerPlanProfile("Commercial", "Employer Choice HMO", allowed_ratio=0.51, denial_bias=0.09),
    PayerPlanProfile("Medicare", "Traditional Medicare", allowed_ratio=0.48, denial_bias=0.05),
    PayerPlanProfile("Medicare", "Medicare Advantage", allowed_ratio=0.45, denial_bias=0.07),
    PayerPlanProfile("Medicaid", "State Medicaid Managed Care", allowed_ratio=0.43, denial_bias=0.06),
    PayerPlanProfile("Exchange", "Silver Exchange 4500", allowed_ratio=0.34, denial_bias=0.24),
    PayerPlanProfile("Self Pay", "Self Pay Installment", allowed_ratio=0.14, denial_bias=0.28),
    PayerPlanProfile("Tricare", "Tricare Prime", allowed_ratio=0.5, denial_bias=0.04),
)

COMPLAINTS: tuple[ComplaintProfile, ...] = (
    ComplaintProfile(
        group_name="Respiratory Distress",
        complaints=("Shortness of Breath", "COPD Exacerbation", "Asthma Flare", "Hypoxia"),
        base_weight=1.0,
        winter_multiplier=2.8,
        admit_probability=0.42,
        observation_probability=0.24,
        surgery_probability=0.0,
        base_charge=6900,
        base_los_minutes=530,
        department_hint="Emergency Department",
    ),
    ComplaintProfile(
        group_name="Fever and Flu",
        complaints=("Fever", "Flu-like Symptoms", "COVID Exposure", "Upper Respiratory Symptoms"),
        base_weight=0.92,
        winter_multiplier=2.6,
        admit_probability=0.16,
        observation_probability=0.12,
        surgery_probability=0.0,
        base_charge=2500,
        base_los_minutes=210,
        department_hint="Emergency Department",
    ),
    ComplaintProfile(
        group_name="Chest Pain and Cardiac",
        complaints=("Chest Pain", "Chest Pain Observation", "Palpitations", "Syncope"),
        base_weight=0.88,
        winter_multiplier=1.1,
        admit_probability=0.45,
        observation_probability=0.32,
        surgery_probability=0.0,
        base_charge=7600,
        base_los_minutes=470,
        department_hint="Observation Unit",
    ),
    ComplaintProfile(
        group_name="Abdominal Pain and GI",
        complaints=("Abdominal Pain", "Nausea and Vomiting", "GI Bleed", "Gallbladder Pain"),
        base_weight=0.86,
        winter_multiplier=1.0,
        admit_probability=0.29,
        observation_probability=0.16,
        surgery_probability=0.11,
        base_charge=5900,
        base_los_minutes=410,
        department_hint="Emergency Department",
        surgery_service="General Surgery",
        procedures=("Laparoscopic Appendectomy", "Gallbladder Evaluation", "GI Bleed Stabilization"),
    ),
    ComplaintProfile(
        group_name="Orthopedic Injury",
        complaints=("Ankle Injury", "Fracture Concern", "Shoulder Injury", "Fall with Injury"),
        base_weight=0.82,
        winter_multiplier=1.0,
        admit_probability=0.18,
        observation_probability=0.1,
        surgery_probability=0.14,
        base_charge=4300,
        base_los_minutes=260,
        department_hint="Short Stay Unit",
        surgery_service="Orthopedics",
        procedures=("Fracture Reduction", "Joint Stabilization", "Orthopedic Observation"),
    ),
    ComplaintProfile(
        group_name="Neurologic Symptoms",
        complaints=("Headache", "Dizziness", "Stroke Alert", "Weakness"),
        base_weight=0.72,
        winter_multiplier=1.0,
        admit_probability=0.34,
        observation_probability=0.18,
        surgery_probability=0.0,
        base_charge=6400,
        base_los_minutes=390,
        department_hint="Emergency Department",
    ),
    ComplaintProfile(
        group_name="Behavioral Health",
        complaints=("Behavioral Evaluation", "Suicidal Ideation", "Panic Attack", "Substance Withdrawal"),
        base_weight=0.6,
        winter_multiplier=1.0,
        admit_probability=0.23,
        observation_probability=0.22,
        surgery_probability=0.0,
        base_charge=3700,
        base_los_minutes=620,
        department_hint="Behavioral Health Hold",
    ),
    ComplaintProfile(
        group_name="Wound and Laceration",
        complaints=("Laceration", "Wound Check", "Abscess", "Minor Burn"),
        base_weight=0.66,
        winter_multiplier=1.0,
        admit_probability=0.06,
        observation_probability=0.05,
        surgery_probability=0.03,
        base_charge=2100,
        base_los_minutes=135,
        department_hint="Fast Track",
    ),
    ComplaintProfile(
        group_name="Infection and Sepsis",
        complaints=("Sepsis Screening", "Pneumonia Symptoms", "Cellulitis", "UTI Complication"),
        base_weight=0.54,
        winter_multiplier=1.35,
        admit_probability=0.56,
        observation_probability=0.18,
        surgery_probability=0.04,
        base_charge=8400,
        base_los_minutes=690,
        department_hint="Emergency Department",
    ),
    ComplaintProfile(
        group_name="Medication and Allergy",
        complaints=("Medication Reaction", "Allergic Reaction", "Rash", "Medication Refill Concern"),
        base_weight=0.48,
        winter_multiplier=1.0,
        admit_probability=0.18,
        observation_probability=0.12,
        surgery_probability=0.0,
        base_charge=2800,
        base_los_minutes=220,
        department_hint="Emergency Department",
    ),
    ComplaintProfile(
        group_name="Renal and Urologic",
        complaints=("Flank Pain", "Kidney Stone", "Urinary Retention", "Hematuria"),
        base_weight=0.44,
        winter_multiplier=1.0,
        admit_probability=0.28,
        observation_probability=0.11,
        surgery_probability=0.06,
        base_charge=5100,
        base_los_minutes=320,
        department_hint="Emergency Department",
        surgery_service="Urology",
        procedures=("Stone Observation", "Urology Procedure Prep"),
    ),
    ComplaintProfile(
        group_name="Surgical Follow Up",
        complaints=("Post-op Pain", "Surgical Drain Check", "Wound Dehiscence", "Abdominal Surgery Follow-up"),
        base_weight=0.38,
        winter_multiplier=1.0,
        admit_probability=0.31,
        observation_probability=0.24,
        surgery_probability=0.28,
        base_charge=9100,
        base_los_minutes=480,
        department_hint="Short Stay Unit",
        surgery_service="General Surgery",
        procedures=("Post-op Evaluation", "Drain Management", "Wound Debridement"),
    ),
)

PROVIDERS: dict[str, tuple[tuple[str, str], ...]] = {
    "Harbor View Medical Center": (("HV-201", "Dr. Alina Shah"), ("HV-202", "Dr. Victor Chen"), ("HV-203", "Dr. Melissa Park")),
    "North Medical Center": (("NM-301", "Dr. Isaac Warren"), ("NM-302", "Dr. Priya Nair"), ("NM-303", "Dr. David Kim")),
    "River Valley Hospital": (("RV-401", "Dr. Tessa Morales"), ("RV-402", "Dr. Jordan Lee"), ("RV-403", "Dr. Elena Brooks")),
    "South Pavilion": (("SP-501", "Dr. Omar Reed"), ("SP-502", "Dr. Kelsey Tran"), ("SP-503", "Dr. Nina Patel")),
    "Summit Regional Hospital": (("SR-601", "Dr. Henry Cole"), ("SR-602", "Dr. Maya Banerjee"), ("SR-603", "Dr. Lucas Green")),
}

MONTH_SPECS: tuple[tuple[int, int, int], ...] = (
    (2025, 4, 72),
    (2025, 5, 74),
    (2025, 6, 78),
    (2025, 7, 82),
    (2025, 8, 84),
    (2025, 9, 82),
    (2025, 10, 84),
    (2025, 11, 90),
    (2025, 12, 102),
    (2026, 1, 114),
    (2026, 2, 102),
    (2026, 3, 76),
)

COLUMN_ORDER: tuple[str, ...] = (
    "encounter_id",
    "patient_id",
    "mrn",
    "fin_nbr",
    "encounter_date",
    "arrival_datetime",
    "triage_datetime",
    "provider_seen_datetime",
    "admit_datetime",
    "disposition_datetime",
    "discharge_datetime",
    "facility",
    "department",
    "visit_type",
    "encounter_status",
    "arrival_mode",
    "acuity_level",
    "chief_complaint",
    "chief_complaint_group",
    "discharge_disposition",
    "weekend_flag",
    "shift_bucket",
    "sex",
    "age",
    "age_band",
    "race",
    "ethnicity",
    "language",
    "patient_zip_prefix",
    "prov_id",
    "prov_nm",
    "surgery_case_flag",
    "surgery_service",
    "procedure_name",
    "insurance_type",
    "plan_name",
    "total_charges",
    "allowed_amount",
    "paid_amount",
    "bal_amt",
    "claim_status",
    "denial_flag",
    "boarding_minutes",
    "left_without_being_seen_flag",
    "bed_request_flag",
)


def _weighted_choice(rng: random.Random, items: list[tuple[object, float]]) -> object:
    labels = [item for item, _ in items]
    weights = [weight for _, weight in items]
    return rng.choices(labels, weights=weights, k=1)[0]


def _safe_int(value: float) -> int:
    return max(0, int(round(value)))


def _age_band(age: int) -> str:
    if age < 18:
        return "0-17"
    if age < 30:
        return "18-29"
    if age < 45:
        return "30-44"
    if age < 60:
        return "45-59"
    if age < 75:
        return "60-74"
    return "75+"


def _pick_month(rng: random.Random) -> tuple[int, int]:
    month_spec = _weighted_choice(rng, [((year, month), weight) for year, month, weight in MONTH_SPECS])
    return month_spec  # type: ignore[return-value]


def _pick_shift_hour(rng: random.Random) -> int:
    bucket = _weighted_choice(rng, [("day", 0.42), ("evening", 0.35), ("night", 0.23)])
    if bucket == "day":
        return rng.randint(7, 14)
    if bucket == "evening":
        return rng.randint(15, 22)
    return rng.choice([23, 0, 1, 2, 3, 4, 5, 6])


def _shift_bucket(hour: int) -> str:
    if 7 <= hour <= 14:
        return "Day"
    if 15 <= hour <= 22:
        return "Evening"
    return "Night"


def _seasonal_weight(profile: ComplaintProfile, month: int, facility_name: str) -> float:
    weight = profile.base_weight
    if month in {12, 1, 2}:
        weight *= profile.winter_multiplier
        if profile.group_name in {"Respiratory Distress", "Fever and Flu", "Infection and Sepsis"} and facility_name in {
            "Harbor View Medical Center",
            "North Medical Center",
        }:
            weight *= 1.35
    if profile.group_name == "Behavioral Health" and facility_name == "Harbor View Medical Center":
        weight *= 1.15
    return weight


def _complaint_profile(rng: random.Random, month: int, facility_name: str) -> ComplaintProfile:
    return _weighted_choice(
        rng,
        [(profile, _seasonal_weight(profile, month, facility_name)) for profile in COMPLAINTS],
    )  # type: ignore[return-value]


def _acuity_level(rng: random.Random, complaint: ComplaintProfile) -> int:
    if complaint.group_name in {"Respiratory Distress", "Infection and Sepsis", "Chest Pain and Cardiac"}:
        options = [(1, 0.08), (2, 0.24), (3, 0.38), (4, 0.22), (5, 0.08)]
    elif complaint.group_name in {"Wound and Laceration", "Orthopedic Injury"}:
        options = [(2, 0.06), (3, 0.24), (4, 0.42), (5, 0.28)]
    else:
        options = [(1, 0.03), (2, 0.16), (3, 0.4), (4, 0.29), (5, 0.12)]
    return _weighted_choice(rng, options)  # type: ignore[return-value]


def _arrival_mode(rng: random.Random, acuity_level: int, complaint_group: str) -> str:
    if acuity_level <= 2 or complaint_group in {"Respiratory Distress", "Chest Pain and Cardiac", "Infection and Sepsis"}:
        options = [("Ambulance", 0.48), ("Walk-in", 0.28), ("Transfer", 0.16), ("Wheelchair", 0.08)]
    elif complaint_group == "Behavioral Health":
        options = [("Walk-in", 0.42), ("Ambulance", 0.2), ("Police Escort", 0.22), ("Wheelchair", 0.16)]
    else:
        options = [("Walk-in", 0.64), ("Ambulance", 0.15), ("Wheelchair", 0.15), ("Transfer", 0.06)]
    return _weighted_choice(rng, options)  # type: ignore[return-value]


def _payer_plan(rng: random.Random, age: int, complaint_group: str) -> PayerPlanProfile:
    weighted_plans: list[tuple[PayerPlanProfile, float]] = []
    for item in PAYER_PLANS:
        weight = 1.0
        if age >= 65 and item.insurance_type == "Medicare":
            weight *= 3.2
        if age < 18 and item.insurance_type == "Medicaid":
            weight *= 1.9
        if complaint_group == "Orthopedic Injury" and item.insurance_type == "Workers Comp":
            weight *= 1.6
        if complaint_group == "Behavioral Health" and item.insurance_type in {"Medicaid", "Exchange"}:
            weight *= 1.25
        if 30 <= age < 65 and item.insurance_type == "Commercial":
            weight *= 1.9
        weighted_plans.append((item, weight))
    return _weighted_choice(rng, weighted_plans)  # type: ignore[return-value]


def _claim_status(rng: random.Random, payer_plan: PayerPlanProfile, total_charges: float, surgery_case_flag: bool) -> str:
    denied = 0.04 + payer_plan.denial_bias
    partial = 0.16 + max(0.0, payer_plan.denial_bias - 0.05)
    pending = 0.08 + (0.04 if surgery_case_flag else 0.0)
    paid = max(0.15, 1.0 - denied - partial - pending)
    return _weighted_choice(
        rng,
        [
            ("Paid", paid),
            ("Partial Paid", partial),
            ("Pending Review", pending),
            ("Denied", denied + (0.03 if total_charges > 14_000 else 0.0)),
        ],
    )  # type: ignore[return-value]


def _currency(value: float) -> float:
    return round(max(value, 0.0), 2)


def _format_bool(value: bool) -> str:
    return "Yes" if value else "No"


def _apply_small_data_drift(dataframe: pd.DataFrame, *, seed: int) -> pd.DataFrame:
    rng = random.Random(seed + 17)
    drifted = dataframe.copy()

    insurance_variants = {
        "Commercial": ("Commercial", "commercial", "COMMERCIAL"),
        "Medicare": ("Medicare", "medicare"),
        "Medicaid": ("Medicaid", "medicaid"),
        "Exchange": ("Exchange", "exchange"),
        "Self Pay": ("Self Pay", "self pay"),
        "Tricare": ("Tricare", "TRICARE"),
        "Workers Comp": ("Workers Comp", "workers comp"),
    }
    arrival_mode_variants = {
        "Walk-in": ("Walk-in", "Walk in", "walk-in"),
        "Ambulance": ("Ambulance", "AMBULANCE"),
        "Wheelchair": ("Wheelchair", "wheel chair"),
        "Transfer": ("Transfer", "TRANSFER"),
        "Police Escort": ("Police Escort", "police escort"),
    }
    claim_status_variants = {
        "Paid": ("Paid", "paid"),
        "Partial Paid": ("Partial Paid", "partial paid"),
        "Pending Review": ("Pending Review", "pending review"),
        "Denied": ("Denied", "denied"),
    }

    insurance_indexes = rng.sample(range(len(drifted)), k=max(24, int(len(drifted) * 0.025)))
    for index in insurance_indexes:
        base_value = str(drifted.at[index, "insurance_type"])
        drifted.at[index, "insurance_type"] = rng.choice(insurance_variants.get(base_value, (base_value,)))

    language_indexes = rng.sample(range(len(drifted)), k=max(20, int(len(drifted) * 0.02)))
    for index in language_indexes[: len(language_indexes) // 2]:
        drifted.at[index, "language"] = None
    for index in language_indexes[len(language_indexes) // 2 :]:
        drifted.at[index, "race"] = None

    blank_plan_indexes = rng.sample(range(len(drifted)), k=max(14, int(len(drifted) * 0.015)))
    for index in blank_plan_indexes:
        drifted.at[index, "plan_name"] = None

    arrival_drift_indexes = rng.sample(range(len(drifted)), k=max(18, int(len(drifted) * 0.018)))
    for index in arrival_drift_indexes:
        base_value = str(drifted.at[index, "arrival_mode"])
        drifted.at[index, "arrival_mode"] = rng.choice(arrival_mode_variants.get(base_value, (base_value,)))

    claim_drift_indexes = rng.sample(range(len(drifted)), k=max(18, int(len(drifted) * 0.018)))
    for index in claim_drift_indexes:
        base_value = str(drifted.at[index, "claim_status"])
        drifted.at[index, "claim_status"] = rng.choice(claim_status_variants.get(base_value, (base_value,)))

    review_missing_indexes = [
        index
        for index in rng.sample(range(len(drifted)), k=max(12, int(len(drifted) * 0.012)))
        if drifted.at[index, "left_without_being_seen_flag"] == "No"
    ]
    for index in review_missing_indexes[:10]:
        drifted.at[index, "provider_seen_datetime"] = pd.NaT

    outlier_indexes = rng.sample(range(len(drifted)), k=6)
    for index in outlier_indexes:
        drifted.at[index, "total_charges"] = _currency(float(drifted.at[index, "total_charges"]) * rng.uniform(2.8, 4.2))
        drifted.at[index, "allowed_amount"] = _currency(float(drifted.at[index, "allowed_amount"]) * rng.uniform(1.9, 2.6))
        drifted.at[index, "paid_amount"] = _currency(float(drifted.at[index, "paid_amount"]) * rng.uniform(1.5, 2.2))
        drifted.at[index, "bal_amt"] = _currency(float(drifted.at[index, "total_charges"]) - float(drifted.at[index, "paid_amount"]))

    return drifted


def build_healthcare_showcase_dataframe(*, rows: int = SHOWCASE_ROW_COUNT, seed: int = SHOWCASE_SEED) -> pd.DataFrame:
    rng = random.Random(seed)

    patient_count = 760
    patients: list[dict[str, object]] = []
    for index in range(patient_count):
        age = _weighted_choice(
            rng,
            [
                (rng.randint(8, 17), 0.04),
                (rng.randint(18, 29), 0.16),
                (rng.randint(30, 44), 0.24),
                (rng.randint(45, 59), 0.24),
                (rng.randint(60, 74), 0.2),
                (rng.randint(75, 92), 0.12),
            ],
        )
        sex = _weighted_choice(rng, [("Female", 0.53), ("Male", 0.47)])
        language = _weighted_choice(rng, [("English", 0.72), ("Spanish", 0.16), ("Mandarin", 0.04), ("Vietnamese", 0.03), ("Tagalog", 0.03), ("Arabic", 0.02)])
        race = _weighted_choice(
            rng,
            [
                ("White", 0.42),
                ("Black or African American", 0.16),
                ("Asian", 0.13),
                ("Hispanic or Latino", 0.19),
                ("Two or More Races", 0.06),
                ("Other", 0.04),
            ],
        )
        ethnicity = "Hispanic or Latino" if race == "Hispanic or Latino" else _weighted_choice(
            rng,
            [("Not Hispanic or Latino", 0.75), ("Hispanic or Latino", 0.18), ("Declined", 0.07)],
        )
        patients.append(
            {
                "patient_id": f"PT-{200001 + index:06d}",
                "mrn": f"MRN-{8000001 + index:07d}",
                "sex": sex,
                "age": age,
                "age_band": _age_band(int(age)),
                "race": race,
                "ethnicity": ethnicity,
                "language": language,
            }
        )

    patient_indexes = list(range(patient_count)) + [rng.randrange(patient_count) for _ in range(max(0, rows - patient_count))]
    rng.shuffle(patient_indexes)

    records: list[dict[str, object]] = []
    for encounter_index in range(rows):
        patient = patients[patient_indexes[encounter_index]]
        year, month = _pick_month(rng)
        facility = _weighted_choice(
            rng,
            [
                (FACILITIES[0], 0.24),
                (FACILITIES[1], 0.21),
                (FACILITIES[2], 0.18),
                (FACILITIES[3], 0.18),
                (FACILITIES[4], 0.19),
            ],
        )
        complaint_profile = _complaint_profile(rng, month, facility.name)
        complaint = rng.choice(complaint_profile.complaints)
        acuity_level = _acuity_level(rng, complaint_profile)
        payer_plan = _payer_plan(rng, int(patient["age"]), complaint_profile.group_name)

        day = rng.randint(1, calendar.monthrange(year, month)[1])
        hour = _pick_shift_hour(rng)
        minute = rng.randint(0, 59)
        arrival_dt = datetime(year, month, day, hour, minute)
        shift_bucket = _shift_bucket(hour)
        weekend_flag = arrival_dt.weekday() >= 5
        arrival_mode = _arrival_mode(rng, acuity_level, complaint_profile.group_name)

        triage_minutes = rng.randint(3, 16) + (2 if arrival_mode == "Ambulance" else 0)
        triage_dt = arrival_dt + timedelta(minutes=triage_minutes)

        wait_minutes = rng.uniform(12, 38)
        wait_minutes += facility.wait_bias_minutes
        if shift_bucket == "Night":
            wait_minutes += facility.night_wait_bonus
        elif shift_bucket == "Evening":
            wait_minutes += facility.night_wait_bonus * 0.35
        if acuity_level == 1:
            wait_minutes -= 20
        elif acuity_level == 2:
            wait_minutes -= 12
        elif acuity_level == 4:
            wait_minutes += 10
        elif acuity_level == 5:
            wait_minutes += 18
        if complaint_profile.group_name in {"Respiratory Distress", "Fever and Flu", "Infection and Sepsis"} and month in {12, 1, 2}:
            wait_minutes += 8
        if complaint_profile.group_name == "Behavioral Health":
            wait_minutes += 12
        if facility.name == "Harbor View Medical Center" and shift_bucket == "Night":
            wait_minutes += 12
        wait_minutes = max(wait_minutes, 5)

        lwbs_probability = 0.01
        lwbs_probability += 0.08 if shift_bucket == "Night" else 0.0
        lwbs_probability += 0.06 if facility.name == "Harbor View Medical Center" else 0.0
        lwbs_probability += 0.05 if arrival_mode == "Walk-in" else 0.0
        lwbs_probability += 0.04 if acuity_level >= 4 else 0.0
        lwbs_probability += min(0.2, wait_minutes / 240.0)
        lwbs_probability -= 0.08 if acuity_level <= 2 else 0.0
        lwbs_probability = min(max(lwbs_probability, 0.005), 0.42)
        is_lwbs = rng.random() < lwbs_probability

        provider_seen_dt = arrival_dt + timedelta(minutes=_safe_int(wait_minutes))
        admit_probability = complaint_profile.admit_probability
        if facility.name == "Summit Regional Hospital" and complaint_profile.group_name in {
            "Respiratory Distress",
            "Chest Pain and Cardiac",
            "Infection and Sepsis",
        }:
            admit_probability += 0.08
        if int(patient["age"]) >= 75:
            admit_probability += 0.07
        if acuity_level <= 2:
            admit_probability += 0.09

        observation_probability = complaint_profile.observation_probability
        is_surgery_case = rng.random() < complaint_profile.surgery_probability
        is_admitted = False
        is_observation = False
        if not is_lwbs:
            draw = rng.random()
            is_admitted = draw < min(admit_probability, 0.82)
            if not is_admitted:
                is_observation = draw < min(admit_probability + observation_probability, 0.9)

        department = complaint_profile.department_hint
        if complaint_profile.department_hint == "Fast Track" and acuity_level <= 3 and not is_lwbs:
            department = "Emergency Department"
        if complaint_profile.group_name == "Behavioral Health":
            department = "Behavioral Health Hold"
        elif is_observation:
            department = "Observation Unit"
        elif is_surgery_case:
            department = "Short Stay Unit"
        elif acuity_level >= 4 and not is_admitted:
            department = "Fast Track"

        visit_type = "Observation" if is_observation else ("Short Stay" if is_surgery_case else "Emergency")
        bed_request_flag = is_admitted or (is_observation and complaint_profile.group_name in {"Chest Pain and Cardiac", "Respiratory Distress"})
        admit_dt = None
        boarding_minutes = 0
        left_without_being_seen_flag = is_lwbs

        if is_lwbs:
            discharge_disposition = "Left Without Being Seen"
            encounter_status = "Left Without Being Seen"
            treatment_minutes = rng.randint(20, 120)
            disposition_dt = arrival_dt + timedelta(minutes=treatment_minutes)
            discharge_dt = disposition_dt + timedelta(minutes=rng.randint(3, 15))
            provider_seen_dt = pd.NaT
            visit_type = "Emergency"
            bed_request_flag = False
        else:
            clinical_work_minutes = complaint_profile.base_los_minutes * rng.uniform(0.42, 0.76)
            if complaint_profile.group_name == "Behavioral Health":
                clinical_work_minutes += 130
            if is_surgery_case:
                clinical_work_minutes += 180
            if is_observation:
                clinical_work_minutes += 160
            if acuity_level <= 2:
                clinical_work_minutes += 90

            if is_admitted:
                discharge_disposition = _weighted_choice(
                    rng,
                    [("Admitted Inpatient", 0.84), ("Transferred Acute Care", 0.16)],
                )
                encounter_status = "Admitted"
                admit_dt = provider_seen_dt + timedelta(minutes=rng.randint(45, 170))
                boarding_minutes = _safe_int(
                    rng.uniform(55, 165)
                    + facility.boarding_bias_minutes
                    + (120 if facility.name == "Summit Regional Hospital" else 0)
                    + (45 if complaint_profile.group_name == "Behavioral Health" else 0)
                )
                disposition_dt = admit_dt + timedelta(minutes=rng.randint(10, 45))
                discharge_dt = disposition_dt + timedelta(minutes=boarding_minutes)
            elif is_observation:
                discharge_disposition = "Observation Completed"
                encounter_status = "Discharged"
                admit_dt = provider_seen_dt + timedelta(minutes=rng.randint(20, 85))
                boarding_minutes = _safe_int(
                    max(0.0, rng.uniform(10, 40) + (18 if facility.name == "Summit Regional Hospital" else 0))
                )
                disposition_dt = admit_dt + timedelta(minutes=_safe_int(clinical_work_minutes))
                discharge_dt = disposition_dt + timedelta(minutes=max(5, boarding_minutes))
            else:
                discharge_disposition = "Home"
                encounter_status = "Discharged"
                disposition_dt = provider_seen_dt + timedelta(minutes=_safe_int(clinical_work_minutes))
                discharge_dt = disposition_dt + timedelta(minutes=rng.randint(8, 28))

        surgery_service = None
        procedure_name = None
        if is_surgery_case:
            surgery_service = complaint_profile.surgery_service or _weighted_choice(
                rng,
                [("General Surgery", 0.45), ("Orthopedics", 0.32), ("Urology", 0.13), ("ENT", 0.1)],
            )
            if complaint_profile.procedures:
                procedure_name = rng.choice(complaint_profile.procedures)
            else:
                procedure_name = _weighted_choice(
                    rng,
                    [
                        ("Operative Evaluation", 0.35),
                        ("Short Stay Procedure Prep", 0.25),
                        ("Procedure Observation", 0.4),
                    ],
                )

        provider = rng.choice(PROVIDERS[facility.name])

        charge_multiplier = 1.0
        charge_multiplier += 0.28 if acuity_level <= 2 else 0.0
        charge_multiplier += 0.22 if is_observation else 0.0
        charge_multiplier += 0.55 if is_admitted else 0.0
        charge_multiplier += 0.75 if is_surgery_case else 0.0
        charge_multiplier += min(0.25, boarding_minutes / 900)
        charge_multiplier += 0.12 if complaint_profile.group_name == "Behavioral Health" else 0.0
        total_charges = complaint_profile.base_charge * charge_multiplier * rng.uniform(0.78, 1.26)
        if payer_plan.plan_name == "Silver Exchange 4500" and facility.name == "River Valley Hospital":
            total_charges *= 1.12
        allowed_amount = total_charges * payer_plan.allowed_ratio * rng.uniform(0.88, 1.04)
        claim_status = _claim_status(rng, payer_plan, total_charges, is_surgery_case)
        if claim_status == "Paid":
            paid_amount = allowed_amount * rng.uniform(0.92, 1.0)
        elif claim_status == "Partial Paid":
            paid_amount = allowed_amount * rng.uniform(0.46, 0.82)
        elif claim_status == "Pending Review":
            paid_amount = allowed_amount * rng.uniform(0.14, 0.42)
        else:
            paid_amount = allowed_amount * rng.uniform(0.0, 0.15)
        if payer_plan.plan_name == "Silver Exchange 4500" and claim_status in {"Partial Paid", "Denied"}:
            paid_amount *= 0.7
        bal_amt = max(total_charges - paid_amount, 0.0)
        denial_flag = claim_status == "Denied"

        records.append(
            {
                "encounter_id": f"ENC-{encounter_index + 1:05d}",
                "patient_id": patient["patient_id"],
                "mrn": patient["mrn"],
                "fin_nbr": f"FIN-{600000 + encounter_index:06d}",
                "encounter_date": arrival_dt.date(),
                "arrival_datetime": arrival_dt,
                "triage_datetime": triage_dt,
                "provider_seen_datetime": provider_seen_dt,
                "admit_datetime": admit_dt if admit_dt is not None else pd.NaT,
                "disposition_datetime": disposition_dt,
                "discharge_datetime": discharge_dt,
                "facility": facility.name,
                "department": department,
                "visit_type": visit_type,
                "encounter_status": encounter_status,
                "arrival_mode": arrival_mode,
                "acuity_level": acuity_level,
                "chief_complaint": complaint,
                "chief_complaint_group": complaint_profile.group_name,
                "discharge_disposition": discharge_disposition,
                "weekend_flag": _format_bool(weekend_flag),
                "shift_bucket": shift_bucket,
                "sex": patient["sex"],
                "age": patient["age"],
                "age_band": patient["age_band"],
                "race": patient["race"],
                "ethnicity": patient["ethnicity"],
                "language": patient["language"],
                "patient_zip_prefix": str(rng.choice(facility.zip_prefixes)),
                "prov_id": provider[0],
                "prov_nm": provider[1],
                "surgery_case_flag": _format_bool(is_surgery_case),
                "surgery_service": surgery_service,
                "procedure_name": procedure_name,
                "insurance_type": payer_plan.insurance_type,
                "plan_name": payer_plan.plan_name,
                "total_charges": _currency(total_charges),
                "allowed_amount": _currency(allowed_amount),
                "paid_amount": _currency(paid_amount),
                "bal_amt": _currency(bal_amt),
                "claim_status": claim_status,
                "denial_flag": _format_bool(denial_flag),
                "boarding_minutes": _safe_int(boarding_minutes),
                "left_without_being_seen_flag": _format_bool(left_without_being_seen_flag),
                "bed_request_flag": _format_bool(bed_request_flag),
            }
        )

    dataframe = pd.DataFrame.from_records(records, columns=COLUMN_ORDER)
    return _apply_small_data_drift(dataframe, seed=seed)


def build_showcase_notes(dataframe: pd.DataFrame, *, dataset_name: str = "healthcare_showcase_1000.xlsx") -> str:
    frame = dataframe.copy()
    frame["insurance_type"] = frame["insurance_type"].astype(str).str.strip().str.title()
    frame["plan_name"] = frame["plan_name"].fillna("Unknown Plan")
    provider_wait = (pd.to_datetime(frame["provider_seen_datetime"], errors="coerce") - pd.to_datetime(frame["arrival_datetime"], errors="coerce")).dt.total_seconds() / 60.0
    los_minutes = (pd.to_datetime(frame["discharge_datetime"], errors="coerce") - pd.to_datetime(frame["arrival_datetime"], errors="coerce")).dt.total_seconds() / 60.0
    admitted_mask = frame["discharge_disposition"].isin(["Admitted Inpatient", "Transferred Acute Care"])
    non_lwbs_mask = frame["left_without_being_seen_flag"].astype(str).str.lower().eq("no")

    wait_summary = (
        frame.loc[non_lwbs_mask]
        .assign(time_to_provider_minutes=provider_wait[non_lwbs_mask])
        .groupby(["facility", "shift_bucket"], dropna=False)["time_to_provider_minutes"]
        .mean()
        .sort_values(ascending=False)
        .head(3)
    )
    boarding_summary = (
        frame.loc[admitted_mask]
        .groupby("facility", dropna=False)["boarding_minutes"]
        .mean()
        .sort_values(ascending=False)
        .head(3)
    )
    payer_summary = (
        frame.loc[frame["plan_name"] != "Unknown Plan"]
        .assign(denied=frame.loc[frame["plan_name"] != "Unknown Plan", "denial_flag"].astype(str).str.lower().eq("yes").astype(int))
        .groupby(["insurance_type", "plan_name"], dropna=False)
        .agg(avg_balance=("bal_amt", "mean"), denial_rate=("denied", "mean"))
        .sort_values(["avg_balance", "denial_rate"], ascending=False)
        .head(3)
    )
    lwbs_summary = (
        frame.assign(lwbs=frame["left_without_being_seen_flag"].astype(str).str.lower().eq("yes").astype(int))
        .groupby(["facility", "shift_bucket"], dropna=False)
        .agg(lwbs_rate=("lwbs", "mean"))
        .sort_values("lwbs_rate", ascending=False)
        .head(3)
    )
    respiratory_volume = (
        frame.loc[frame["chief_complaint_group"].isin(["Respiratory Distress", "Fever and Flu", "Infection and Sepsis"])]
        .groupby(frame["encounter_date"].apply(lambda value: value.strftime("%Y-%m")))
        .size()
        .sort_values(ascending=False)
        .head(3)
    )
    high_los_group = (
        frame.loc[non_lwbs_mask]
        .assign(los_minutes=los_minutes[non_lwbs_mask])
        .groupby("chief_complaint_group", dropna=False)["los_minutes"]
        .mean()
        .sort_values(ascending=False)
        .head(3)
    )

    def _render_series(items: pd.Series, formatter: str) -> str:
        lines: list[str] = []
        for key, value in items.items():
            if isinstance(key, tuple):
                label = " / ".join(str(part) for part in key)
            else:
                label = str(key)
            lines.append(formatter.format(label=label, value=value))
        return "\n".join(lines)

    return f"""# Healthcare Showcase Dataset

## Dataset
- File: `{dataset_name}`
- Grain: one row per ED, observation, or short-stay encounter
- Rows: {len(frame)}
- Columns: {len(frame.columns)}
- Deterministic seed: `{SHOWCASE_SEED}`

## Why this workbook exists
This sample is designed to showcase the strongest path through Modules 1 to 4:
- clear encounter timing fields for LOS, triage delay, and time-to-provider
- operational stress patterns by facility and shift
- revenue-cycle differences by payer and plan
- enough dimensional structure to support comparison, composition, distribution, and process visuals
- mild repair friction without compromising report quality

## Planted stories
### Highest wait-time combinations
{_render_series(wait_summary, "- {label}: {value:.1f} average minutes to provider")}

### Highest admitted boarding pressure
{_render_series(boarding_summary, "- {label}: {value:.1f} average boarding minutes")}

### Highest balance and denial burden
{_render_series(payer_summary["avg_balance"], "- {label}: ${value:,.0f} average balance")}
{_render_series(payer_summary["denial_rate"], "- {label}: {value:.1%} denial rate")}

### Highest LWBS combinations
{_render_series(lwbs_summary["lwbs_rate"], "- {label}: {value:.1%} LWBS rate")}

### Highest seasonal respiratory months
{_render_series(respiratory_volume, "- {label}: {value:.0f} respiratory-related encounters")}

### Longest-stay complaint groups
{_render_series(high_los_group, "- {label}: {value:.1f} average LOS minutes")}

## Suggested showcase questions
- How long are patients staying overall, and which facilities are carrying the longest stays?
- Which facilities and shifts are driving the longest time-to-provider delays?
- Which chief complaint groups drive the most encounters, and what dispositions follow each group?
- Which payer-plan combinations are driving the largest balance and denial burden?
- Where are boarding delays creating the biggest bottlenecks for admitted patients?
- Which encounter patterns are most associated with patients leaving without being seen?

## Deliberate Module 2 repair friction
- small casing and synonym drift in `insurance_type`, `arrival_mode`, and `claim_status`
- light missingness in `language`, `race`, and a small subset of `plan_name`
- provider timestamps missing on all LWBS rows plus a small review subset
- a few high-charge outliers
"""


def _style_workbook(path: Path) -> None:
    workbook = load_workbook(path)
    worksheet = workbook.active
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions

    header_fill = PatternFill(fill_type="solid", fgColor="1E6A64")
    header_font = Font(color="FFFFFF", bold=True)
    currency_columns = {"AK", "AL", "AM", "AN"}
    datetime_columns = {"F", "G", "H", "I", "J", "K"}
    date_columns = {"E"}
    integer_columns = {"Q", "AO"}

    for cell in worksheet[1]:
        cell.fill = header_fill
        cell.font = header_font

    for column_index, column_cells in enumerate(worksheet.columns, start=1):
        column_letter = get_column_letter(column_index)
        preview_cells = list(column_cells[:50])
        max_length = max(len(str(cell.value or "")) for cell in preview_cells) if preview_cells else 12
        worksheet.column_dimensions[column_letter].width = min(max(max_length + 2, 12), 28)
        for cell in list(column_cells)[1:]:
            if column_letter in currency_columns:
                cell.number_format = '$#,##0.00;[Red]($#,##0.00)'
            elif column_letter in datetime_columns:
                cell.number_format = "yyyy-mm-dd hh:mm"
            elif column_letter in date_columns:
                cell.number_format = "yyyy-mm-dd"
            elif column_letter in integer_columns:
                cell.number_format = "0"

    workbook.save(path)


def write_healthcare_showcase_artifacts(
    *,
    output_xlsx: Path,
    output_csv: Path | None = None,
    output_notes: Path | None = None,
    rows: int = SHOWCASE_ROW_COUNT,
    seed: int = SHOWCASE_SEED,
) -> pd.DataFrame:
    dataframe = build_healthcare_showcase_dataframe(rows=rows, seed=seed)

    output_xlsx.parent.mkdir(parents=True, exist_ok=True)
    dataframe.to_excel(output_xlsx, sheet_name="healthcare_showcase_1000", index=False)
    _style_workbook(output_xlsx)

    if output_csv is not None:
        output_csv.parent.mkdir(parents=True, exist_ok=True)
        csv_frame = dataframe.copy()
        for column in ("encounter_date", "arrival_datetime", "triage_datetime", "provider_seen_datetime", "admit_datetime", "disposition_datetime", "discharge_datetime"):
            if column in csv_frame.columns:
                csv_frame[column] = pd.to_datetime(csv_frame[column], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")
        csv_frame["encounter_date"] = pd.to_datetime(dataframe["encounter_date"], errors="coerce").dt.strftime("%Y-%m-%d")
        csv_frame.to_csv(output_csv, index=False)

    if output_notes is not None:
        output_notes.parent.mkdir(parents=True, exist_ok=True)
        output_notes.write_text(build_showcase_notes(dataframe, dataset_name=output_xlsx.name), encoding="utf-8")

    return dataframe
