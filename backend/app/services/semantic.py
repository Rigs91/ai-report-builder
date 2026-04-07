from __future__ import annotations

import re

import polars as pl

from app.models.contracts import (
    DatasetProfile,
    DerivedMetricDefinition,
    KPIRegistryCandidate,
    MetricAggregation,
    MetricAggregationFamily,
    MetricEligibility,
    ReadinessDecision,
    ResidualRiskSummary,
    SemanticPack,
    SemanticField,
    SemanticBenchmarkPolicy,
    SemanticModel,
    WorkingLayerSummary,
)
from app.services import semantic_pack as semantic_pack_service


def _normalized_name(name: str) -> str:
    return name.strip().lower()


def _business_name(name: str) -> str:
    return name.replace("_", " ").replace("-", " ").title()


_FIELD_TOKEN_EXPANSIONS = {
    "acct": "account",
    "admit": "admission",
    "arr": "arrival",
    "bal": "balance",
    "cd": "code",
    "dept": "department",
    "disp": "disposition",
    "dsch": "discharge",
    "dt": "date",
    "dttm": "datetime",
    "ed": "emergency department",
    "enc": "encounter",
    "los": "length of stay",
    "md": "provider",
    "min": "minutes",
    "nm": "name",
    "prov": "provider",
    "seen": "seen",
    "stat": "status",
    "triage": "triage",
    "wait": "wait",
}

_DERIVED_ROLE_ALIASES: dict[str, list[str]] = {
    "arrival_time": [
        "arrival datetime",
        "arrival time",
        "arrival at",
        "ed arrival datetime",
        "admission datetime",
        "admit datetime",
    ],
    "provider_seen_time": [
        "provider seen datetime",
        "provider first seen datetime",
        "provider contact datetime",
        "first provider datetime",
        "seen by provider datetime",
        "md seen datetime",
        "provider time",
    ],
    "triage_time": [
        "triage datetime",
        "triage time",
        "triaged datetime",
        "first triage datetime",
    ],
    "discharge_time": [
        "discharge datetime",
        "discharge time",
        "disposition datetime",
        "disposition time",
        "departure datetime",
        "depart datetime",
        "ed departure datetime",
    ],
    "disposition_status": [
        "discharge disposition",
        "encounter disposition",
        "visit disposition",
        "disposition",
        "status",
    ],
    "actual_amount": [
        "actual amount",
        "actual spend",
        "actual cost",
        "actuals",
    ],
    "budget_amount": [
        "budget amount",
        "budgeted amount",
        "budget spend",
        "budget",
    ],
    "forecast_amount": [
        "forecast amount",
        "forecasted amount",
        "latest forecast",
        "forecast",
    ],
    "actual_resolution_hours": [
        "actual hours",
        "actual resolution hours",
        "resolution hours",
        "resolution time",
        "actual duration",
    ],
    "sla_target_hours": [
        "sla target hours",
        "sla hours",
        "sla target",
        "target hours",
        "service level target hours",
    ],
    "ticket_status": [
        "status",
        "incident status",
        "ticket status",
        "queue status",
        "state",
    ],
    "opened_time": [
        "opened at",
        "opened datetime",
        "opened date",
        "created at",
        "created datetime",
        "open time",
    ],
    "closed_time": [
        "closed at",
        "closed datetime",
        "closed date",
        "resolved at",
        "resolved datetime",
        "close time",
    ],
    "period_time": [
        "month",
        "period",
        "fiscal month",
        "reporting month",
        "date",
    ],
}


def _field_aliases(name: str) -> set[str]:
    aliases = {
        name,
        name.replace("_", " "),
        _business_name(name).lower(),
    }
    tokens = [token for token in name.lower().split("_") if token]
    if tokens:
        expanded = " ".join(_FIELD_TOKEN_EXPANSIONS.get(token, token) for token in tokens)
        aliases.add(expanded)
        aliases.add(expanded.replace("datetime", "date time"))
    return {alias for alias in aliases if alias}


def _normalized_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.strip().lower()).strip()


def _dedupe_text(items: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in items if item))


def _aggregation_from_text(value: str | None) -> MetricAggregation | None:
    normalized = _normalized_text(value or "")
    if not normalized:
        return None
    if any(token in normalized for token in ("avg", "average", "mean")):
        return "average"
    if "median" in normalized:
        return "median"
    if any(token in normalized for token in ("share", "rate", "ratio", "percent", "percentage")):
        return "share"
    if "count" in normalized:
        return "count"
    if any(token in normalized for token in ("sum", "total")):
        return "sum"
    return None


def _role_match_score(field_name: str, role_aliases: list[str]) -> int:
    normalized_aliases = {_normalized_text(alias) for alias in _field_aliases(field_name)}
    score = 0
    for phrase in role_aliases:
        normalized_phrase = _normalized_text(phrase)
        if not normalized_phrase:
            continue
        if normalized_phrase in normalized_aliases:
            score = max(score, 120)
            continue
        phrase_tokens = set(normalized_phrase.split())
        for alias in normalized_aliases:
            alias_tokens = set(alias.split())
            overlap = phrase_tokens & alias_tokens
            if overlap:
                token_score = len(overlap) * 18
                if phrase_tokens <= alias_tokens or alias_tokens <= phrase_tokens:
                    token_score += 20
                score = max(score, token_score)
                if normalized_phrase in alias or alias in normalized_phrase:
                    score = max(score, token_score + 12)
    return score


def _best_role_field(field_names: list[str], role_name: str, *, exclude: set[str] | None = None) -> str | None:
    role_aliases = _DERIVED_ROLE_ALIASES.get(role_name, [])
    blocked = exclude or set()
    best_field: str | None = None
    best_score = 0
    for field_name in field_names:
        if field_name in blocked:
            continue
        score = _role_match_score(field_name, role_aliases)
        if score > best_score:
            best_field = field_name
            best_score = score
    return best_field if best_score >= 30 else None


def _confidence_for_fields(*field_names: str) -> str:
    exactish = 0
    for field_name in field_names:
        lowered = field_name.lower()
        if any(
            token in lowered
            for token in (
                "arrival",
                "admit",
                "triage",
                "discharge",
                "disposition",
                "provider",
                "seen",
                "depart",
                "actual",
                "budget",
                "forecast",
                "amount",
                "variance",
                "spend",
                "cost",
            )
        ):
            exactish += 1
    if exactish >= len(field_names):
        return "high"
    if exactish:
        return "medium"
    return "low"


def _append_derived_metric(
    items: list[DerivedMetricDefinition],
    *,
    metric_id: str,
    title: str,
    description: str,
    formula_kind: str,
    formula_hint: str,
    source_field_map: dict[str, str],
    required_roles: list[str],
    supported_domains: list[str],
    question_aliases: list[str],
    unit: str | None,
    aggregation: str,
    time_field: str | None,
    ambiguity_notes: list[str] | None = None,
    exclusion_rules: list[str] | None = None,
    match_values: list[str] | None = None,
) -> None:
    confidence = _confidence_for_fields(*source_field_map.values())
    items.append(
        DerivedMetricDefinition(
            metric_id=metric_id,
            title=title,
            description=description,
            formula_kind=formula_kind,  # type: ignore[arg-type]
            formula_hint=formula_hint,
            source_fields=list(source_field_map.values()),
            source_field_map=source_field_map,
            required_roles=required_roles,
            supported_domains=supported_domains,
            question_aliases=question_aliases,
            match_values=match_values or [],
            confidence=confidence,  # type: ignore[arg-type]
            unit=unit,
            aggregation=aggregation,
            time_field=time_field,
            ambiguity_notes=ambiguity_notes or [],
            exclusion_rules=exclusion_rules
            or [
                "Exclude rows where required source fields are null or blank.",
            ],
        )
    )


def _concept_alias_map(
    dimensions: list[SemanticField],
    measures: list[SemanticField],
    time_fields: list[SemanticField],
    derived_metrics: list[DerivedMetricDefinition],
) -> dict[str, list[str]]:
    aliases: dict[str, list[str]] = {}
    for field in [*dimensions, *measures, *time_fields]:
        values = sorted({_normalized_text(alias) for alias in [field.name, field.business_name, *field.aliases] if alias})
        if values:
            aliases[field.name] = values
    for metric in derived_metrics:
        values = sorted(
            {
                _normalized_text(alias)
                for alias in [metric.metric_id, metric.title, *metric.question_aliases, *metric.match_values]
                if alias
            }
        )
        if values:
            aliases[metric.metric_id] = values
    return aliases


def _benchmark_policies(
    entity_name: str,
    measures: list[SemanticField],
    derived_metrics: list[DerivedMetricDefinition],
) -> list[SemanticBenchmarkPolicy]:
    policies: list[SemanticBenchmarkPolicy] = []
    if entity_name == "healthcare_encounter":
        policy_map = {
            "avg_time_to_provider": (
                "service_level",
                "Operational wait-time thresholds can use service-level or facility-level targets for green/yellow/red status.",
                "Prefer the facility or department service-level target when rendering KPI benchmark visuals.",
                "available",
                30.0,
                0.0,
                45.0,
            ),
            "avg_time_to_triage": (
                "service_level",
                "Triage delay thresholds can use operational service-level targets for traffic-light or bullet-style KPI views.",
                "Prefer the triage service target when rendering KPI benchmark visuals.",
                "available",
                10.0,
                0.0,
                15.0,
            ),
            "ed_length_of_stay": (
                "throughput",
                "LOS benchmarks can use throughput targets or observation-stay thresholds for KPI benchmark visuals.",
                "Prefer encounter-type-specific LOS targets when available.",
                "available",
                240.0,
                0.0,
                360.0,
            ),
            "left_without_being_seen_rate": (
                "quality",
                "LWBS rate supports threshold-based quality signaling because the metric is already a bounded rate.",
                "Prefer a facility-level LWBS target or threshold band.",
                "available",
                0.02,
                0.0,
                0.03,
            ),
        }
        for metric in derived_metrics:
            if metric.metric_id not in policy_map:
                continue
            family, rationale, target_hint, status, target_value, lower_bound_value, upper_bound_value = policy_map[metric.metric_id]
            policies.append(
                SemanticBenchmarkPolicy(
                    metric_key=metric.metric_id,
                    metric_label=metric.title,
                    benchmark_family=family,
                    status=status,  # type: ignore[arg-type]
                    target_hint=target_hint,
                    target_value=target_value,
                    lower_bound_value=lower_bound_value,
                    upper_bound_value=upper_bound_value,
                    rationale=rationale,
                )
            )
        for field in measures:
            lowered = field.name.lower()
            if "boarding" in lowered:
                policies.append(
                    SemanticBenchmarkPolicy(
                        metric_key=field.name,
                        metric_label=field.business_name,
                        benchmark_family="throughput",
                        status="available",
                        target_hint="Prefer facility or service-level boarding thresholds before using traffic-light presentation.",
                        rationale="Boarding minutes can support threshold-based operational signaling when a service benchmark is available.",
                    )
                )
            elif "denial" in lowered:
                policies.append(
                    SemanticBenchmarkPolicy(
                        metric_key=field.name,
                        metric_label=field.business_name,
                        benchmark_family="revenue_cycle",
                        status="needs_input",
                        target_hint="Define whether the benchmark should be denial count, denial rate, or denied dollars first.",
                        rationale="Denial-related fields often need an explicit rate or dollar-denial policy before benchmark visuals are defensible.",
                    )
                )
    return policies


def _derived_metric_candidates(
    profile: DatasetProfile,
    dimensions: list[SemanticField],
    measures: list[SemanticField],
    time_fields: list[SemanticField],
) -> list[DerivedMetricDefinition]:
    entity_name = _entity_name(profile)
    items: list[DerivedMetricDefinition] = []

    if entity_name == "healthcare_encounter":
        time_names = [field.name for field in time_fields]
        dimension_names = [field.name for field in dimensions]
        arrival_field = _best_role_field(time_names, "arrival_time")
        provider_seen_field = _best_role_field(time_names, "provider_seen_time", exclude={arrival_field} if arrival_field else None)
        triage_field = _best_role_field(time_names, "triage_time", exclude={arrival_field} if arrival_field else None)
        discharge_field = _best_role_field(time_names, "discharge_time", exclude={arrival_field} if arrival_field else None)
        disposition_field = _best_role_field(dimension_names, "disposition_status")

        if arrival_field and provider_seen_field:
            _append_derived_metric(
                items,
                metric_id="avg_time_to_provider",
                title="Average Time to Provider",
                description="Average minutes from patient arrival to first provider contact.",
                formula_kind="datetime_diff_minutes",
                formula_hint=f"average_minutes({provider_seen_field} - {arrival_field})",
                source_field_map={"start_time": arrival_field, "end_time": provider_seen_field},
                required_roles=["arrival_time", "provider_seen_time"],
                supported_domains=["healthcare"],
                question_aliases=[
                    "how long are patients waiting in the ed",
                    "ed wait time",
                    "time to provider",
                    "how long before patients are seen",
                ],
                unit="minutes",
                aggregation="average",
                time_field=arrival_field,
                exclusion_rules=[
                    "Exclude rows where arrival or provider-seen timestamps are missing.",
                    "Exclude rows where provider-seen time is earlier than arrival.",
                ],
            )
        if arrival_field and triage_field:
            _append_derived_metric(
                items,
                metric_id="avg_time_to_triage",
                title="Average Time to Triage",
                description="Average minutes from patient arrival to triage.",
                formula_kind="datetime_diff_minutes",
                formula_hint=f"average_minutes({triage_field} - {arrival_field})",
                source_field_map={"start_time": arrival_field, "end_time": triage_field},
                required_roles=["arrival_time", "triage_time"],
                supported_domains=["healthcare"],
                question_aliases=["time to triage", "triage wait time", "how long until triage"],
                unit="minutes",
                aggregation="average",
                time_field=arrival_field,
                exclusion_rules=[
                    "Exclude rows where arrival or triage timestamps are missing.",
                    "Exclude rows where triage time is earlier than arrival.",
                ],
            )
        if arrival_field and discharge_field:
            _append_derived_metric(
                items,
                metric_id="ed_length_of_stay",
                title="ED Length of Stay",
                description="Average minutes from arrival to discharge.",
                formula_kind="datetime_diff_minutes",
                formula_hint=f"average_minutes({discharge_field} - {arrival_field})",
                source_field_map={"start_time": arrival_field, "end_time": discharge_field},
                required_roles=["arrival_time", "discharge_time"],
                supported_domains=["healthcare"],
                question_aliases=[
                    "ed length of stay",
                    "length of stay in the ed",
                    "time in ed",
                    "how long are encounters lasting",
                    "how long are patients staying overall",
                    "overall patient stay duration",
                ],
                unit="minutes",
                aggregation="average",
                time_field=arrival_field,
                exclusion_rules=[
                    "Exclude rows where arrival or discharge timestamps are missing.",
                    "Exclude rows where discharge time is earlier than arrival.",
                ],
            )
        if disposition_field:
            _append_derived_metric(
                items,
                metric_id="left_without_being_seen_rate",
                title="Left Without Being Seen Rate",
                description="Share of encounters with a disposition indicating the patient left before provider evaluation.",
                formula_kind="categorical_share",
                formula_hint=f"share_of_rows({disposition_field} in ['left without being seen', 'lwbs'])",
                source_field_map={"status_field": disposition_field},
                required_roles=["disposition_status"],
                supported_domains=["healthcare"],
                question_aliases=["left without being seen rate", "lwbs rate", "patients leaving before being seen"],
                match_values=["left without being seen", "lwbs"],
                unit="percent",
                aggregation="share",
                time_field=arrival_field,
                exclusion_rules=[
                    "Exclude rows where disposition is missing or blank.",
                ],
            )

    if entity_name == "incident_operations":
        measure_names = [field.name for field in measures]
        dimension_names = [field.name for field in dimensions]
        time_names = [field.name for field in time_fields]
        actual_field = _best_role_field(measure_names, "actual_resolution_hours")
        target_field = _best_role_field(measure_names, "sla_target_hours", exclude={actual_field} if actual_field else None)
        status_field = _best_role_field(dimension_names, "ticket_status")
        opened_field = _best_role_field(time_names, "opened_time")
        closed_field = _best_role_field(time_names, "closed_time", exclude={opened_field} if opened_field else None)

        if actual_field and target_field:
            _append_derived_metric(
                items,
                metric_id="sla_breach_rate",
                title="SLA Breach Rate",
                description="Share of incidents where actual resolution hours exceeded the SLA target hours.",
                formula_kind="numeric_greater_than_share",
                formula_hint=f"share_of_rows({actual_field} > {target_field})",
                source_field_map={"left_operand": actual_field, "right_operand": target_field},
                required_roles=["actual_resolution_hours", "sla_target_hours"],
                supported_domains=["operations"],
                question_aliases=[
                    "sla breach rate",
                    "sla breach risk",
                    "where is sla breach risk highest",
                    "sla risk",
                    "breach risk",
                    "incidents breaching sla",
                    "violating sla",
                ],
                unit="percent",
                aggregation="share",
                time_field=opened_field or closed_field,
                ambiguity_notes=[
                    "This metric treats an incident as breached when actual resolution hours exceed the SLA target hours with no grace period.",
                ],
                exclusion_rules=[
                    "Exclude rows where actual or SLA target hours are missing or non-numeric.",
                ],
            )

        if status_field:
            _append_derived_metric(
                items,
                metric_id="open_incident_count",
                title="Open Incident Count",
                description="Count of incidents that are still open or actively in progress.",
                formula_kind="categorical_share",
                formula_hint=f"count_rows({status_field} in ['open', 'in progress', 'pending', 'on hold', 'reopened'])",
                source_field_map={"status_field": status_field},
                required_roles=["ticket_status"],
                supported_domains=["operations"],
                question_aliases=[
                    "open incident count",
                    "open incidents",
                    "current backlog",
                    "incident backlog",
                    "open incident load",
                    "which queue needs the most attention",
                ],
                match_values=["open", "in progress", "pending", "on hold", "reopened"],
                unit="incidents",
                aggregation="sum",
                time_field=opened_field or closed_field,
                ambiguity_notes=[
                    "Open backlog treats open, in progress, pending, on hold, and reopened as active incident states.",
                ],
                exclusion_rules=[
                    "Exclude rows where status is missing or blank.",
                ],
            )

    if entity_name == "finance_variance":
        measure_names = [field.name for field in measures]
        time_names = [field.name for field in time_fields]
        actual_field = _best_role_field(measure_names, "actual_amount")
        budget_field = _best_role_field(measure_names, "budget_amount", exclude={actual_field} if actual_field else None)
        forecast_field = _best_role_field(measure_names, "forecast_amount", exclude={actual_field} if actual_field else None)
        period_field = _best_role_field(time_names, "period_time")

        if actual_field and budget_field:
            _append_derived_metric(
                items,
                metric_id="budget_variance",
                title="Budget Variance",
                description="Net difference between actual spend and budget across the selected scope.",
                formula_kind="numeric_difference",
                formula_hint=f"sum({actual_field} - {budget_field})",
                source_field_map={"minuend": actual_field, "subtrahend": budget_field},
                required_roles=["actual_amount", "budget_amount"],
                supported_domains=["finance"],
                question_aliases=[
                    "budget variance",
                    "largest budget variance",
                    "over budget",
                    "under budget",
                    "cost centers over budget",
                ],
                unit="USD",
                aggregation="sum",
                time_field=period_field,
                ambiguity_notes=[
                    "Positive values indicate spend above budget; negative values indicate spend below budget.",
                ],
                exclusion_rules=[
                    "Exclude rows where actual or budget values are missing or cannot be parsed as numbers.",
                ],
            )
        if actual_field and forecast_field:
            _append_derived_metric(
                items,
                metric_id="forecast_variance",
                title="Forecast Variance",
                description="Net difference between actual spend and forecast across the selected scope.",
                formula_kind="numeric_difference",
                formula_hint=f"sum({actual_field} - {forecast_field})",
                source_field_map={"minuend": actual_field, "subtrahend": forecast_field},
                required_roles=["actual_amount", "forecast_amount"],
                supported_domains=["finance"],
                question_aliases=[
                    "forecast variance",
                    "forecast risk",
                    "budget forecast risk",
                    "largest forecast variance",
                    "where forecast is diverging",
                ],
                unit="USD",
                aggregation="sum",
                time_field=period_field,
                ambiguity_notes=[
                    "Positive values indicate spend above forecast; negative values indicate spend below forecast.",
                ],
                exclusion_rules=[
                    "Exclude rows where actual or forecast values are missing or cannot be parsed as numbers.",
                ],
            )
    return items


def _entity_name(profile: DatasetProfile) -> str:
    if profile.resolved_entity and (
        profile.resolved_domain == "healthcare"
        or profile.resolved_entity in {"healthcare_encounter", "healthcare_utilization"}
    ):
        return profile.resolved_entity
    if profile.extract_family == "encounter_revenue_cycle":
        return "healthcare_utilization"
    if profile.extract_family in {"encounter_adt", "encounter_clinical_summary"}:
        return "healthcare_encounter"
    primary = profile.domain_hypothesis_labels[0] if profile.domain_hypothesis_labels else profile.dataset_name
    mapping = {
        "sales": "sales_performance",
        "operations": "incident_operations",
        "healthcare": "healthcare_utilization",
        "finance": "finance_variance",
        "feedback": "survey_feedback",
        "commercial performance": "sales_performance",
        "service management": "incident_operations",
        "incident response": "incident_operations",
        "generic operations": "generic_record_set",
        "unknown domain": "generic_record_set",
    }
    return mapping.get(primary, profile.dataset_name.strip().lower().replace(" ", "_"))


def _semantic_role_for_field(field_name: str, semantic_role: str) -> str:
    lowered = _normalized_name(field_name)
    if lowered.endswith(("_dttm", "_datetime", "_date", "_dt")):
        return "time"
    if semantic_role == "measure" and (
        lowered.endswith(("_cd", "_code", "_id", "_nbr", "_mrn"))
        or lowered in {"zip_cd", "px_cd", "fin_nbr", "csn", "prov_id", "ord_id"}
    ):
        return "dimension"
    return semantic_role


def _field_metric_semantics(
    field_name: str,
    role: str,
) -> tuple[MetricAggregationFamily, list[MetricAggregation], MetricAggregation | None, MetricEligibility, bool]:
    lowered = _normalized_name(field_name)
    if role in {"identifier", "dimension", "text"}:
        family: MetricAggregationFamily = "identifier_like" if role == "identifier" else "non_aggregatable"
        return family, [], None, "disallowed", False
    if role == "time":
        return "non_aggregatable", [], None, "disallowed", False

    if any(token in lowered for token in ("mrn", "patient_id", "encounter_id", "account", "acct", "zip", "postal")):
        return "identifier_like", [], None, "disallowed", False

    if "age" in lowered:
        return "distribution_attribute", ["average", "median"], "average", "restricted", True
    if any(token in lowered for token in ("duration", "length_of_stay", "los", "wait", "minutes", "minute", "hours", "hour")):
        return "duration_metric", ["average", "median"], "average", "eligible", False
    if any(token in lowered for token in ("rate", "ratio", "pct", "percent", "share")):
        return "rate_metric", ["average", "share"], "average", "eligible", False
    if any(token in lowered for token in ("amount", "amt", "charge", "charges", "balance", "bal", "cost", "spend", "revenue", "paid", "allowed")):
        return "additive_measure", ["sum", "average"], "sum", "eligible", False
    if any(token in lowered for token in ("score", "heart_rate", "pulse", "temp", "spo2", "weight", "height", "bmi", "a1c")):
        return "average_candidate", ["average", "median"], "average", "eligible", False
    return "average_candidate", ["average", "median"], "average", "eligible", False


def _append_kpi_candidate(
    items: list[KPIRegistryCandidate],
    *,
    name: str,
    description: str,
    source_fields: list[str],
) -> None:
    items.append(
        KPIRegistryCandidate(
            name=name,
            description=description,
            formula_hint=f"derived_from({', '.join(source_fields)})" if source_fields else "count_rows()",
            source_fields=source_fields,
            confidence="medium",
        )
    )


def _semantic_pack_kpi_candidates(
    pack: SemanticPack,
    *,
    available_fields: list[str],
    relevant_object_names: set[str],
) -> list[KPIRegistryCandidate]:
    candidates: list[KPIRegistryCandidate] = []
    for item in pack.governed_kpis:
        if item.semantic_object_name and relevant_object_names and item.semantic_object_name not in relevant_object_names:
            continue
        matched_field = next(
            (
                field_name
                for field_name in available_fields
                if _role_match_score(field_name, [item.kpi_name]) >= 120
            ),
            None,
        )
        source_fields = [matched_field] if matched_field is not None else []
        if not source_fields and "count" not in item.kpi_name.lower():
            continue
        candidates.append(
            KPIRegistryCandidate(
                name=item.kpi_name,
                description=item.business_definition,
                formula_hint=item.calculation_logic,
                source_fields=source_fields,
                confidence="high" if source_fields else "medium",
            )
        )
    return candidates


def _kpi_candidates(profile: DatasetProfile, measure_names: list[str], available_fields: list[str]) -> list[KPIRegistryCandidate]:
    key = _entity_name(profile)
    mapping: dict[str, list[tuple[str, str, list[str]]]] = {
        "sales_performance": [
            ("Revenue", "Total revenue across the selected scope.", ["revenue"]),
            ("Units Sold", "Count of units sold.", ["units"]),
            ("Revenue vs Target", "Difference between actual and target revenue.", ["revenue", "target_revenue"]),
        ],
        "incident_operations": [
            ("SLA Breach Rate", "Share of incidents exceeding SLA target hours.", ["actual_hours", "sla_target_hours"]),
            ("Average Resolution Hours", "Average actual resolution time.", ["actual_hours"]),
            ("Open Incident Count", "Count of incidents not yet closed.", ["status"]),
        ],
        "healthcare_encounter": [
            ("Encounter Count", "Count of encounters in the working layer.", []),
            ("Total Charges", "Total charges across the selected encounter scope.", ["total_charges"]),
            ("Average Age", "Average age across the selected encounter scope.", ["age"]),
            ("Length Of Stay Coverage", "Share of encounters with both arrival and disposition timestamps.", ["arrival_datetime", "disposition_datetime"]),
        ],
        "healthcare_utilization": [
            ("Allowed Amount", "Allowed spend across the selected scope.", ["allowed_amount"]),
            ("Paid Amount", "Paid spend across the selected scope.", ["paid_amount"]),
            ("Readmit Rate", "Share of records flagged as readmits.", ["readmit_flag"]),
            ("Visits Per Member", "Average visits per member or service grouping.", ["visits"]),
        ],
        "finance_variance": [
            ("Actual Spend", "Actual spend across the selected scope.", ["actual_amount"]),
            ("Budget Variance", "Difference between actual and budget.", ["actual_amount", "budget_amount"]),
            ("Forecast Variance", "Difference between actual and forecast.", ["actual_amount", "forecast_amount"]),
        ],
        "survey_feedback": [
            ("Average Score", "Average survey score.", ["score"]),
            ("Low Score Rate", "Share of responses under the low-score threshold.", ["score"]),
            ("Follow Up Request Rate", "Share of responses requesting follow up.", ["follow_up_requested"]),
        ],
        "generic_record_set": [
            ("Record Count", "Count of valid records.", []),
            ("Valid Amount Total", "Sum of valid numeric amount values.", ["amount"]),
        ],
    }
    if key in mapping:
        items: list[KPIRegistryCandidate] = []
        available = {_normalized_name(field) for field in available_fields}
        for name, description, fields in mapping[key]:
            if fields and not all(_normalized_name(field) in available for field in fields):
                continue
            _append_kpi_candidate(items, name=name, description=description, source_fields=fields)
        if items:
            return items
    return [
        KPIRegistryCandidate(
            name=_business_name(field_name),
            description=f"Primary measure derived from '{field_name}'.",
            formula_hint=f"aggregate({field_name})",
            source_fields=[field_name],
            confidence="medium",
        )
        for field_name in measure_names
    ]


def build_semantic_model(
    profile: DatasetProfile,
    dataframe: pl.DataFrame,
    *,
    working_layer_summary: WorkingLayerSummary | None = None,
    modeling_readiness: ReadinessDecision | None = None,
    residual_risk_summary: ResidualRiskSummary | None = None,
    semantic_pack: SemanticPack | None = None,
) -> SemanticModel:
    dimensions: list[SemanticField] = []
    measures: list[SemanticField] = []
    time_fields: list[SemanticField] = []
    kpis: list[KPIRegistryCandidate] = []
    warnings: list[str] = []
    field_policy = {field.name: field for field in working_layer_summary.fields} if working_layer_summary else {}
    semantic_pack_match_count = 0
    semantic_pack_object_names: set[str] = set()

    for field in profile.fields:
        if field.name not in dataframe.columns:
            continue
        policy = field_policy.get(field.name)
        if policy and not policy.safe_for_modeling and policy.role_hint == "unknown":
            warnings.append(f"{field.name} remains restricted for modeling and was skipped in the semantic pass.")
            continue
        role = _semantic_role_for_field(field.name, "identifier" if field.semantic_role == "identifier" else field.semantic_role)
        aggregation_family, allowed_aggregations, preferred_aggregation, metric_eligibility, distribution_only = _field_metric_semantics(
            field.name,
            role,
        )
        governed_field_id: str | None = None
        governed_object_name: str | None = None
        phi_classification: str | None = None
        coverage_tier: str | None = None
        curation_priority: str | None = None
        business_name = _business_name(field.name)
        description = f"{_business_name(field.name)} represented as {field.detected_type}."
        aliases = sorted(_field_aliases(field.name))
        if semantic_pack is not None:
            pack_match = semantic_pack_service.match_field(semantic_pack, field.name)
            if pack_match.field_definition is not None or pack_match.semantic_fields:
                semantic_pack_match_count += 1
                semantic_pack_object_names.update(pack_match.object_names)
                field_definition = pack_match.field_definition
                business_name = (
                    (field_definition.business_label if field_definition is not None else None)
                    or next((item.business_label for item in pack_match.semantic_fields if item.business_label), None)
                    or business_name
                )
                description = (
                    (field_definition.business_definition if field_definition is not None else None)
                    or next(
                        (
                            item.notes
                            for item in pack_match.semantic_fields
                            if item.notes
                        ),
                        None,
                    )
                    or description
                )
                aliases = sorted(
                    set(
                        _dedupe_text(
                            [
                                *aliases,
                                business_name,
                                *(field_definition.ai_synonyms if field_definition is not None else []),
                                *[item.semantic_field_name for item in pack_match.semantic_fields],
                                *[item.business_label for item in pack_match.semantic_fields],
                                *[alias for item in pack_match.semantic_fields for alias in item.common_synonyms],
                            ]
                        )
                    )
                )
                governed_field_id = field_definition.field_id if field_definition is not None else None
                governed_object_name = (
                    pack_match.object_names[0]
                    if pack_match.object_names
                    else field_definition.canonical_entity if field_definition is not None else None
                )
                phi_classification = field_definition.phi_classification if field_definition is not None else None
                coverage_tier = field_definition.coverage_tier if field_definition is not None else None
                curation_priority = field_definition.curation_priority if field_definition is not None else None
                pack_aggregation = _aggregation_from_text(
                    field_definition.default_aggregation if field_definition is not None else next(
                        (item.default_aggregation for item in pack_match.semantic_fields if item.default_aggregation),
                        None,
                    )
                )
                if pack_aggregation is not None and role == "measure" and metric_eligibility != "disallowed":
                    preferred_aggregation = pack_aggregation
                    allowed_aggregations = _dedupe_text(
                        [pack_aggregation, *allowed_aggregations]
                    )  # type: ignore[assignment]
        semantic_field = SemanticField(
            name=field.name,
            business_name=business_name,
            role=role,  # type: ignore[arg-type]
            description=description,
            aliases=aliases,
            confidence=field.confidence,
            time_grain="day" if role == "time" else None,
            is_kpi_candidate=role == "measure" and metric_eligibility == "eligible" and not distribution_only,
            aggregation_family=aggregation_family,
            allowed_aggregations=allowed_aggregations,
            preferred_aggregation=preferred_aggregation,
            metric_eligibility=metric_eligibility,
            distribution_only=distribution_only,
            governed_field_id=governed_field_id,
            governed_object_name=governed_object_name,
            phi_classification=phi_classification,
            coverage_tier=coverage_tier,
            curation_priority=curation_priority,
        )
        if role == "measure":
            measures.append(semantic_field)
        elif role == "time":
            time_fields.append(semantic_field)
        else:
            dimensions.append(semantic_field)

    if not measures:
        warnings.append("No clear measure columns were inferred from the current dataset.")
    if working_layer_summary and working_layer_summary.restricted_fields:
        warnings.append(
            f"{len(working_layer_summary.restricted_fields)} fields remain protected, excluded, or reference-only after repairs."
        )
    if modeling_readiness and modeling_readiness.status != "ready":
        warnings.extend(modeling_readiness.reasons[:2])
    if residual_risk_summary and residual_risk_summary.items:
        warnings.extend(item.description for item in residual_risk_summary.items[:2])
    if profile.domain_resolution_summary:
        warnings.append(profile.domain_resolution_summary)
    if semantic_pack is not None:
        if semantic_pack.validation_issues:
            warnings.append(
                f"Semantic pack '{semantic_pack.workbook_name}' has {len(semantic_pack.validation_issues)} validation issue(s)."
            )
        if semantic_pack_match_count == 0:
            warnings.append(
                f"Semantic pack '{semantic_pack.workbook_name}' was attached, but no dataset fields matched its governed field catalog."
            )

    measure_names = [field.name for field in measures]
    semantic_field_names = [field.name for field in [*dimensions, *measures, *time_fields]]
    kpis = _kpi_candidates(profile, measure_names, semantic_field_names)
    if semantic_pack is not None:
        existing_kpi_names = {_normalized_text(item.name) for item in kpis}
        for candidate in _semantic_pack_kpi_candidates(
            semantic_pack,
            available_fields=semantic_field_names,
            relevant_object_names=semantic_pack_object_names,
        ):
            if _normalized_text(candidate.name) not in existing_kpi_names:
                kpis.append(candidate)
                existing_kpi_names.add(_normalized_text(candidate.name))
    derived_metrics = _derived_metric_candidates(profile, dimensions, measures, time_fields)
    entity_name = _entity_name(profile)
    concept_aliases = _concept_alias_map(dimensions, measures, time_fields, derived_metrics)
    benchmark_policies = _benchmark_policies(entity_name, measures, derived_metrics)
    supportability_notes = [
        "Follow-up analysis is bounded to the current cleaned dataset, supported fields, and derived metrics only.",
        "Presentation edits still require section-level capability checks before they can be applied safely.",
        *(
            [
                f"Semantic pack '{semantic_pack.workbook_name}' grounded {semantic_pack_match_count} fields across {len(semantic_pack_object_names)} semantic objects."
            ]
            if semantic_pack is not None and semantic_pack_match_count
            else []
        ),
        *(
            [
                "Healthcare-first concept packs are active for facility, department, shift, acuity, complaint, disposition, payer, and claim outcome concepts."
            ]
            if entity_name == "healthcare_encounter"
            else []
        ),
    ]

    return SemanticModel(
        session_id=profile.session_id,
        dataset_name=profile.dataset_name,
        entity_name=entity_name,
        grain=profile.grain_guess,
        dimensions=dimensions,
        measures=measures,
        time_fields=time_fields,
        kpi_candidates=kpis,
        derived_metrics=derived_metrics,
        concept_aliases=concept_aliases,
        benchmark_policies=benchmark_policies,
        supportability_notes=supportability_notes,
        semantic_pack_name=semantic_pack.workbook_name if semantic_pack is not None else None,
        semantic_pack_applied=semantic_pack is not None and semantic_pack_match_count > 0,
        semantic_pack_match_count=semantic_pack_match_count,
        semantic_pack_objects=sorted(semantic_pack_object_names),
        assumptions=[
            "Semantic roles are heuristic and should be reviewed before report planning.",
            "Numeric truth remains deterministic and is not produced by the semantic model.",
            "Semantic modeling inherits the working-layer restrictions from the repair module.",
            *(
                [f"Resolved domain: {profile.resolved_domain}.", f"Resolved entity: {profile.resolved_entity}."]
                if profile.resolved_domain or profile.resolved_entity
                else []
            ),
        ],
        warnings=warnings,
    )
