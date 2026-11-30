"use client";

import React, { useMemo } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, Info } from "lucide-react";
import type { LabTestTrendResponse, LabTrendPoint } from "@/lib/types/api";
import { Card } from "@/components/ui/Primitives";
import {
  formatDateTime,
  formatDerivedRangeLabel,
  formatReferenceRange,
  formatShortChartDate,
} from "@/lib/utils/format";

interface ChartDatum {
  index: number;
  charttime: string;
  shortDate: string;
  valuenum: number;
  valueuom: string | null;
  hadm_id: number | null;
  source_abnormal_flag: string | null;
  derived_range_status: string;
  ref_range_lower: number | null;
  ref_range_upper: number | null;
  has_duplicate_charttime: boolean;
  source_reference: string;
}

interface CustomTooltipProps {
  active?: boolean;
  payload?: Array<{ payload: ChartDatum }>;
}

function LabTooltip({ active, payload }: CustomTooltipProps) {
  if (!active || !payload || payload.length === 0) return null;
  const point = payload[0].payload;

  return (
    <div className="max-w-xs rounded-xl border border-clinical-border bg-white p-3 text-xs shadow-lg">
      <p className="font-semibold text-clinical-ink">{formatDateTime(point.charttime)}</p>
      <p className="mt-1 text-sm font-semibold text-clinical-accent-dark">
        {point.valuenum} {point.valueuom ?? ""}
      </p>
      <div className="mt-2 space-y-1 text-[11px] text-clinical-muted">
        <p>
          Reference range:{" "}
          <span className="font-medium text-clinical-ink">
            {formatReferenceRange(point.ref_range_lower, point.ref_range_upper, point.valueuom)}
          </span>
        </p>
        <p>
          Source abnormal flag:{" "}
          <span className="font-medium text-clinical-ink">
            {point.source_abnormal_flag ?? "None recorded"}
          </span>
        </p>
        <p>
          Derived range status:{" "}
          <span className="font-medium text-clinical-ink">
            {formatDerivedRangeLabel(point.derived_range_status)}
          </span>
        </p>
        <p>hadm_id: {point.hadm_id ?? "NULL"}</p>
        {point.has_duplicate_charttime ? (
          <p className="text-clinical-warn">Multiple measurements share this exact charttime.</p>
        ) : null}
        <p className="font-mono text-[10px] text-clinical-muted">{point.source_reference}</p>
      </div>
    </div>
  );
}

export function LabTrendChart({ trend }: { trend: LabTestTrendResponse }) {
  const numericPoints = useMemo<ChartDatum[]>(() => {
    return trend.points
      .filter((pt): pt is LabTrendPoint & { valuenum: number } => pt.valuenum !== null)
      .map((pt, index) => ({
        index,
        charttime: pt.charttime,
        shortDate: formatShortChartDate(pt.charttime),
        valuenum: pt.valuenum,
        valueuom: pt.valueuom,
        hadm_id: pt.hadm_id,
        source_abnormal_flag: pt.source_abnormal_flag,
        derived_range_status: pt.derived_range_status,
        ref_range_lower: pt.ref_range_lower,
        ref_range_upper: pt.ref_range_upper,
        has_duplicate_charttime: pt.has_duplicate_charttime,
        source_reference: pt.source_reference,
      }));
  }, [trend.points]);

  // Only draw reference lines when all numeric points with recorded bounds share a consistent source bound.
  const consistentBounds = useMemo(() => {
    const lowers = new Set(
      numericPoints
        .map((p) => p.ref_range_lower)
        .filter((v): v is number => v !== null && v !== undefined),
    );
    const uppers = new Set(
      numericPoints
        .map((p) => p.ref_range_upper)
        .filter((v): v is number => v !== null && v !== undefined),
    );
    return {
      lower: lowers.size === 1 ? Array.from(lowers)[0] : null,
      upper: uppers.size === 1 ? Array.from(uppers)[0] : null,
    };
  }, [numericPoints]);

  if (trend.unit_consistency === "mixed_units") {
    return (
      <Card className="border-amber-200 bg-clinical-warn-soft/50 p-5">
        <div className="flex items-start gap-3">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-clinical-warn" />
          <div>
            <h3 className="text-sm font-semibold text-clinical-warn">
              Continuous Trend Chart Suppressed — Mixed Units Detected
            </h3>
            <p className="mt-1 text-xs leading-relaxed text-amber-950/80">
              This laboratory item contains measurements with multiple units (
              {trend.units_observed.join(", ") || "unspecified"}). Plotting incompatible units on a
              single continuous axis would be clinically misleading. Inspect each measurement and
              its unit individually in the chronological table below.
            </p>
          </div>
        </div>
      </Card>
    );
  }

  if (trend.numeric_measurements === 0 || numericPoints.length === 0) {
    return (
      <Card className="bg-clinical-subtle/50 p-5">
        <div className="flex items-start gap-3">
          <Info className="mt-0.5 h-5 w-5 shrink-0 text-clinical-accent" />
          <div>
            <h3 className="text-sm font-semibold text-clinical-ink">
              No Numeric Values Available to Plot
            </h3>
            <p className="mt-1 text-xs leading-relaxed text-clinical-muted">
              The recorded measurements in this window have qualitative text or missing numeric
              values (<code>valuenum = NULL</code>). CLARA does not convert missing values to zero;
              inspect all preserved entries in the table below.
            </p>
          </div>
        </div>
      </Card>
    );
  }

  const unitLabel = trend.units_observed.length === 1 ? trend.units_observed[0] : "";

  return (
    <Card className="p-4 sm:p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-clinical-ink">
            {trend.label ?? `Item ${trend.itemid}`} — Longitudinal Numeric Trend
          </h3>
          <p className="text-xs text-clinical-muted">
            Showing {numericPoints.length} numeric measurement(s) in current page
            {unitLabel ? ` (${unitLabel})` : " (unit not recorded)"}
            {trend.missing_numeric_count > 0
              ? ` • ${trend.missing_numeric_count} missing-numeric record(s) excluded from line plot and preserved in table`
              : ""}
          </p>
        </div>
        {consistentBounds.lower !== null || consistentBounds.upper !== null ? (
          <span className="text-xs text-clinical-muted">
            Dashed lines: source reference range (
            {formatReferenceRange(consistentBounds.lower, consistentBounds.upper, unitLabel)})
          </span>
        ) : null}
      </div>

      <div className="h-72 w-full" data-testid="lab-trend-chart">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={numericPoints} margin={{ top: 10, right: 20, left: 4, bottom: 8 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e2e8e6" />
            <XAxis
              dataKey="shortDate"
              tick={{ fontSize: 11, fill: "#526360" }}
              tickMargin={8}
              minTickGap={24}
            />
            <YAxis
              tick={{ fontSize: 11, fill: "#526360" }}
              width={56}
              domain={["auto", "auto"]}
            />
            <Tooltip content={<LabTooltip />} />
            {consistentBounds.lower !== null ? (
              <ReferenceLine
                y={consistentBounds.lower}
                stroke="#b45309"
                strokeDasharray="4 4"
                label={{
                  value: `Low ${consistentBounds.lower}`,
                  position: "insideBottomLeft",
                  fontSize: 10,
                  fill: "#b45309",
                }}
              />
            ) : null}
            {consistentBounds.upper !== null ? (
              <ReferenceLine
                y={consistentBounds.upper}
                stroke="#b45309"
                strokeDasharray="4 4"
                label={{
                  value: `High ${consistentBounds.upper}`,
                  position: "insideTopLeft",
                  fontSize: 10,
                  fill: "#b45309",
                }}
              />
            ) : null}
            <Line
              type="monotone"
              dataKey="valuenum"
              name={trend.label ?? `Item ${trend.itemid}`}
              stroke="#0f766e"
              strokeWidth={2}
              dot={{ r: 3.5, fill: "#0f766e", stroke: "#ffffff", strokeWidth: 1.5 }}
              activeDot={{ r: 5.5, fill: "#115e59" }}
              isAnimationActive={false}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </Card>
  );
}
