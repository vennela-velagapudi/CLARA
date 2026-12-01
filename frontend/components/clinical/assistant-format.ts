import type { EvidenceItem } from "@/lib/types/api";

const INLINE_REF_PATTERN = /\s*\[[a-z_]+:[A-Za-z0-9:_\-.T]+\]/g;
const DATASET_LEAK_PATTERN =
  /(mimic[\s-]?iv|demo\s*2\.2|note\/\s*module|dataset\s+does\s+not|not\s+available\s+in\s+the\s+dataset|shifted\s+date|no\s+clinical\s+note\/|hosp\/\s+and\s+icu\/)/i;

/**
 * Strip raw `[table:id]` citations from clinician-facing narrative text while
 * keeping complete verifiable references in the expandable Evidence section.
 */
export function stripInlineSourceRefs(text: string): string {
  return text
    .replace(INLINE_REF_PATTERN, "")
    .replace(/\s*\(\s*\)/g, "")
    .replace(/\s+([.,;:])/g, "$1")
    .trim();
}

/**
 * Remove any legacy or accidental dataset-related boilerplate from clinician-facing note lists.
 */
export function filterDatasetNotices(notes: string[] | null | undefined): string[] {
  if (!notes || notes.length === 0) return [];
  const cleaned: string[] = [];
  const seen = new Set<string>();
  for (const raw of notes) {
    const text = stripInlineSourceRefs(raw ?? "");
    if (!text || DATASET_LEAK_PATTERN.test(text)) continue;
    if (!seen.has(text)) {
      seen.add(text);
      cleaned.push(text);
    }
  }
  return cleaned;
}

/**
 * Extract flagged abnormal laboratory results and documented timestamp
 * anomalies strictly from retrieved evidence/facts without fabricating findings.
 */
export function extractImportantAbnormals(
  evidence: EvidenceItem[],
  facts: string[],
): string[] {
  const results: string[] = [];
  const seen = new Set<string>();

  const pushUnique = (line: string) => {
    const clean = stripInlineSourceRefs(line);
    if (clean && !DATASET_LEAK_PATTERN.test(clean) && !seen.has(clean)) {
      seen.add(clean);
      results.push(clean);
    }
  };

  for (const ev of evidence) {
    const desc = ev.description ?? "";
    const lower = desc.toLowerCase();
    const isAbnormalLab =
      ev.source_table === "labevents" &&
      (lower.includes("flagged abnormal") ||
        lower.includes("source-flagged") ||
        lower.includes("flag=abnormal") ||
        lower.includes("(flagged "));
    const isDateAnomaly =
      lower.includes("stop time is earlier than start time") ||
      lower.includes("source timestamp anomaly");
    const isInHospitalDeath = lower.includes("in-hospital death");

    if (isAbnormalLab || isDateAnomaly || isInHospitalDeath) {
      pushUnique(desc);
    }
  }

  for (const fact of facts) {
    const lower = fact.toLowerCase();
    if (
      lower.includes("flagged abnormal") ||
      lower.includes("source-flagged abnormal") ||
      lower.includes("flag=abnormal") ||
      lower.includes("stop time is earlier than start time") ||
      lower.includes("source timestamp anomaly")
    ) {
      pushUnique(fact);
    }
  }

  return results.slice(0, 6);
}

/**
 * Return null in clinician-facing prose so internal retrieval architecture jargon
 * (SQL/pgvector) is kept out of doctor-facing summaries and answers.
 */
export function formatRetrievalModeBadge(
  metadata?: Record<string, unknown> | null,
): string | null {
  void metadata;
  return null;
}
