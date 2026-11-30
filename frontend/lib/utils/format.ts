/**
 * Display and formatting helpers that preserve missing clinical values honestly.
 */

export function cn(...classes: Array<string | false | null | undefined>): string {
  return classes.filter(Boolean).join(" ");
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "Not recorded";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function formatDateOnly(iso: string | null | undefined): string {
  if (!iso) return "Not recorded";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "2-digit",
  });
}

export function formatShortChartDate(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleDateString("en-US", {
    year: "2-digit",
    month: "short",
    day: "2-digit",
  });
}

export function formatReferenceRange(
  lower: number | null | undefined,
  upper: number | null | undefined,
  unit?: string | null,
): string {
  if (lower == null && upper == null) return "Not provided";
  const rangeStr =
    lower != null && upper != null
      ? `${lower} – ${upper}`
      : lower != null
        ? `≥ ${lower}`
        : `≤ ${upper}`;
  return unit ? `${rangeStr} ${unit}` : rangeStr;
}

export function formatDerivedRangeLabel(status: string): string {
  switch (status) {
    case "within_source_ref_range":
      return "Within source range (derived)";
    case "above_source_ref_range":
      return "Above source range (derived)";
    case "below_source_ref_range":
      return "Below source range (derived)";
    default:
      return "Not derived (missing ref range or numeric value)";
  }
}
