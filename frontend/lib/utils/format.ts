/**
 * Display and formatting helpers that present clinical information in plain English
 * while preserving missing clinical values honestly.
 */

export function cn(...classes: Array<string | false | null | undefined>): string {
  return classes.filter(Boolean).join(" ");
}

export function formatGenderLabel(gender: string | null | undefined): string {
  if (!gender) return "Not recorded";
  const code = gender.trim().toUpperCase();
  if (code === "F") return "Female";
  if (code === "M") return "Male";
  return gender.trim();
}

const ADMISSION_TYPE_LABELS: Record<string, string> = {
  "EW EMER.": "Emergency",
  "DIRECT EMER.": "Direct Emergency",
  URGENT: "Urgent",
  ELECTIVE: "Elective",
  "EU OBSERVATION": "Observation",
  "DIRECT OBSERVATION": "Direct Observation",
  "AMBULATORY OBSERVATION": "Ambulatory Observation",
  "OBSERVATION ADMIT": "Observation Admission",
  "SURGICAL SAME DAY ADMISSION": "Same-Day Surgery",
};

export function formatAdmissionTypeLabel(admissionType: string | null | undefined): string {
  if (!admissionType) return "Hospital Stay";
  const key = admissionType.trim().toUpperCase();
  if (ADMISSION_TYPE_LABELS[key]) return ADMISSION_TYPE_LABELS[key];
  return admissionType
    .trim()
    .toLowerCase()
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

const DISCHARGE_LABELS: Record<string, string> = {
  HOME: "Home",
  "HOME HEALTH CARE": "Home with home health care",
  "SKILLED NURSING FACILITY": "Skilled nursing facility",
  REHAB: "Rehabilitation facility",
  "CHRONIC/LONG TERM ACUTE CARE": "Long-term acute care",
  HOSPICE: "Hospice",
  DIED: "Deceased in hospital",
  "AGAINST ADVICE": "Left against medical advice",
  "ACUTE HOSPITAL": "Another acute hospital",
  "PSYCH FACILITY": "Psychiatric facility",
  "ASSISTED LIVING": "Assisted living facility",
};

export function formatDischargeLabel(location: string | null | undefined): string {
  if (!location || !location.trim()) return "Not recorded";
  const key = location.trim().toUpperCase();
  if (DISCHARGE_LABELS[key]) return DISCHARGE_LABELS[key];
  return location
    .trim()
    .toLowerCase()
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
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

export function formatRelativeOpenedTime(iso: string | null | undefined, nowMs = Date.now()): string {
  if (!iso) return "Opened recently";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return "Opened recently";

  const diffSeconds = Math.max(0, Math.floor((nowMs - parsed.getTime()) / 1000));
  if (diffSeconds < 60) return "Opened just now";

  const diffMinutes = Math.floor(diffSeconds / 60);
  if (diffMinutes === 1) return "Opened 1 minute ago";
  if (diffMinutes < 60) return `Opened ${diffMinutes} minutes ago`;

  const diffHours = Math.floor(diffMinutes / 60);
  if (diffHours === 1) return "Opened 1 hour ago";
  if (diffHours < 24) return `Opened ${diffHours} hours ago`;

  const diffDays = Math.floor(diffHours / 24);
  if (diffDays === 1) return "Opened yesterday";
  if (diffDays < 7) return `Opened ${diffDays} days ago`;

  return `Opened ${formatDateOnly(iso)}`;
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
      return "Within reference range";
    case "above_source_ref_range":
      return "Above reference range";
    case "below_source_ref_range":
      return "Below reference range";
    default:
      return "No reference range";
  }
}
