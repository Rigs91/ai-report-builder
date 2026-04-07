from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta

import pandas as pd
import polars as pl

from app.models.contracts import (
    ComputedMetric,
    ComputedReportData,
    ComputedSectionData,
    ComputedVisualData,
    MetricSpec,
    ReportFilterSelection,
    ReportPlan,
    SectionActionCapabilities,
    SectionSpec,
    SemanticModel,
    VisualSpec,
)
from app.services import report_contract_planner, report_visual_registry

ROW_COUNT_MEASURE = "record_count"
RELATIVE_TIME_FILTER_VALUES = {
    "today",
    "yesterday",
    "this_week",
    "last_week",
    "this_month",
    "last_month",
    "this_year",
    "last_year",
    "past_7_days",
    "past_30_days",
}
BOOLEAN_TRUE_FILTER_VALUES = {"1", "true", "t", "yes", "y"}
BOOLEAN_FALSE_FILTER_VALUES = {"0", "false", "f", "no", "n"}


def _humanize(value: str | None) -> str:
    if not value:
        return "Unknown"
    return value.replace("_", " ").replace("-", " ").title()


def _is_row_count_measure(value: str | None) -> bool:
    return bool(value and value.lower() == ROW_COUNT_MEASURE)


def _metric_identity(metric: MetricSpec | ComputedMetric) -> str:
    metric_key = getattr(metric, "metric_key", None)
    if metric_key:
        return str(metric_key)
    metric_id = getattr(metric, "metric_id", None)
    aggregation = getattr(metric, "aggregation", None)
    source_fields = list(getattr(metric, "source_fields", []) or [])
    source_field = source_fields[0] if source_fields else None
    if metric_id:
        return f"derived:{metric_id}"
    if _is_row_count_measure(source_field):
        return "raw:record_count:count"
    return f"raw:{source_field or 'unknown'}:{aggregation or 'count'}"


def _normalized_text(value: str) -> str:
    return " ".join(str(value or "").strip().lower().split())


def _safe_numeric_series(dataframe: pl.DataFrame, field_name: str | None) -> pl.Series | None:
    if not field_name or field_name not in dataframe.columns:
        return None

    series = dataframe.get_column(field_name)
    if series.dtype.is_numeric():
        return series.cast(pl.Float64)

    parsed: list[float | None] = []
    for value in series.to_list():
        if value is None:
            parsed.append(None)
            continue
        rendered = str(value).strip().replace("$", "").replace(",", "")
        if rendered in {"", "-", "tbd", "TBD", "unknown"}:
            parsed.append(None)
            continue
        try:
            parsed.append(float(rendered))
        except ValueError:
            parsed.append(None)
    return pl.Series(field_name, parsed, dtype=pl.Float64)


def _safe_datetime_values(dataframe: pl.DataFrame, field_name: str | None) -> list[object | None]:
    if not field_name or field_name not in dataframe.columns:
        return [None] * dataframe.height
    parsed = pd.to_datetime(dataframe.get_column(field_name).to_list(), errors="coerce")
    return [None if pd.isna(value) else value.to_pydatetime() for value in parsed]


def _count_rows(dataframe: pl.DataFrame) -> int:
    return int(dataframe.height)


def _coerce_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    moment = parsed.to_pydatetime() if hasattr(parsed, "to_pydatetime") else parsed
    if getattr(moment, "tzinfo", None) is not None:
        moment = moment.astimezone().replace(tzinfo=None)
    return moment


def _relative_filter_values(values: list[str]) -> tuple[list[str], list[str]]:
    relative_values: list[str] = []
    literal_values: list[str] = []
    for value in values:
        normalized = _normalized_text(str(value or ""))
        if normalized in RELATIVE_TIME_FILTER_VALUES:
            relative_values.append(normalized)
        else:
            literal_values.append(str(value))
    return relative_values, literal_values


def _coerce_boolean_filter_value(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if value == 1:
            return True
        if value == 0:
            return False
    normalized = _normalized_text(str(value or ""))
    if normalized in BOOLEAN_TRUE_FILTER_VALUES:
        return True
    if normalized in BOOLEAN_FALSE_FILTER_VALUES:
        return False
    return None


def _matches_relative_time_window(value: datetime, *, token: str, anchor_day) -> bool:
    value_day = value.date()
    current_week_start = anchor_day - timedelta(days=anchor_day.weekday())
    current_week_end = current_week_start + timedelta(days=6)
    last_week_start = current_week_start - timedelta(days=7)
    last_week_end = current_week_start - timedelta(days=1)
    current_month_start = anchor_day.replace(day=1)
    if current_month_start.month == 1:
        last_month_start = current_month_start.replace(year=current_month_start.year - 1, month=12)
    else:
        last_month_start = current_month_start.replace(month=current_month_start.month - 1)
    last_month_end = current_month_start - timedelta(days=1)
    past_7_day_start = anchor_day - timedelta(days=6)
    past_30_day_start = anchor_day - timedelta(days=29)
    if token == "today":
        return value_day == anchor_day
    if token == "yesterday":
        return value_day == anchor_day - timedelta(days=1)
    if token == "this_week":
        return current_week_start <= value_day <= current_week_end
    if token == "last_week":
        return last_week_start <= value_day <= last_week_end
    if token == "this_month":
        return value_day.year == anchor_day.year and value_day.month == anchor_day.month
    if token == "last_month":
        return last_month_start <= value_day <= last_month_end
    if token == "this_year":
        return value_day.year == anchor_day.year
    if token == "last_year":
        return value_day.year == anchor_day.year - 1
    if token == "past_7_days":
        return past_7_day_start <= value_day <= anchor_day
    if token == "past_30_days":
        return past_30_day_start <= value_day <= anchor_day
    return False


def _relative_time_filter_mask(dataframe: pl.DataFrame, field_name: str, values: list[str]) -> pl.Series | None:
    if field_name not in dataframe.columns:
        return None
    parsed_values = [_coerce_datetime(value) for value in dataframe.get_column(field_name).to_list()]
    valid_values = [value for value in parsed_values if value is not None]
    if not valid_values:
        return None
    anchor_day = max(valid_values).date()
    mask = [
        value is not None and any(_matches_relative_time_window(value, token=token, anchor_day=anchor_day) for token in values)
        for value in parsed_values
    ]
    return pl.Series(mask, dtype=pl.Boolean)


def _apply_filters(dataframe: pl.DataFrame, filters: list[ReportFilterSelection]) -> pl.DataFrame:
    filtered = dataframe
    for filter_item in filters:
        if filter_item.field_name not in filtered.columns or not filter_item.values:
            continue
        relative_values, literal_values = _relative_filter_values(filter_item.values)
        relative_mask = (
            _relative_time_filter_mask(filtered, filter_item.field_name, relative_values)
            if relative_values
            else None
        )
        literal_mask = None
        if literal_values:
            column = filtered.get_column(filter_item.field_name)
            exact_mask = column.cast(pl.Utf8, strict=False).fill_null("").is_in(list({str(value) for value in literal_values}))
            boolean_values = {
                parsed
                for value in literal_values
                if (parsed := _coerce_boolean_filter_value(value)) is not None
            }
            boolean_mask = None
            if boolean_values:
                parsed_column_values = [_coerce_boolean_filter_value(value) for value in column.to_list()]
                if any(value is not None for value in parsed_column_values):
                    boolean_mask = pl.Series(
                        [
                            value in boolean_values if value is not None else False
                            for value in parsed_column_values
                        ],
                        dtype=pl.Boolean,
                    )
            if boolean_mask is not None:
                literal_mask = exact_mask | boolean_mask
            else:
                literal_mask = exact_mask
        if relative_mask is not None and literal_mask is not None:
            filtered = filtered.filter(relative_mask | literal_mask)
            continue
        if relative_mask is not None:
            filtered = filtered.filter(relative_mask)
            continue
        if literal_mask is not None:
            filtered = filtered.filter(literal_mask)
            continue
    return filtered


def _visual_family(kind: str | None) -> str:
    normalized = report_visual_registry.normalize_visual_kind(kind)
    return str(report_visual_registry.VISUAL_REGISTRY.get(normalized, {}).get("family") or "table")


def _matching_benchmark_policy(
    semantic_model: SemanticModel,
    *,
    metric_key: str | None,
    metric_id: str | None,
    metric_name: str | None,
) -> object | None:
    candidates = {_normalized_text(value) for value in (metric_key, metric_id, metric_name) if value}
    for policy in semantic_model.benchmark_policies:
        if _normalized_text(policy.metric_key) in candidates or _normalized_text(policy.metric_label) in candidates:
            return policy
    return None


def _section_metric_shape(primary_visual: ComputedVisualData | None) -> str:
    if primary_visual is None:
        return "unknown"
    family = _visual_family(primary_visual.kind)
    if family == "kpi":
        return "scalar"
    if family == "trend":
        return "trend"
    if family == "distribution":
        return "distribution"
    if family == "composition":
        return "composition"
    if family == "relationship":
        return "relationship"
    if family == "process":
        return "process"
    if family == "table":
        return "table"
    if family == "comparison":
        return "multi_series" if primary_visual.series_key else "ranked"
    return "unknown"


def _section_action_capabilities(
    *,
    semantic_model: SemanticModel,
    metrics: list[ComputedMetric],
    visuals: list[ComputedVisualData],
    primary_visual: ComputedVisualData | None,
) -> SectionActionCapabilities:
    current_visual = primary_visual or (visuals[0] if visuals else None)
    metric = metrics[0] if metrics else None
    families: list[str] = []
    for candidate in [
        *([current_visual] if current_visual is not None else []),
        *[
            choice
            for visual in visuals
            for choice in [*visual.curated_validated_visuals, *visual.advanced_validated_visuals]
        ],
    ]:
        family = _visual_family(getattr(candidate, "kind", None))
        if family and family not in families:
            families.append(family)
    has_visual_benchmark = any(
        bool(visual.target_key or visual.lower_bound_key or visual.upper_bound_key)
        for visual in visuals
    )
    policy = _matching_benchmark_policy(
        semantic_model,
        metric_key=metric.metric_key if metric is not None else None,
        metric_id=metric.metric_id if metric is not None else None,
        metric_name=metric.name if metric is not None else None,
    )
    benchmark_status = "unsupported"
    threshold_source = "none"
    notes: list[str] = []
    if has_visual_benchmark:
        benchmark_status = "available"
        threshold_source = "computed_visual"
        notes.append("This section already carries computed target or bound values.")
    elif policy is not None:
        benchmark_status = policy.status
        threshold_source = "semantic_policy" if policy.status == "available" else "user_input"
        if policy.target_hint:
            notes.append(policy.target_hint)
        notes.append(policy.rationale)
    metric_shape = _section_metric_shape(current_visual)
    traffic_light_status = benchmark_status if metric_shape == "scalar" else "unsupported"
    if metric_shape != "scalar":
        notes.append("Traffic-light presentation only applies cleanly to scalar KPI sections.")
    elif traffic_light_status == "needs_input":
        notes.append("Traffic-light presentation is valid, but an explicit threshold policy is still required.")
    elif traffic_light_status == "unsupported":
        notes.append("No defensible threshold or benchmark policy is available for traffic-light presentation.")
    return SectionActionCapabilities(
        metric_shape=metric_shape,  # type: ignore[arg-type]
        current_visual_kind=current_visual.kind if current_visual is not None else None,
        current_visual_family=_visual_family(current_visual.kind) if current_visual is not None else None,
        supported_visual_families=families,
        supports_cosmetic_visual_swap=bool(current_visual is not None and metric_shape in {"scalar", "ranked", "multi_series", "trend", "distribution", "composition", "relationship", "process"}),
        benchmark_status=benchmark_status,  # type: ignore[arg-type]
        threshold_policy_source=threshold_source,  # type: ignore[arg-type]
        traffic_light_status=traffic_light_status,  # type: ignore[arg-type]
        capability_notes=notes[:4],
    )


def _derived_metric_row_values(dataframe: pl.DataFrame, metric_spec: MetricSpec) -> tuple[list[float | None], int, int]:
    row_count = dataframe.height
    if metric_spec.formula_kind in {"datetime_diff_minutes", "datetime_diff_hours"}:
        start_field = metric_spec.source_field_map.get("start_time") or (metric_spec.source_fields[0] if metric_spec.source_fields else None)
        end_field = metric_spec.source_field_map.get("end_time") or (metric_spec.source_fields[1] if len(metric_spec.source_fields) > 1 else None)
        start_values = _safe_datetime_values(dataframe, start_field)
        end_values = _safe_datetime_values(dataframe, end_field)
        divisor = 60.0 if metric_spec.formula_kind == "datetime_diff_minutes" else 3600.0
        values: list[float | None] = []
        valid_count = 0
        excluded_count = 0
        for start_value, end_value in zip(start_values, end_values, strict=False):
            if start_value is None or end_value is None:
                values.append(None)
                excluded_count += 1
                continue
            delta_seconds = (end_value - start_value).total_seconds()
            if delta_seconds < 0:
                values.append(None)
                excluded_count += 1
                continue
            values.append(float(delta_seconds / divisor))
            valid_count += 1
        return values, valid_count, excluded_count

    if metric_spec.formula_kind == "numeric_difference":
        minuend_field = metric_spec.source_field_map.get("minuend") or (metric_spec.source_fields[0] if metric_spec.source_fields else None)
        subtrahend_field = metric_spec.source_field_map.get("subtrahend") or (metric_spec.source_fields[1] if len(metric_spec.source_fields) > 1 else None)
        minuend_series = _safe_numeric_series(dataframe, minuend_field)
        subtrahend_series = _safe_numeric_series(dataframe, subtrahend_field)
        if minuend_series is None or subtrahend_series is None:
            return [None] * row_count, 0, row_count

        values: list[float | None] = []
        valid_count = 0
        excluded_count = 0
        for minuend_value, subtrahend_value in zip(minuend_series.to_list(), subtrahend_series.to_list(), strict=False):
            if minuend_value is None or subtrahend_value is None:
                values.append(None)
                excluded_count += 1
                continue
            values.append(float(minuend_value) - float(subtrahend_value))
            valid_count += 1
        return values, valid_count, excluded_count

    if metric_spec.formula_kind == "numeric_greater_than_share":
        left_field = metric_spec.source_field_map.get("left_operand") or (metric_spec.source_fields[0] if metric_spec.source_fields else None)
        right_field = metric_spec.source_field_map.get("right_operand") or (metric_spec.source_fields[1] if len(metric_spec.source_fields) > 1 else None)
        left_series = _safe_numeric_series(dataframe, left_field)
        right_series = _safe_numeric_series(dataframe, right_field)
        if left_series is None or right_series is None:
            return [None] * row_count, 0, row_count

        values: list[float | None] = []
        valid_count = 0
        excluded_count = 0
        for left_value, right_value in zip(left_series.to_list(), right_series.to_list(), strict=False):
            if left_value is None or right_value is None:
                values.append(None)
                excluded_count += 1
                continue
            values.append(1.0 if float(left_value) > float(right_value) else 0.0)
            valid_count += 1
        return values, valid_count, excluded_count

    if metric_spec.formula_kind == "categorical_share":
        status_field = metric_spec.source_field_map.get("status_field") or (metric_spec.source_fields[0] if metric_spec.source_fields else None)
        if not status_field or status_field not in dataframe.columns:
            return [None] * row_count, 0, row_count
        match_values = {_normalized_text(value) for value in metric_spec.match_values}
        values = []
        valid_count = 0
        excluded_count = 0
        for raw_value in dataframe.get_column(status_field).to_list():
            rendered = _normalized_text(str(raw_value or ""))
            if not rendered:
                values.append(None)
                excluded_count += 1
                continue
            valid_count += 1
            values.append(1.0 if rendered in match_values else 0.0)
        return values, valid_count, excluded_count

    if metric_spec.formula_kind == "non_null_rate":
        target_field = metric_spec.source_fields[0] if metric_spec.source_fields else None
        if not target_field or target_field not in dataframe.columns:
            return [None] * row_count, 0, row_count
        values = []
        valid_count = 0
        excluded_count = 0
        for raw_value in dataframe.get_column(target_field).to_list():
            rendered = _normalized_text(str(raw_value or ""))
            if not rendered:
                values.append(None)
                excluded_count += 1
                continue
            valid_count += 1
            values.append(1.0)
        return values, valid_count, excluded_count

    return [None] * row_count, 0, row_count


def _metric_row_values(dataframe: pl.DataFrame, metric_spec: MetricSpec) -> tuple[list[float | None], int, int]:
    if metric_spec.metric_kind == "derived":
        return _derived_metric_row_values(dataframe, metric_spec)

    row_count = dataframe.height
    source_field = metric_spec.source_fields[0] if metric_spec.source_fields else None
    if metric_spec.aggregation == "count" or _is_row_count_measure(source_field):
        return [1.0] * row_count, row_count, 0

    series = _safe_numeric_series(dataframe, source_field)
    if series is None:
        return [None] * row_count, 0, row_count
    values = [float(value) if value is not None else None for value in series.to_list()]
    valid_count = sum(1 for value in values if value is not None)
    excluded_count = row_count - valid_count
    return values, valid_count, excluded_count


def _aggregate_metric_values(values: list[float | None], aggregation: str) -> float:
    clean_values = [float(value) for value in values if value is not None]
    if not clean_values:
        return 0.0
    if aggregation in {"average", "share"}:
        return float(sum(clean_values) / len(clean_values))
    if aggregation == "median":
        ordered = sorted(clean_values)
        midpoint = len(ordered) // 2
        if len(ordered) % 2:
            return float(ordered[midpoint])
        return float((ordered[midpoint - 1] + ordered[midpoint]) / 2.0)
    return float(sum(clean_values))


def _update_bucket(payload: dict[str, float], prefix: str, value: float | None) -> None:
    if value is None:
        return
    payload[f"{prefix}_sum"] += float(value)
    payload[f"{prefix}_count"] += 1.0


def _bucket_value(payload: dict[str, float], prefix: str, aggregation: str) -> float:
    total = payload.get(f"{prefix}_sum", 0.0)
    count = payload.get(f"{prefix}_count", 0.0)
    if aggregation in {"average", "share", "median"}:
        return float(total / count) if count else 0.0
    return float(total)


def _time_rows(
    dataframe: pl.DataFrame,
    time_field: str,
    primary_metric: MetricSpec,
    comparison_metric: MetricSpec | None = None,
) -> list[dict[str, object]]:
    x_values = dataframe.get_column(time_field).to_list()
    primary_values, _, _ = _metric_row_values(dataframe, primary_metric)
    comparison_values, _, _ = (
        _metric_row_values(dataframe, comparison_metric)
        if comparison_metric is not None
        else ([], 0, 0)
    )
    bucket: dict[str, dict[str, float]] = {}
    for index, raw_value in enumerate(x_values):
        key = str(raw_value or "Unknown").strip() or "Unknown"
        payload = bucket.setdefault(
            key,
            {"primary_sum": 0.0, "primary_count": 0.0, "comparison_sum": 0.0, "comparison_count": 0.0},
        )
        _update_bucket(payload, "primary", primary_values[index] if index < len(primary_values) else None)
        if comparison_metric is not None:
            _update_bucket(payload, "comparison", comparison_values[index] if index < len(comparison_values) else None)
    rows: list[dict[str, object]] = []
    for key in sorted(bucket):
        row: dict[str, object] = {
            "label": key,
            primary_metric.name: _bucket_value(bucket[key], "primary", primary_metric.aggregation),
        }
        if comparison_metric is not None:
            row[comparison_metric.name] = _bucket_value(bucket[key], "comparison", comparison_metric.aggregation)
        rows.append(row)
    return rows


def _dimension_rows(
    dataframe: pl.DataFrame,
    dimension_field: str,
    primary_metric: MetricSpec,
    comparison_metric: MetricSpec | None = None,
    limit: int = 8,
) -> list[dict[str, object]]:
    dimension_values = dataframe.get_column(dimension_field).to_list()
    primary_values, _, _ = _metric_row_values(dataframe, primary_metric)
    comparison_values, _, _ = (
        _metric_row_values(dataframe, comparison_metric)
        if comparison_metric is not None
        else ([], 0, 0)
    )
    bucket: dict[str, dict[str, float]] = defaultdict(
        lambda: {"primary_sum": 0.0, "primary_count": 0.0, "comparison_sum": 0.0, "comparison_count": 0.0}
    )
    for index, raw_value in enumerate(dimension_values):
        key = str(raw_value or "Unknown").strip() or "Unknown"
        _update_bucket(bucket[key], "primary", primary_values[index] if index < len(primary_values) else None)
        if comparison_metric is not None:
            _update_bucket(bucket[key], "comparison", comparison_values[index] if index < len(comparison_values) else None)

    rows: list[dict[str, object]] = []
    for key, payload in bucket.items():
        row: dict[str, object] = {
            "label": key,
            primary_metric.name: _bucket_value(payload, "primary", primary_metric.aggregation),
        }
        if comparison_metric is not None:
            row[comparison_metric.name] = _bucket_value(payload, "comparison", comparison_metric.aggregation)
        rows.append(row)
    rows.sort(key=lambda item: float(item.get(primary_metric.name, 0.0) or 0.0), reverse=True)
    return rows[:limit]


def _hierarchical_rows(
    dataframe: pl.DataFrame,
    parent_dimension: str,
    child_dimension: str,
    primary_metric: MetricSpec,
    *,
    limit: int = 5,
    child_limit: int = 3,
) -> list[dict[str, object]]:
    parent_rows = _dimension_rows(dataframe, parent_dimension, primary_metric, limit=limit)
    allowed_parents = {str(row["label"]) for row in parent_rows}
    parent_values = dataframe.get_column(parent_dimension).to_list()
    child_values = dataframe.get_column(child_dimension).to_list()
    primary_values, _, _ = _metric_row_values(dataframe, primary_metric)
    bucket: dict[str, dict[str, dict[str, float]]] = defaultdict(
        lambda: defaultdict(lambda: {"sum": 0.0, "count": 0.0})
    )
    for index, raw_parent in enumerate(parent_values):
        parent_key = str(raw_parent or "Unknown").strip() or "Unknown"
        if parent_key not in allowed_parents:
            continue
        child_key = str(child_values[index] or "Unknown").strip() or "Unknown"
        value = primary_values[index] if index < len(primary_values) else None
        if value is None:
            continue
        bucket[parent_key][child_key]["sum"] += float(value)
        bucket[parent_key][child_key]["count"] += 1.0
    rows: list[dict[str, object]] = []
    for parent_key in [str(row["label"]) for row in parent_rows]:
        child_payload = bucket.get(parent_key, {})
        ranked_children = sorted(
            child_payload.items(),
            key=lambda item: (
                item[1]["sum"] / item[1]["count"]
                if primary_metric.aggregation in {"average", "share"} and item[1]["count"]
                else item[1]["sum"]
            ),
            reverse=True,
        )[:child_limit]
        for child_key, payload in ranked_children:
            value = payload["sum"] / payload["count"] if primary_metric.aggregation in {"average", "share"} and payload["count"] else payload["sum"]
            rows.append({"parent": parent_key, "child": child_key, primary_metric.name: float(value)})
    return rows


def _raw_rows(dataframe: pl.DataFrame, columns: Iterable[str], limit: int = 8) -> list[dict[str, object]]:
    selected: list[str] = []
    for column in columns:
        if column in dataframe.columns and column not in selected:
            selected.append(column)
    if not selected:
        selected = dataframe.columns[: min(5, dataframe.width)]
    return dataframe.select(selected).head(limit).to_dicts()


def _metric(
    metric_spec: MetricSpec,
    value: float,
    *,
    grain_note: str | None = None,
    context: str | None = None,
    valid_row_count: int | None = None,
    excluded_row_count: int | None = None,
) -> ComputedMetric:
    return ComputedMetric(
        name=metric_spec.name,
        metric_key=metric_spec.metric_key,
        value=round(value, 4),
        unit=metric_spec.unit,
        context=context,
        metric_kind=metric_spec.metric_kind,
        metric_id=metric_spec.metric_id,
        semantic_group=metric_spec.semantic_group,
        formula_kind=metric_spec.formula_kind,
        formula=metric_spec.formula or metric_spec.aggregation,
        source_fields=metric_spec.source_fields,
        aggregation=metric_spec.aggregation,
        grain_note=grain_note,
        valid_row_count=valid_row_count,
        excluded_row_count=excluded_row_count,
        aggregation_reason=metric_spec.aggregation_reason,
        semantic_validity=metric_spec.semantic_validity,
        selection_confidence=metric_spec.selection_confidence,
    )


def _compute_metric(metric_spec: MetricSpec, dataframe: pl.DataFrame) -> tuple[float, int, int]:
    values, valid_count, excluded_count = _metric_row_values(dataframe, metric_spec)
    return _aggregate_metric_values(values, metric_spec.aggregation), valid_count, excluded_count


def _format_metric_value(value: float | None, unit: str | None) -> str:
    if value is None:
        return "n/a"
    if unit == "percent":
        return f"{value:.1%}"
    if abs(value) >= 1000:
        rendered = f"{value:,.1f}"
    else:
        rendered = f"{value:.2f}".rstrip("0").rstrip(".")
    return f"{rendered} {unit}".strip()


def _first_numeric_key(row: dict[str, object]) -> str | None:
    for key, value in row.items():
        if key in {"label", "parent", "child"}:
            continue
        if isinstance(value, (int, float)):
            return key
    return None


def _trend_direction(primary_visual: ComputedVisualData | None) -> str:
    if primary_visual is None or len(primary_visual.rows) < 2:
        return "unknown"
    first_row = primary_visual.rows[0]
    last_row = primary_visual.rows[-1]
    numeric_key = _first_numeric_key(first_row)
    if not numeric_key or numeric_key not in last_row:
        return "unknown"
    first_value = float(first_row.get(numeric_key, 0) or 0)
    last_value = float(last_row.get(numeric_key, 0) or 0)
    if last_value > first_value:
        return "up"
    if last_value < first_value:
        return "down"
    return "flat"


def _top_segment(primary_visual: ComputedVisualData | None) -> tuple[str | None, float | None]:
    if primary_visual is None or not primary_visual.rows:
        return None, None
    first_row = primary_visual.rows[0]
    numeric_key = _first_numeric_key(first_row)
    if not numeric_key:
        return None, None
    if "label" in first_row:
        label = str(first_row.get("label") or "").strip() or None
    elif "parent" in first_row and "child" in first_row:
        label = f"{first_row.get('parent')} / {first_row.get('child')}"
    else:
        label = None
    if label is None:
        return None, None
    return label, float(first_row.get(numeric_key, 0) or 0)


def _notable_comparisons(primary_visual: ComputedVisualData | None) -> list[str]:
    if primary_visual is None or len(primary_visual.rows) < 2:
        return []
    first_row = primary_visual.rows[0]
    second_row = primary_visual.rows[1]
    numeric_key = _first_numeric_key(first_row)
    if not numeric_key or numeric_key not in second_row:
        return []
    first_label = str(first_row.get("label") or first_row.get("parent") or "Top segment")
    second_label = str(second_row.get("label") or second_row.get("parent") or "Second segment")
    first_value = float(first_row.get(numeric_key, 0) or 0)
    second_value = float(second_row.get(numeric_key, 0) or 0)
    if first_value == second_value:
        return []
    direction = "higher" if first_value > second_value else "lower"
    return [f"{first_label} is {abs(first_value - second_value):.2f} {direction} than {second_label} on {numeric_key}."]


def _hero_metric_score(section: ComputedSectionData, metric: ComputedMetric, plan: ReportPlan) -> tuple[float, float]:
    score = section.relevance_score
    if metric.metric_kind == "derived":
        score += 0.2
    if section.section_type == "hero_kpi":
        score += 0.18
    elif section.section_type in {"primary_analysis", "trend"}:
        score += 0.1
    if plan.report_mode == "executive" and metric.semantic_group == "volume":
        score -= 0.15
    if metric.semantic_validity != "valid":
        score -= 0.3
    return score, metric.value or 0.0


def _plan_primary_question(plan: ReportPlan) -> str:
    return next((item for item in plan.narrative_goals if item), plan.story_subtitle or plan.story_title or "")


def _metric_is_count_only(metric: ComputedMetric) -> bool:
    return (
        (metric.metric_key or "") == "raw:record_count:count"
        or (
            metric.aggregation == "count"
            and not metric.source_fields
            and (metric.semantic_group == "volume" or metric.name.lower() == "record count")
        )
    )


def _section_key_facts(
    section: SectionSpec,
    metrics: list[ComputedMetric],
    primary_visual: ComputedVisualData | None,
) -> list[str]:
    facts: list[str] = []
    if metrics:
        primary_metric = metrics[0]
        facts.append(f"{primary_metric.name}: {_format_metric_value(primary_metric.value, primary_metric.unit)}.")
        if primary_metric.excluded_row_count:
            facts.append(f"Excluded rows: {primary_metric.excluded_row_count} because metric inputs were missing or invalid.")
    if primary_visual and primary_visual.rows:
        first_row = primary_visual.rows[0]
        numeric_key = _first_numeric_key(first_row)
        if "label" in first_row and numeric_key:
            facts.append(f"Top segment: {first_row['label']} at {_format_metric_value(float(first_row[numeric_key]), None)} on {numeric_key}.")
        elif "parent" in first_row and "child" in first_row and numeric_key:
            facts.append(f"Top breakdown: {first_row['parent']} / {first_row['child']} on {numeric_key}.")
        if section.section_type == "trend" and len(primary_visual.rows) >= 2 and numeric_key:
            first_value = float(primary_visual.rows[0].get(numeric_key, 0) or 0)
            last_value = float(primary_visual.rows[-1].get(numeric_key, 0) or 0)
            if last_value > first_value:
                facts.append(f"Trend direction: up over the plotted period for {numeric_key}.")
            elif last_value < first_value:
                facts.append(f"Trend direction: down over the plotted period for {numeric_key}.")
    facts.extend(f"Caveat: {item.rstrip('.') }." for item in section.caveats[:1] if item)
    return list(dict.fromkeys(facts))[:4]


def _quantile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return float(values[0])
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lower_index = int(position)
    upper_index = min(lower_index + 1, len(ordered) - 1)
    lower_value = ordered[lower_index]
    upper_value = ordered[upper_index]
    fraction = position - lower_index
    return float(lower_value + (upper_value - lower_value) * fraction)


def _non_null_metric_values(dataframe: pl.DataFrame, metric_spec: MetricSpec) -> list[float]:
    values, _, _ = _metric_row_values(dataframe, metric_spec)
    return [float(value) for value in values if value is not None]


def _distribution_rows(dataframe: pl.DataFrame, metric_spec: MetricSpec, *, bins: int = 8) -> list[dict[str, object]]:
    values = _non_null_metric_values(dataframe, metric_spec)
    if not values:
        return []
    minimum = min(values)
    maximum = max(values)
    if minimum == maximum:
        return [{"label": f"{minimum:.2f}", "Count": len(values)}]
    bin_width = (maximum - minimum) / bins
    bucket_counts = [0] * bins
    for value in values:
        index = min(int((value - minimum) / bin_width), bins - 1)
        bucket_counts[index] += 1
    rows: list[dict[str, object]] = []
    for index, count in enumerate(bucket_counts):
        start = minimum + (index * bin_width)
        end = start + bin_width
        rows.append({"label": f"{start:.1f} - {end:.1f}", "Count": count})
    return rows


def _box_plot_rows(dataframe: pl.DataFrame, metric_spec: MetricSpec) -> list[dict[str, object]]:
    values = _non_null_metric_values(dataframe, metric_spec)
    if not values:
        return []
    return [
        {
            "label": metric_spec.name,
            "min": min(values),
            "q1": _quantile(values, 0.25),
            "median": _quantile(values, 0.5),
            "q3": _quantile(values, 0.75),
            "max": max(values),
        }
    ]


def _percentile_rows(dataframe: pl.DataFrame, metric_spec: MetricSpec) -> list[dict[str, object]]:
    values = _non_null_metric_values(dataframe, metric_spec)
    if not values:
        return []
    percentiles = [10, 25, 50, 75, 90]
    return [
        {"label": f"P{percentile}", metric_spec.name: _quantile(values, percentile / 100.0)}
        for percentile in percentiles
    ]


def _matrix_rows(
    dataframe: pl.DataFrame,
    row_dimension: str,
    column_dimension: str,
    primary_metric: MetricSpec,
    *,
    limit: int = 12,
) -> list[dict[str, object]]:
    row_values = dataframe.get_column(row_dimension).to_list()
    column_values = dataframe.get_column(column_dimension).to_list()
    metric_values, _, _ = _metric_row_values(dataframe, primary_metric)
    bucket: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: {"sum": 0.0, "count": 0.0})
    for index, raw_row in enumerate(row_values):
        row_key = str(raw_row or "Unknown").strip() or "Unknown"
        column_key = str(column_values[index] or "Unknown").strip() or "Unknown"
        value = metric_values[index] if index < len(metric_values) else None
        if value is None:
            continue
        payload = bucket[(row_key, column_key)]
        payload["sum"] += float(value)
        payload["count"] += 1.0
    rows: list[dict[str, object]] = []
    for (row_key, column_key), payload in bucket.items():
        computed_value = payload["sum"] / payload["count"] if primary_metric.aggregation in {"average", "share", "median"} and payload["count"] else payload["sum"]
        rows.append({"row": row_key, "column": column_key, primary_metric.name: float(computed_value)})
    rows.sort(key=lambda item: float(item.get(primary_metric.name, 0.0) or 0.0), reverse=True)
    return rows[:limit]


def _relationship_rows(
    dataframe: pl.DataFrame,
    grouping_dimension: str,
    primary_metric: MetricSpec,
    comparison_metric: MetricSpec,
    *,
    limit: int = 12,
) -> list[dict[str, object]]:
    grouped_rows = _dimension_rows(
        dataframe,
        grouping_dimension,
        primary_metric,
        comparison_metric,
        limit=limit,
    )
    rows: list[dict[str, object]] = []
    for row in grouped_rows:
        rows.append(
            {
                "label": row.get("label"),
                primary_metric.name: row.get(primary_metric.name),
                comparison_metric.name: row.get(comparison_metric.name),
                "Comparison Count": float(sum(1 for value in row.values() if isinstance(value, (int, float)))),
            }
        )
    return rows


def _correlation_heatmap_rows(
    dataframe: pl.DataFrame,
    grouping_dimension: str,
    primary_metric: MetricSpec,
    comparison_metric: MetricSpec,
) -> list[dict[str, object]]:
    rows = _relationship_rows(dataframe, grouping_dimension, primary_metric, comparison_metric, limit=12)
    if len(rows) < 2:
        return []
    x_values = [float(row.get(primary_metric.name, 0.0) or 0.0) for row in rows]
    y_values = [float(row.get(comparison_metric.name, 0.0) or 0.0) for row in rows]
    x_mean = sum(x_values) / len(x_values)
    y_mean = sum(y_values) / len(y_values)
    numerator = sum((x - x_mean) * (y - y_mean) for x, y in zip(x_values, y_values, strict=False))
    x_denom = sum((x - x_mean) ** 2 for x in x_values) ** 0.5
    y_denom = sum((y - y_mean) ** 2 for y in y_values) ** 0.5
    correlation = numerator / (x_denom * y_denom) if x_denom and y_denom else 0.0
    labels = [primary_metric.name, comparison_metric.name]
    matrix_rows: list[dict[str, object]] = []
    for x_label in labels:
        for y_label in labels:
            value = 1.0 if x_label == y_label else float(correlation)
            matrix_rows.append({"x": x_label, "y": y_label, "Correlation": value})
    return matrix_rows


def _rolling_average_rows(rows: list[dict[str, object]], key: str, *, window: int = 3) -> list[dict[str, object]]:
    rendered: list[dict[str, object]] = []
    series: list[float] = []
    for row in rows:
        value = float(row.get(key, 0.0) or 0.0)
        series.append(value)
        window_values = series[-window:]
        rendered.append({"label": row.get("label"), key: value, "Rolling Average": sum(window_values) / len(window_values)})
    return rendered


def _waterfall_rows(rows: list[dict[str, object]], key: str) -> list[dict[str, object]]:
    if not rows:
        return []
    rendered: list[dict[str, object]] = []
    previous_value = 0.0
    for index, row in enumerate(rows):
        current_value = float(row.get(key, 0.0) or 0.0)
        change = current_value - previous_value if index else current_value
        rendered.append({"label": row.get("label"), "Change": change, "Value": current_value})
        previous_value = current_value
    return rendered


def _kpi_visual_rows(
    dataframe: pl.DataFrame,
    primary_metric: MetricSpec,
    *,
    benchmark_value: float | None,
    lower_bound: float | None = None,
    upper_bound: float | None = None,
) -> list[dict[str, object]]:
    actual_value, _, _ = _compute_metric(primary_metric, dataframe)
    resolved_target = benchmark_value if benchmark_value is not None else None
    resolved_lower = lower_bound
    resolved_upper = upper_bound
    if resolved_target is not None and resolved_lower is None:
        resolved_lower = 0.0
    if resolved_target is not None and resolved_upper is None:
        resolved_upper = resolved_target * 1.1
    return [
        {
            "label": primary_metric.name,
            "Actual": round(actual_value, 4),
            "Target": round(resolved_target, 4) if resolved_target is not None else None,
            "Lower Bound": round(resolved_lower, 4) if resolved_lower is not None else None,
            "Upper Bound": round(resolved_upper, 4) if resolved_upper is not None else None,
            "Variance": round(actual_value - resolved_target, 4) if resolved_target is not None else None,
        }
    ]


def _visual_payload_for_spec(
    dataframe: pl.DataFrame,
    visual: VisualSpec,
    section: SectionSpec,
    semantic_model: SemanticModel,
) -> dict[str, object]:
    if not section.metrics:
        return {"rows": [], "x_key": "label", "y_keys": []}
    primary_metric = section.metrics[0]
    comparison_metric = section.metrics[1] if len(section.metrics) > 1 else None
    grouping = visual.grouping or (section.visuals[0].grouping if section.visuals else visual.grouping)
    visual_kind = report_visual_registry.normalize_visual_kind(visual.kind)
    if visual_kind in {"line_chart", "multi_line_chart", "area_chart", "stacked_area_chart", "sparkline", "run_chart", "calendar_heatmap", "kpi_trend", "rolling_average_chart"} and visual.dimension_names:
        time_field = next(
            (
                name
                for name in visual.dimension_names
                if name in dataframe.columns
                and (
                    name.endswith(("date", "dttm", "datetime", "dt", "_at"))
                    or "time" in name.lower()
                )
            ),
            None,
        ) or primary_metric.source_field_map.get("start_time")
        if time_field and time_field in dataframe.columns:
            rows = _time_rows(dataframe, time_field, primary_metric, comparison_metric)
            if visual_kind == "rolling_average_chart" and rows:
                rows = _rolling_average_rows(rows, primary_metric.name)
                return {"rows": rows, "x_key": "label", "y_keys": [primary_metric.name, "Rolling Average"], "time_grain": "day"}
            return {
                "rows": rows,
                "x_key": "label",
                "y_keys": [key for key in (rows[0].keys() if rows else []) if key != "label"],
                "stack_mode": "stacked" if visual_kind == "stacked_area_chart" else None,
                "time_grain": "day",
            }
    if visual_kind in {"horizontal_bar", "bar_chart", "grouped_bar_chart", "stacked_bar_chart", "percent_stacked_bar", "lollipop_chart", "dot_plot", "dumbbell_chart", "butterfly_chart", "donut_chart", "treemap", "ranked_table"} and grouping and grouping in dataframe.columns:
        rows = _dimension_rows(
            dataframe,
            grouping,
            primary_metric,
            comparison_metric,
            limit=visual.top_n or visual.limit,
        )
        payload: dict[str, object] = {
            "rows": rows,
            "x_key": "label",
            "y_keys": [key for key in (rows[0].keys() if rows else []) if key != "label"],
            "stack_mode": "percent" if visual_kind == "percent_stacked_bar" else "stacked" if visual_kind == "stacked_bar_chart" else None,
            "orientation": "horizontal" if visual_kind in {"horizontal_bar", "butterfly_chart"} else "vertical",
            "top_n": visual.top_n or visual.limit,
        }
        return payload
    if visual_kind in {"matrix_table", "heatmap_table"}:
        parent_dimension = grouping
        child_dimension = visual.breakout or next((name for name in visual.dimension_names if name != grouping and name in dataframe.columns), None)
        if parent_dimension and child_dimension:
            rows = _matrix_rows(
                dataframe,
                parent_dimension,
                child_dimension,
                primary_metric,
                limit=visual.top_n or visual.limit,
            )
            return {"rows": rows, "x_key": "column", "series_key": "row", "y_keys": [primary_metric.name], "top_n": visual.top_n or visual.limit}
    if visual_kind in {"scatter_plot", "bubble_chart", "scatter_trend"} and grouping and comparison_metric is not None:
        rows = _relationship_rows(dataframe, grouping, primary_metric, comparison_metric, limit=visual.top_n or visual.limit)
        return {
            "rows": rows,
            "x_key": primary_metric.name,
            "y_keys": [comparison_metric.name],
            "series_key": "label",
            "size_key": "Comparison Count" if visual_kind == "bubble_chart" else None,
            "top_n": visual.top_n or visual.limit,
        }
    if visual_kind == "correlation_heatmap" and grouping and comparison_metric is not None:
        rows = _correlation_heatmap_rows(dataframe, grouping, primary_metric, comparison_metric)
        return {"rows": rows, "x_key": "x", "series_key": "y", "y_keys": ["Correlation"]}
    if visual_kind == "histogram":
        rows = _distribution_rows(dataframe, primary_metric)
        return {"rows": rows, "x_key": "label", "y_keys": ["Count"]}
    if visual_kind == "box_plot":
        rows = _box_plot_rows(dataframe, primary_metric)
        return {"rows": rows, "x_key": "label", "y_keys": ["min", "q1", "median", "q3", "max"]}
    if visual_kind == "percentile_chart":
        rows = _percentile_rows(dataframe, primary_metric)
        return {"rows": rows, "x_key": "label", "y_keys": [primary_metric.name]}
    if visual_kind == "waterfall_chart":
        base_rows = []
        if visual.dimension_names:
            time_field = next((name for name in visual.dimension_names if name in dataframe.columns and ("time" in name.lower() or "date" in name.lower())), None)
            if time_field:
                base_rows = _time_rows(dataframe, time_field, primary_metric, comparison_metric)
        if not base_rows and grouping and grouping in dataframe.columns:
            base_rows = _dimension_rows(dataframe, grouping, primary_metric, comparison_metric, limit=visual.top_n or visual.limit)
        rows = _waterfall_rows(base_rows, primary_metric.name if base_rows else "Value")
        return {"rows": rows, "x_key": "label", "y_keys": ["Change"], "target_key": "Value"}
    if visual_kind == "funnel_chart" and grouping and grouping in dataframe.columns:
        rows = _dimension_rows(dataframe, grouping, primary_metric, comparison_metric, limit=visual.top_n or visual.limit)
        return {"rows": rows, "x_key": "label", "y_keys": [primary_metric.name]}
    if visual_kind in {"kpi_card", "multi_kpi_panel", "kpi_variance", "bullet_chart", "progress_bar", "traffic_light"}:
        benchmark_policy = _matching_benchmark_policy(
            semantic_model,
            metric_key=primary_metric.metric_key,
            metric_id=primary_metric.metric_id,
            metric_name=primary_metric.name,
        )
        rows = _kpi_visual_rows(
            dataframe,
            primary_metric,
            benchmark_value=getattr(benchmark_policy, "target_value", None),
            lower_bound=getattr(benchmark_policy, "lower_bound_value", None),
            upper_bound=getattr(benchmark_policy, "upper_bound_value", None),
        )
        return {
            "rows": rows,
            "x_key": "label",
            "y_keys": ["Actual"],
            "target_key": "Target",
            "lower_bound_key": "Lower Bound",
            "upper_bound_key": "Upper Bound",
        }
    if visual_kind == "hierarchical_table":
        parent_dimension = grouping
        child_dimension = visual.breakout or next((name for name in visual.dimension_names if name != grouping and name in dataframe.columns), None)
        if parent_dimension and child_dimension:
            rows = _hierarchical_rows(
                dataframe,
                parent_dimension,
                child_dimension,
                primary_metric,
                limit=visual.top_n or visual.limit,
            )
            return {"rows": rows, "x_key": "child", "series_key": "parent", "y_keys": [primary_metric.name]}
    if visual_kind in {"standard_table", "table"}:
        preferred_columns = [
            *(visual.dimension_names or []),
            *[field for metric in section.metrics for field in [*metric.source_fields, *metric.source_field_map.values()] if field],
        ]
        rows = _raw_rows(dataframe, preferred_columns, limit=visual.top_n or visual.limit)
        return {"rows": rows, "x_key": next(iter(rows[0].keys()), "label") if rows else "label", "y_keys": []}
    rows = _raw_rows(dataframe, visual.dimension_names, limit=visual.top_n or visual.limit)
    return {"rows": rows, "x_key": next(iter(rows[0].keys()), "label") if rows else "label", "y_keys": []}


def _compute_section(section: SectionSpec, dataframe: pl.DataFrame, semantic_model: SemanticModel) -> ComputedSectionData:
    scoped_frame = _apply_filters(dataframe, section.visuals[0].filters if section.visuals else [])
    metrics: list[ComputedMetric] = []
    visuals: list[ComputedVisualData] = []
    for metric_spec in section.metrics:
        value, valid_row_count, excluded_row_count = _compute_metric(metric_spec, scoped_frame)
        metrics.append(
            _metric(
                metric_spec,
                value,
                context=metric_spec.description,
                valid_row_count=valid_row_count,
                excluded_row_count=excluded_row_count,
            )
        )
    for visual_spec in section.visuals:
        payload = _visual_payload_for_spec(scoped_frame, visual_spec, section, semantic_model)
        rows = list(payload.get("rows", []))
        visuals.append(
            ComputedVisualData(
                title=visual_spec.title,
                kind=report_visual_registry.normalize_visual_kind(visual_spec.kind),
                section_id=section.section_id,
                question_answered=section.question_answered,
                visual_rationale=visual_spec.visual_rationale,
                context_note=visual_spec.context_note,
                grain_note=section.question_answered,
                x_key=str(payload.get("x_key") or "label"),
                y_keys=[str(key) for key in payload.get("y_keys", [])],
                series_key=str(payload.get("series_key")) if payload.get("series_key") else visual_spec.series_key,
                size_key=str(payload.get("size_key")) if payload.get("size_key") else visual_spec.size_key,
                color_key=str(payload.get("color_key")) if payload.get("color_key") else visual_spec.color_key,
                target_key=str(payload.get("target_key")) if payload.get("target_key") else visual_spec.target_key,
                lower_bound_key=str(payload.get("lower_bound_key")) if payload.get("lower_bound_key") else visual_spec.lower_bound_key,
                upper_bound_key=str(payload.get("upper_bound_key")) if payload.get("upper_bound_key") else visual_spec.upper_bound_key,
                stack_mode=str(payload.get("stack_mode")) if payload.get("stack_mode") else visual_spec.stack_mode,
                orientation=str(payload.get("orientation")) if payload.get("orientation") else visual_spec.orientation,
                time_grain=str(payload.get("time_grain")) if payload.get("time_grain") else visual_spec.time_grain,
                sort_key=str(payload.get("sort_key")) if payload.get("sort_key") else visual_spec.sort_key,
                top_n=int(payload.get("top_n")) if payload.get("top_n") is not None else visual_spec.top_n,
                visual_selection_reason=visual_spec.visual_selection_reason or visual_spec.visual_rationale,
                validation_status=visual_spec.validation_status,
                validation_notes=list(visual_spec.validation_notes),
                renderer_family=visual_spec.renderer_family or report_visual_registry.renderer_family_for_kind(visual_spec.kind),
                supports_chart=visual_spec.supports_chart or report_visual_registry.supports_chart(visual_spec.kind),
                supports_table=visual_spec.supports_table or report_visual_registry.supports_table(visual_spec.kind),
                is_selected=visual_spec.is_selected,
                visual_candidates=list(visual_spec.visual_candidates),
                curated_validated_visuals=list(visual_spec.curated_validated_visuals or visual_spec.visual_candidates),
                advanced_validated_visuals=list(visual_spec.advanced_validated_visuals),
                rows=rows,
            )
        )
    primary_visual = next(
        (
            visual
            for visual in visuals
            if visual.kind not in {"standard_table", "matrix_table", "heatmap_table", "table", "hierarchical_table"} and visual.rows
        ),
        None,
    )
    evidence_rows = next(
        (
            visual.rows
            for visual in visuals
            if visual.kind in {"standard_table", "matrix_table", "heatmap_table", "table", "hierarchical_table"} and visual.rows
        ),
        None,
    )
    primary_value = metrics[0].value if metrics else None
    primary_unit = metrics[0].unit if metrics else None
    top_segment_label, top_segment_value = _top_segment(primary_visual)
    trend_direction = _trend_direction(primary_visual)
    notable_comparisons = _notable_comparisons(primary_visual)
    action_capabilities = _section_action_capabilities(
        semantic_model=semantic_model,
        metrics=metrics,
        visuals=visuals,
        primary_visual=primary_visual,
    )
    exclusions = [
        *(
            [f"{metrics[0].excluded_row_count} rows were excluded from the primary metric."]
            if metrics and metrics[0].excluded_row_count
            else []
        ),
        *list(section.caveats[:2]),
    ]
    key_facts = _section_key_facts(section, metrics, primary_visual)
    return ComputedSectionData(
        section_id=section.section_id,
        title=section.title,
        section_type=section.section_type,
        question_answered=section.question_answered,
        why_this_section_exists=section.why_this_section_exists,
        audience_fit=section.audience_fit,
        relevance_score=section.relevance_score,
        question_match_score=section.question_match_score,
        relevance_reason=section.relevance_reason,
        semantic_group=section.semantic_group,
        metrics=metrics,
        visuals=visuals,
        primary_value=primary_value,
        primary_unit=primary_unit,
        top_segment_label=top_segment_label,
        top_segment_value=top_segment_value,
        trend_direction=trend_direction,  # type: ignore[arg-type]
        notable_comparisons=notable_comparisons,
        exclusions=exclusions,
        key_facts=key_facts,
        narrative=[],
        caveats=list(section.caveats),
        evidence_rows=evidence_rows
        or _raw_rows(
            scoped_frame,
            [
                *(section.visuals[0].dimension_names if section.visuals else []),
                *[
                    field
                    for metric in section.metrics
                    for field in [*metric.source_fields, *metric.source_field_map.values()]
                    if field
                ],
            ],
            limit=8,
        ),
        action_capabilities=action_capabilities,
    )


def build_computed_report_data(
    plan: ReportPlan,
    semantic_model: SemanticModel,
    dataframe: pl.DataFrame,
) -> ComputedReportData:
    sections = [_compute_section(section, dataframe, semantic_model) for section in plan.sections]
    primary_question = _plan_primary_question(plan)
    count_question = report_contract_planner._is_count_or_volume_question(primary_question)
    hero_section_types = {"hero_kpi", "primary_analysis", "trend", "ranked_comparison"}
    hero_candidates = [
        (section, section.metrics[0])
        for section in sections
        if section.metrics
        and section.section_type in hero_section_types
        and section.metrics[0].semantic_validity == "valid"
        and (count_question or not _metric_is_count_only(section.metrics[0]))
        and section.section_id in {
            planned_section.section_id
            for planned_section in plan.sections
            if planned_section.surface == "report"
        }
    ]
    hero_candidates.sort(key=lambda item: _hero_metric_score(item[0], item[1], plan), reverse=True)
    hero_limit = {"executive": 4, "operational": 5, "analyst": 6}.get(plan.report_mode, 4)
    seen_metric_keys: set[str] = set()
    metrics: list[ComputedMetric] = []
    for section, metric in hero_candidates:
        identity = metric.metric_key or metric.semantic_group or _metric_identity(metric)
        if identity in seen_metric_keys:
            continue
        seen_metric_keys.add(identity)
        metrics.append(metric)
        if len(metrics) >= hero_limit:
            break
    if not metrics:
        fallback_candidates = [
            (section, section.metrics[0])
            for section in sections
            if section.metrics
            and section.section_id in {
                planned_section.section_id
                for planned_section in plan.sections
                if planned_section.surface == "report"
            }
            and (count_question or not _metric_is_count_only(section.metrics[0]))
        ]
        if not fallback_candidates:
            fallback_candidates = [
                (section, section.metrics[0])
                for section in sections
                if section.metrics and section.section_id in {
                    planned_section.section_id
                    for planned_section in plan.sections
                    if planned_section.surface == "report"
                }
            ]
        for _section, metric in fallback_candidates:
            identity = metric.metric_key or metric.semantic_group or _metric_identity(metric)
            if identity in seen_metric_keys:
                continue
            seen_metric_keys.add(identity)
            metrics.append(metric)
            if len(metrics) >= hero_limit:
                break
    visuals = [visual for section in sections for visual in section.visuals][:8]
    formula_notes = [
        " | ".join(
            filter(
                None,
                [
                    f"{metric.name}: {metric.formula}",
                    f"sources: {', '.join(metric.source_fields)}" if metric.source_fields else None,
                    (
                        f"excluded rows: {metric.excluded_row_count}"
                        if metric.excluded_row_count is not None
                        else None
                    ),
                ],
            )
        )
        for metric in metrics
        if metric.formula
    ][:8]
    caveats = list(
        dict.fromkeys(
            [
                *plan.assumptions,
                *[item for section in sections for item in section.caveats],
                *semantic_model.warnings[:2],
            ]
        )
    )
    return ComputedReportData(
        session_id=plan.session_id,
        report_mode=plan.report_mode,
        metrics=metrics,
        visuals=visuals,
        sections=sections,
        narrative_summary=[],
        formula_notes=formula_notes,
        caveats=caveats[:8],
    )
