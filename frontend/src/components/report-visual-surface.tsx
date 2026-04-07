"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import * as echarts from "echarts";
import { AlertTriangle, BarChart3, TableProperties } from "lucide-react";

import type { ComputedVisualData } from "@/lib/types";

import { Badge } from "./ui/badge";
import { Button } from "./ui/button";

type RecordRow = Record<string, unknown>;
type RenderState = "loading" | "rendered" | "failed" | "unsupported";
type ViewMode = "chart" | "table";

const VISUAL_ALIASES: Record<string, string> = {
  table: "standard_table",
  hierarchical_table: "matrix_table",
  kpi_row: "multi_kpi_panel",
};

const TABLE_KINDS = new Set(["standard_table", "matrix_table", "heatmap_table"]);
const KPI_KINDS = new Set([
  "kpi_card",
  "multi_kpi_panel",
  "kpi_trend",
  "kpi_variance",
  "bullet_chart",
  "progress_bar",
  "traffic_light",
]);
const CATEGORY_KINDS = new Set([
  "bar_chart",
  "horizontal_bar",
  "grouped_bar_chart",
  "stacked_bar_chart",
  "percent_stacked_bar",
  "lollipop_chart",
  "dot_plot",
  "dumbbell_chart",
  "butterfly_chart",
  "line_chart",
  "multi_line_chart",
  "area_chart",
  "stacked_area_chart",
  "sparkline",
  "rolling_average_chart",
  "run_chart",
]);
const SCATTER_KINDS = new Set(["scatter_plot", "bubble_chart", "scatter_trend"]);
const PART_TO_WHOLE_KINDS = new Set(["donut_chart", "treemap", "funnel_chart"]);
const HEATMAP_KINDS = new Set(["correlation_heatmap", "calendar_heatmap"]);

function normalizeVisualKind(kind: string | null | undefined) {
  const normalized = String(kind ?? "").trim();
  return VISUAL_ALIASES[normalized] ?? normalized;
}

function formatKey(value: string) {
  return value.replace(/_/g, " ").replace(/\s+/g, " ").trim().replace(/\b\w/g, (match) => match.toUpperCase());
}

function formatCellValue(value: unknown) {
  if (value == null) {
    return "N/A";
  }
  if (typeof value === "number") {
    return new Intl.NumberFormat("en-US", { maximumFractionDigits: Math.abs(value) >= 100 ? 0 : 2 }).format(value);
  }
  return String(value);
}

function toNumber(value: unknown) {
  if (typeof value === "number") {
    return Number.isFinite(value) ? value : null;
  }
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function isTimeVisual(kind: string) {
  return ["line_chart", "multi_line_chart", "area_chart", "stacked_area_chart", "sparkline", "rolling_average_chart", "run_chart", "calendar_heatmap", "kpi_trend"].includes(kind);
}

function supportsTopN(kind: string) {
  return [
    "bar_chart",
    "horizontal_bar",
    "grouped_bar_chart",
    "stacked_bar_chart",
    "percent_stacked_bar",
    "lollipop_chart",
    "dot_plot",
    "dumbbell_chart",
    "butterfly_chart",
    "donut_chart",
    "treemap",
    "funnel_chart",
    "ranked_table",
    "standard_table",
    "matrix_table",
    "heatmap_table",
  ].includes(kind);
}

function deriveMetricKeys(visual: ComputedVisualData, rows: RecordRow[]) {
  const explicit = (visual.y_keys ?? []).filter(Boolean);
  if (explicit.length > 0) {
    return explicit;
  }
  const keys = Object.keys(rows[0] ?? {});
  return keys.filter((key) => key !== (visual.x_key ?? "label") && key !== (visual.series_key ?? "") && toNumber(rows[0]?.[key]) != null);
}

function firstKey(row: RecordRow | undefined) {
  return row ? Object.keys(row)[0] ?? "label" : "label";
}

function uniqueValues(values: string[]) {
  return Array.from(new Set(values));
}

function buildCategorySeries(
  rows: RecordRow[],
  {
    xKey,
    yKeys,
    seriesKey,
  }: {
    xKey: string;
    yKeys: string[];
    seriesKey: string | null;
  },
) {
  if (!seriesKey) {
    const categories = rows.map((row) => String(row[xKey] ?? ""));
    const series = yKeys.map((metricKey) => ({
      name: formatKey(metricKey),
      data: rows.map((row) => toNumber(row[metricKey]) ?? 0),
    }));
    return { categories, series };
  }

  const categories = uniqueValues(rows.map((row) => String(row[xKey] ?? "")));
  const seriesNames = uniqueValues(rows.map((row) => String(row[seriesKey] ?? "")));
  const metricKey = yKeys[0];
  const series = seriesNames.map((name) => ({
    name: formatKey(name),
    data: categories.map((category) => {
      const match = rows.find((row) => String(row[xKey] ?? "") === category && String(row[seriesKey] ?? "") === name);
      return toNumber(match?.[metricKey]) ?? 0;
    }),
  }));
  return { categories, series };
}

function buildChartOption(
  visual: ComputedVisualData,
  rows: RecordRow[],
  metricKey: string | null,
): { option?: echarts.EChartsOption; error?: string; unsupported?: boolean } {
  const kind = normalizeVisualKind(visual.kind);
  const xKey = visual.x_key ?? firstKey(rows[0]);
  const yKeys = deriveMetricKeys(visual, rows);
  const selectedMetric = metricKey && yKeys.includes(metricKey) ? metricKey : yKeys[0] ?? null;
  const palette = ["#1e6a64", "#b06a2d", "#8a4747", "#567a8b", "#7a4f7f"];

  if (rows.length === 0) {
    return { error: "No visual rows were generated for this section." };
  }

  if (KPI_KINDS.has(kind) || TABLE_KINDS.has(kind) || kind === "ranked_table") {
    return { unsupported: true, error: "This visual uses a non-chart renderer." };
  }

  if (CATEGORY_KINDS.has(kind)) {
    const effectiveYKeys = selectedMetric && ["lollipop_chart", "dot_plot", "sparkline"].includes(kind) ? [selectedMetric] : yKeys;
    if (!xKey || effectiveYKeys.length === 0) {
      return { error: "The visual payload is missing the x-axis or numeric series keys required for chart rendering." };
    }
    const { categories, series } = buildCategorySeries(rows, {
      xKey,
      yKeys: effectiveYKeys,
      seriesKey: visual.series_key ?? null,
    });
    if (kind === "butterfly_chart") {
      const mirroredSeries = series.slice(0, 2);
      if (mirroredSeries.length !== 2) {
        return { error: "The butterfly chart requires exactly two comparable series in the current section payload." };
      }
      const leftValues = mirroredSeries[0].data.map((value) => -(Math.abs(value) || 0));
      const rightValues = mirroredSeries[1].data.map((value) => Math.abs(value) || 0);
      const maxAbs = Math.max(
        ...leftValues.map((value) => Math.abs(value)),
        ...rightValues.map((value) => Math.abs(value)),
        1,
      );
      return {
        option: {
          color: [palette[1], palette[0]],
          animationDuration: 350,
          tooltip: { trigger: "axis" },
          legend: { top: 0 },
          grid: { left: 28, right: 20, top: 44, bottom: 42, containLabel: true },
          xAxis: {
            type: "value",
            min: -maxAbs,
            max: maxAbs,
            axisLabel: {
              color: "#627273",
              formatter: (value: number) => formatCellValue(Math.abs(value)),
            },
            splitLine: { lineStyle: { color: "rgba(31,44,44,0.08)" } },
          },
          yAxis: {
            type: "category",
            data: categories,
            axisLabel: { color: "#627273" },
            axisLine: { lineStyle: { color: "rgba(31,44,44,0.14)" } },
          },
          series: [
            {
              type: "bar",
              name: mirroredSeries[0].name,
              data: leftValues,
              barMaxWidth: 20,
              itemStyle: { color: palette[1] },
            },
            {
              type: "bar",
              name: mirroredSeries[1].name,
              data: rightValues,
              barMaxWidth: 20,
              itemStyle: { color: palette[0] },
            },
          ],
        },
      };
    }
    const orientation = visual.orientation ?? (kind === "horizontal_bar" ? "horizontal" : "vertical");
    const isLine = ["line_chart", "multi_line_chart", "area_chart", "stacked_area_chart", "sparkline", "rolling_average_chart", "run_chart"].includes(kind);
    const isArea = ["area_chart", "stacked_area_chart"].includes(kind);
    const isStacked = ["stacked_bar_chart", "stacked_area_chart", "percent_stacked_bar"].includes(kind);
    const seriesConfig: echarts.SeriesOption[] = series.map((item, index) => {
      const values = [...item.data];
      if (kind === "percent_stacked_bar") {
        const totals = categories.map((_, categoryIndex) => series.reduce((sum, current) => sum + (current.data[categoryIndex] ?? 0), 0));
        for (let categoryIndex = 0; categoryIndex < values.length; categoryIndex += 1) {
          values[categoryIndex] = totals[categoryIndex] ? (values[categoryIndex] / totals[categoryIndex]) * 100 : 0;
        }
      }
      if (kind === "dot_plot") {
        return {
          type: "scatter" as const,
          name: item.name,
          symbolSize: 14,
          data: values,
          emphasis: { focus: "series" as const },
        };
      }
      if (kind === "lollipop_chart") {
        return {
          type: "bar" as const,
          name: item.name,
          data: values,
          barWidth: 8,
          itemStyle: { color: palette[index % palette.length], borderRadius: 999 },
        };
      }
      return {
        type: (isLine ? "line" : "bar") as "line" | "bar",
        name: item.name,
        data: values,
        smooth: isLine,
        areaStyle: isArea ? { opacity: 0.16 } : undefined,
        stack: isStacked ? "total" : undefined,
        barMaxWidth: orientation === "horizontal" ? 22 : 44,
        itemStyle: { color: palette[index % palette.length] },
        lineStyle: { width: 3 },
      };
    });
    const categoryAxis = {
      type: "category",
      data: categories,
      axisLabel: { color: "#627273" },
      axisLine: { lineStyle: { color: "rgba(31,44,44,0.14)" } },
    } as const;
    const valueAxis = {
      type: "value",
      axisLabel: { color: "#627273" },
      splitLine: { lineStyle: { color: "rgba(31,44,44,0.08)" } },
      max: kind === "percent_stacked_bar" ? 100 : undefined,
    } as const;
    return {
      option: {
        color: palette,
        animationDuration: 350,
        tooltip: { trigger: isLine || kind === "dot_plot" ? "axis" : "item" },
        legend: series.length > 1 ? { top: 0 } : undefined,
        grid: { left: 28, right: 20, top: series.length > 1 ? 44 : 24, bottom: 42, containLabel: true },
        xAxis: orientation === "horizontal" ? valueAxis : categoryAxis,
        yAxis: orientation === "horizontal" ? categoryAxis : valueAxis,
        series: seriesConfig,
      },
    };
  }

  if (SCATTER_KINDS.has(kind)) {
    const xMetric = visual.x_key ?? selectedMetric;
    const yMetric = selectedMetric ?? yKeys[0] ?? null;
    if (!xMetric || !yMetric) {
      return { error: "The scatter-style visual is missing the numeric fields required for plotting." };
    }
    return {
      option: {
        color: palette,
        animationDuration: 350,
        tooltip: { trigger: "item" },
        grid: { left: 30, right: 20, top: 24, bottom: 42, containLabel: true },
        xAxis: {
          type: "value",
          name: formatKey(xMetric),
          axisLabel: { color: "#627273" },
          splitLine: { lineStyle: { color: "rgba(31,44,44,0.08)" } },
        },
        yAxis: {
          type: "value",
          name: formatKey(yMetric),
          axisLabel: { color: "#627273" },
          splitLine: { lineStyle: { color: "rgba(31,44,44,0.08)" } },
        },
        series: [
          {
            type: "scatter",
            symbolSize: (value: number[]) => {
              if (kind !== "bubble_chart") {
                return 12;
              }
              return Math.max(10, Math.min(36, value[2] ?? 12));
            },
            data: rows
              .map((row) => {
                const xValue = toNumber(row[xMetric]);
                const yValue = toNumber(row[yMetric]);
                if (xValue == null || yValue == null) {
                  return null;
                }
                const bubbleSize = visual.size_key ? toNumber(row[visual.size_key]) ?? 12 : 12;
                return {
                  name: String(row[visual.series_key ?? "label"] ?? row.label ?? ""),
                  value: [xValue, yValue, bubbleSize],
                };
              })
              .filter(Boolean),
          },
        ],
      },
    };
  }

  if (HEATMAP_KINDS.has(kind)) {
    const yKey = visual.series_key ?? (kind === "calendar_heatmap" ? "series" : "y");
    const valueKey = selectedMetric ?? yKeys[0] ?? null;
    if (!xKey || !valueKey) {
      return { error: "The heatmap visual is missing the keys required for rendering." };
    }
    const xCategories = uniqueValues(rows.map((row) => String(row[xKey] ?? "")));
    const yCategories = uniqueValues(rows.map((row) => String(row[yKey] ?? "")));
    return {
      option: {
        tooltip: { position: "top" },
        grid: { left: 34, right: 24, top: 24, bottom: 42, containLabel: true },
        xAxis: { type: "category", data: xCategories, axisLabel: { color: "#627273" } },
        yAxis: { type: "category", data: yCategories, axisLabel: { color: "#627273" } },
        visualMap: { min: 0, max: Math.max(...rows.map((row) => toNumber(row[valueKey]) ?? 0), 1), calculable: false, orient: "horizontal", left: "center", bottom: 0 },
        series: [
          {
            type: "heatmap",
            data: rows.map((row) => [xCategories.indexOf(String(row[xKey] ?? "")), yCategories.indexOf(String(row[yKey] ?? "")), toNumber(row[valueKey]) ?? 0]),
            label: { show: true, color: "#1f2828", formatter: ({ value }) => String((value as number[])[2] ?? "") },
          },
        ],
      },
    };
  }

  if (kind === "box_plot") {
    const requiredKeys = ["min", "q1", "median", "q3", "max"];
    if (!requiredKeys.every((key) => rows[0]?.[key] != null)) {
      return { error: "The box plot payload is missing one or more quartile values." };
    }
    return {
      option: {
        tooltip: { trigger: "item" },
        grid: { left: 30, right: 20, top: 24, bottom: 42, containLabel: true },
        xAxis: { type: "category", data: rows.map((row) => String(row[xKey] ?? row.label ?? "")), axisLabel: { color: "#627273" } },
        yAxis: { type: "value", axisLabel: { color: "#627273" }, splitLine: { lineStyle: { color: "rgba(31,44,44,0.08)" } } },
        series: [
          {
            type: "boxplot",
            data: rows.map((row) => requiredKeys.map((key) => toNumber(row[key]) ?? 0)),
            itemStyle: { color: "#d8ebe8", borderColor: "#1e6a64" },
          },
        ],
      },
    };
  }

  if (kind === "waterfall_chart") {
    const categories = rows.map((row) => String(row[xKey] ?? row.label ?? ""));
    const changes = rows.map((row) => toNumber(row.Change) ?? 0);
    const baseline = changes.map((_, index) => {
      if (index === 0) {
        return 0;
      }
      return changes.slice(0, index).reduce((sum, value) => sum + value, 0);
    });
    return {
      option: {
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
        grid: { left: 30, right: 20, top: 24, bottom: 42, containLabel: true },
        xAxis: { type: "category", data: categories, axisLabel: { color: "#627273" } },
        yAxis: { type: "value", axisLabel: { color: "#627273" }, splitLine: { lineStyle: { color: "rgba(31,44,44,0.08)" } } },
        series: [
          { type: "bar", stack: "total", itemStyle: { color: "rgba(0,0,0,0)" }, emphasis: { itemStyle: { color: "rgba(0,0,0,0)" } }, data: baseline },
          { type: "bar", stack: "total", data: changes, itemStyle: { color: "#1e6a64" } },
        ],
      },
    };
  }

  if (PART_TO_WHOLE_KINDS.has(kind)) {
    const valueKey = selectedMetric ?? yKeys[0] ?? null;
    if (!valueKey) {
      return { error: "The part-to-whole visual is missing a numeric measure." };
    }
    const data = rows.map((row) => ({ name: String(row[xKey] ?? row.label ?? "Item"), value: toNumber(row[valueKey]) ?? 0 }));
    if (kind === "treemap") {
      return {
        option: {
          tooltip: { trigger: "item" },
          series: [{ type: "treemap", roam: false, data, breadcrumb: { show: false } }],
        },
      };
    }
    if (kind === "funnel_chart") {
      return {
        option: {
          tooltip: { trigger: "item" },
          series: [{ type: "funnel", top: 20, bottom: 20, width: "80%", data }],
        },
      };
    }
    return {
      option: {
        tooltip: { trigger: "item" },
        legend: { bottom: 0 },
        series: [{ type: "pie", radius: ["48%", "72%"], avoidLabelOverlap: true, data }],
      },
    };
  }

  return { unsupported: true, error: `Visual kind '${kind}' does not have a live renderer yet.` };
}

function VisualErrorState({
  title,
  detail,
  tone = "warning",
}: {
  title: string;
  detail: string;
  tone?: "warning" | "neutral";
}) {
  return (
    <div
      className={`rounded-[20px] border p-4 ${tone === "warning" ? "border-amber-200 bg-amber-50/70" : "border-line bg-white/80"}`}
      data-testid="visual-error-state"
    >
      <div className="flex items-center gap-2">
        <AlertTriangle className={`h-4 w-4 ${tone === "warning" ? "text-amber-700" : "text-muted-foreground"}`} />
        <p className="text-sm font-semibold text-foreground">{title}</p>
      </div>
      <p className="mt-2 text-sm leading-6 text-muted">{detail}</p>
    </div>
  );
}

function VisualTable({ rows }: { rows: RecordRow[] }) {
  const headers = Object.keys(rows[0] ?? {});
  if (rows.length === 0 || headers.length === 0) {
    return <VisualErrorState title="No table rows available" detail="The section did not return any rows for table rendering." tone="neutral" />;
  }
  return (
    <div className="overflow-x-auto rounded-[18px] border border-line bg-white">
      <table className="min-w-full text-left text-sm">
        <thead className="bg-surface text-xs uppercase tracking-[0.14em] text-muted">
          <tr>
            {headers.map((header) => (
              <th key={header} className="px-4 py-3 font-medium">{formatKey(header)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIndex) => (
            <tr key={`row-${rowIndex}`} className="border-t border-line/70">
              {headers.map((header) => (
                <td key={`${rowIndex}-${header}`} className="px-4 py-3 text-muted">{formatCellValue(row[header])}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function KpiSurface({ visual, rows }: { visual: ComputedVisualData; rows: RecordRow[] }) {
  if (rows.length === 0) {
    return <VisualErrorState title="KPI payload is empty" detail="The section did not emit any KPI rows." />;
  }
  const primaryRow = rows[0];
  const actualValue = toNumber(primaryRow.Actual) ?? 0;
  const targetValue = toNumber(primaryRow[visual.target_key ?? "Target"]);
  const lowerBound = toNumber(primaryRow[visual.lower_bound_key ?? "Lower Bound"]);
  const upperBound = toNumber(primaryRow[visual.upper_bound_key ?? "Upper Bound"]);
  const variance = toNumber(primaryRow.Variance);
  const hasBenchmark = targetValue != null || lowerBound != null || upperBound != null;
  const progress = targetValue ? Math.max(0, Math.min(100, (actualValue / targetValue) * 100)) : 0;
  const statusTone =
    hasBenchmark && lowerBound != null && upperBound != null
      ? actualValue >= lowerBound && actualValue <= upperBound
        ? "accent"
        : "warning"
      : "accent";

  if (normalizeVisualKind(visual.kind) === "multi_kpi_panel") {
    const cards = rows.slice(0, 4);
    return (
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {cards.map((row, index) => (
          <div key={`kpi-${index}`} className="rounded-[18px] border border-line bg-white p-4">
            <p className="text-xs uppercase tracking-[0.14em] text-muted">{formatCellValue(row.label)}</p>
            <p className="mt-2 text-2xl font-semibold text-foreground">{formatCellValue(row.Actual)}</p>
            {row.Target != null ? <p className="mt-1 text-sm text-muted">Target: {formatCellValue(row.Target)}</p> : null}
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className="space-y-4 rounded-[18px] border border-line bg-white p-5">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={statusTone}>Actual {formatCellValue(actualValue)}</Badge>
        {targetValue != null ? <Badge tone="neutral">Target {formatCellValue(targetValue)}</Badge> : null}
        {variance != null ? <Badge tone={variance >= 0 ? "accent" : "warning"}>{variance >= 0 ? "Above target" : "Below target"} {formatCellValue(Math.abs(variance))}</Badge> : null}
      </div>
      <div>
        <p className="text-xs uppercase tracking-[0.14em] text-muted">{formatCellValue(primaryRow.label ?? "Metric")}</p>
        <p className="mt-2 text-3xl font-semibold text-foreground">{formatCellValue(actualValue)}</p>
      </div>
      {hasBenchmark && ["progress_bar", "bullet_chart", "kpi_variance", "traffic_light", "kpi_card", "kpi_trend"].includes(normalizeVisualKind(visual.kind)) ? (
        <div className="space-y-2">
          <div className="h-3 overflow-hidden rounded-full bg-surface">
            <div className={`h-full rounded-full ${statusTone === "accent" ? "bg-accent" : "bg-amber-600"}`} style={{ width: `${progress}%` }} />
          </div>
          <div className="flex flex-wrap gap-3 text-xs text-muted">
            {lowerBound != null ? <span>Lower bound: {formatCellValue(lowerBound)}</span> : null}
            {upperBound != null ? <span>Upper bound: {formatCellValue(upperBound)}</span> : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}

function visualIdentity(visual: ComputedVisualData, index: number) {
  return `${visual.section_id ?? "section"}:${visual.kind}:${index}`;
}

function preferredVisualIndex(visuals: ComputedVisualData[]) {
  const selectedIndex = visuals.findIndex((visual) => visual.is_selected);
  if (selectedIndex >= 0) {
    return selectedIndex;
  }
  const chartIndex = visuals.findIndex((visual) => visual.supports_chart && (visual.rows?.length ?? 0) > 0);
  if (chartIndex >= 0) {
    return chartIndex;
  }
  const populatedIndex = visuals.findIndex((visual) => (visual.rows?.length ?? 0) > 0);
  return populatedIndex >= 0 ? populatedIndex : 0;
}

export function ReportVisualSurface({ visuals }: { visuals: ComputedVisualData[] }) {
  const chartRef = useRef<HTMLDivElement | null>(null);
  const chartInstanceRef = useRef<echarts.ECharts | null>(null);
  const availableVisuals = useMemo(() => visuals.filter(Boolean), [visuals]);
  const defaultVisualIndex = useMemo(() => preferredVisualIndex(availableVisuals), [availableVisuals]);
  const [selectedVisualOverrideId, setSelectedVisualOverrideId] = useState<string>("");
  const selectedVisualId = useMemo(() => {
    const availableKeys = new Set(availableVisuals.map((visual, index) => visualIdentity(visual, index)));
    if (selectedVisualOverrideId && availableKeys.has(selectedVisualOverrideId)) {
      return selectedVisualOverrideId;
    }
    const nextVisual = availableVisuals[defaultVisualIndex];
    return nextVisual ? visualIdentity(nextVisual, defaultVisualIndex) : "";
  }, [availableVisuals, defaultVisualIndex, selectedVisualOverrideId]);
  const selectedVisualEntry = useMemo(() => {
    return availableVisuals
      .map((visual, index) => ({ visual, index, key: visualIdentity(visual, index) }))
      .find((entry) => entry.key === selectedVisualId)
      ?? (availableVisuals[defaultVisualIndex]
        ? { visual: availableVisuals[defaultVisualIndex], index: defaultVisualIndex, key: visualIdentity(availableVisuals[defaultVisualIndex], defaultVisualIndex) }
        : null);
  }, [availableVisuals, defaultVisualIndex, selectedVisualId]);
  const visual = selectedVisualEntry?.visual ?? null;
  const normalizedKind = normalizeVisualKind(visual?.kind);
  const rows = useMemo(() => (((visual?.rows ?? []) as RecordRow[])), [visual?.rows]);
  const metricKeys = useMemo(() => (visual ? deriveMetricKeys(visual, rows) : []), [visual, rows]);
  const [metricKey, setMetricKey] = useState<string | null>(null);
  const defaultTopN = useMemo(
    () => Math.max(3, Math.min((visual?.top_n ?? Math.min(rows.length, 8) ?? 8), rows.length || 8)),
    [visual?.top_n, rows.length],
  );
  const [topN, setTopN] = useState<number | null>(null);
  const [viewMode, setViewMode] = useState<ViewMode>("chart");
  const [renderState, setRenderState] = useState<RenderState>("loading");
  const [renderDetail, setRenderDetail] = useState<string>("");
  const resolvedMetricKey = metricKeys.includes(metricKey ?? "") ? metricKey : (metricKeys[0] ?? null);
  const resolvedTopN = useMemo(
    () => Math.max(1, Math.min(topN ?? defaultTopN, rows.length || defaultTopN)),
    [defaultTopN, rows.length, topN],
  );
  const resolvedViewMode = useMemo<ViewMode>(() => {
    if (!visual) {
      return "chart";
    }
    if (KPI_KINDS.has(normalizedKind)) {
      return "chart";
    }
    if (!visual.supports_chart && visual.supports_table) {
      return "table";
    }
    if (!visual.supports_table && visual.supports_chart) {
      return "chart";
    }
    return viewMode;
  }, [normalizedKind, viewMode, visual]);

  const visibleRows = useMemo(() => {
    if (!supportsTopN(normalizedKind)) {
      return rows;
    }
    return rows.slice(0, resolvedTopN);
  }, [normalizedKind, resolvedTopN, rows]);
  const showTableFallback =
    !KPI_KINDS.has(normalizedKind) &&
    visibleRows.length > 0 &&
    (renderState === "failed" || renderState === "unsupported");
  const effectiveViewMode: ViewMode = showTableFallback ? "table" : resolvedViewMode;

  useEffect(() => {
    const updateRenderState = (nextState: RenderState, nextDetail = "") => {
      window.requestAnimationFrame(() => {
        setRenderState(nextState);
        setRenderDetail(nextDetail);
      });
    };
    if (!visual) {
      updateRenderState("failed", "No visual payload is available for this section.");
      return;
    }
    if (resolvedViewMode !== "chart") {
      chartInstanceRef.current?.dispose();
      chartInstanceRef.current = null;
      updateRenderState("rendered");
      return;
    }

    if (KPI_KINDS.has(normalizedKind)) {
      updateRenderState("rendered");
      return;
    }

    if (TABLE_KINDS.has(normalizedKind) || normalizedKind === "ranked_table") {
      updateRenderState("unsupported", "This visual is table-first. Switch to the table view to inspect it.");
      return;
    }

    if (!chartRef.current) {
      return;
    }

    const payload = buildChartOption(visual, visibleRows, resolvedMetricKey);
    if (payload.unsupported) {
      chartInstanceRef.current?.dispose();
      chartInstanceRef.current = null;
      updateRenderState("unsupported", payload.error ?? "This visual kind is not supported by the live renderer yet.");
      return;
    }
    if (!payload.option) {
      chartInstanceRef.current?.dispose();
      chartInstanceRef.current = null;
      updateRenderState("failed", payload.error ?? "The chart payload could not be translated into a renderable option.");
      return;
    }

    try {
      updateRenderState("loading");
      const chart = chartInstanceRef.current ?? echarts.init(chartRef.current, undefined, { renderer: "canvas" });
      chartInstanceRef.current = chart;
      chart.setOption(payload.option, true);
      chart.resize();
      const resizeObserver = new ResizeObserver(() => chart.resize());
      resizeObserver.observe(chartRef.current);
      updateRenderState("rendered");
      return () => {
        resizeObserver.disconnect();
      };
    } catch (error) {
      chartInstanceRef.current?.dispose();
      chartInstanceRef.current = null;
      updateRenderState("failed", error instanceof Error ? error.message : "Unknown chart rendering failure.");
      return undefined;
    }
  }, [normalizedKind, resolvedMetricKey, resolvedViewMode, visibleRows, visual]);

  useEffect(() => {
    return () => {
      chartInstanceRef.current?.dispose();
      chartInstanceRef.current = null;
    };
  }, []);

  const supportsChartView = Boolean(visual?.supports_chart) || KPI_KINDS.has(normalizedKind);
  const supportsTableToggle = rows.length > 0 && !KPI_KINDS.has(normalizedKind);
  const supportsMetricToggle = metricKeys.length > 1 && !TABLE_KINDS.has(normalizedKind);
  const supportsTimeWindow = isTimeVisual(normalizedKind) && rows.length > 8;

  if (!visual) {
    return <VisualErrorState title="No visual payload available" detail="This section does not currently have a renderable visual payload." />;
  }

  return (
    <div className="space-y-3" data-testid="report-visual-surface">
      {availableVisuals.length > 1 ? (
        <div className="flex flex-wrap gap-2" data-testid="visual-alternates">
          {availableVisuals.map((candidateVisual, index) => {
            const key = visualIdentity(candidateVisual, index);
            const isActive = key === selectedVisualEntry?.key;
            const candidateKind = normalizeVisualKind(candidateVisual.kind);
            return (
              <Button
                key={key}
                type="button"
                variant={isActive ? "primary" : "secondary"}
                className="min-w-[160px] px-3 py-2 text-left text-xs"
                onClick={() => setSelectedVisualOverrideId(key)}
                data-testid={`visual-alternate-${candidateKind}-${index}`}
                title={candidateVisual.visual_selection_reason ?? candidateVisual.validation_status ?? formatKey(candidateKind)}
              >
                <span className="flex flex-col gap-1">
                  <span className="font-medium">{formatKey(candidateKind)}</span>
                  <span className="line-clamp-2 text-[11px] leading-4 text-muted">
                    {candidateVisual.visual_selection_reason ?? candidateVisual.validation_status ?? "Validated alternate"}
                  </span>
                </span>
              </Button>
            );
          })}
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="neutral" data-testid="selected-visual-kind">{formatKey(normalizedKind)}</Badge>
        {visual.validation_status ? <Badge tone={visual.validation_status === "validated" ? "accent" : "warning"}>{formatKey(visual.validation_status)}</Badge> : null}
        {visual.renderer_family ? <Badge tone="neutral">{formatKey(visual.renderer_family)}</Badge> : null}
        {visual.visual_selection_reason ? <p className="text-xs leading-5 text-muted">{visual.visual_selection_reason}</p> : null}
      </div>

      <div className="flex flex-wrap gap-2" data-testid="visual-controls">
        {supportsTableToggle ? (
          <div className="inline-flex rounded-full border border-line bg-white p-1">
            {supportsChartView ? (
                <Button
                  type="button"
                  variant={effectiveViewMode === "chart" ? "primary" : "ghost"}
                  className="px-3 py-2 text-xs"
                  onClick={() => setViewMode("chart")}
                  disabled={KPI_KINDS.has(normalizedKind)}
                data-testid="visual-view-chart"
              >
                <BarChart3 className="mr-2 h-4 w-4" />
                Chart
              </Button>
            ) : null}
            <Button
              type="button"
              variant={effectiveViewMode === "table" ? "primary" : "ghost"}
              className="px-3 py-2 text-xs"
              onClick={() => setViewMode("table")}
              data-testid="visual-view-table"
            >
              <TableProperties className="mr-2 h-4 w-4" />
              Table
            </Button>
          </div>
        ) : null}
        {supportsMetricToggle ? (
          <select
            value={resolvedMetricKey ?? ""}
            onChange={(event) => setMetricKey(event.target.value)}
            data-testid="visual-metric-toggle"
            className="rounded-full border border-line bg-white px-3 py-2 text-sm text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
          >
            {metricKeys.map((key) => (
              <option key={key} value={key}>{formatKey(key)}</option>
            ))}
          </select>
        ) : null}
        {supportsTopN(normalizedKind) && rows.length > 5 ? (
          <select
            value={String(resolvedTopN)}
            onChange={(event) => setTopN(Number(event.target.value))}
            data-testid="visual-topn-toggle"
            className="rounded-full border border-line bg-white px-3 py-2 text-sm text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
          >
            {[5, 8, 10, 12].filter((value) => value <= rows.length).map((value) => (
              <option key={value} value={value}>Top {value}</option>
            ))}
            <option value={rows.length}>All rows</option>
          </select>
        ) : null}
        {supportsTimeWindow ? (
          <p className="rounded-full border border-line bg-white px-3 py-2 text-xs text-muted">Time window: latest {visibleRows.length} plotted periods</p>
        ) : null}
      </div>

      {effectiveViewMode === "table" ? (
        <div className="space-y-3">
          {showTableFallback ? (
            <VisualErrorState
              title="Showing table fallback"
              detail={
                renderDetail
                || "The chart renderer could not draw this section cleanly, so the tabular payload is shown instead."
              }
              tone="neutral"
            />
          ) : null}
          <VisualTable rows={visibleRows} />
        </div>
      ) : KPI_KINDS.has(normalizedKind) ? (
        <KpiSurface visual={visual} rows={visibleRows} />
      ) : (
        <div className="space-y-3">
          <div
            ref={chartRef}
            className="report-chart-shell h-[320px] w-full rounded-[22px] border border-line bg-white"
            data-testid="visual-chart-shell"
          />
          {renderState === "loading" ? <p className="text-sm text-muted">Rendering visual...</p> : null}
          {renderState === "failed" && !showTableFallback ? (
            <VisualErrorState
              title="Visual rendering failed"
              detail={renderDetail || "The chart data was present, but the renderer could not draw this visual."}
            />
          ) : null}
          {renderState === "unsupported" && !showTableFallback ? (
            <VisualErrorState
              title="Visual renderer unavailable"
              detail={renderDetail || "This visual kind does not have a live renderer yet."}
            />
          ) : null}
        </div>
      )}

      {visual.validation_notes?.length ? (
        <div className="space-y-1 rounded-[18px] border border-line bg-white/80 p-3">
          {visual.validation_notes.map((note, index) => (
            <p key={`validation-note-${index}`} className="text-xs leading-5 text-muted">{note}</p>
          ))}
        </div>
      ) : null}
    </div>
  );
}
