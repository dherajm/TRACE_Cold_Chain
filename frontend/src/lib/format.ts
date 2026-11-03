// Display formatting (Technical Design §10.1; FR-DOS-03, FR-UI-07). Never computes a result: it only renders
// the server's values, null meanings, and missing-value basis.

import type { Basis, Money, NullMeaning, TracedValue } from "../api/types";

export const NULL_MEANING_TEXT: Record<NullMeaning, string> = {
  does_not_occur: "None in horizon",
  unbounded: "Unbounded",
  empty_horizon: "Empty horizon",
  not_needed: "Not needed",
  not_applicable: "Not applicable",
};

export const BASIS_TEXT: Record<Basis, string> = {
  user_provided: "Provided",
  verified_evidence: "Verified",
  unverified_evidence: "Needs verification",
  assumption: "Assumption",
  simulated: "Prepared data",
  derived: "Derived",
  unknown: "Not available",
};

const UNIT_TEXT: Record<string, string> = {
  inventory_units: "units",
  inventory_units_per_day: "units/day",
  hours: "h",
  day: "",
  minor_units: "",
};

export function formatMoney(money: Money): string {
  const major = money.amount_minor / 100;
  return `${money.currency} ${major.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function isMoney(value: unknown): value is Money {
  return typeof value === "object" && value !== null && "amount_minor" in value && "currency" in value;
}

/**
 * A value as the dossier shows it: "Not available" when unknown, its null meaning, or the value with its unit. The unit
 * `day` measures both day numbers ("Day 12") and counts of days ("10 days"); `duration` says which.
 */
export function formatValue(traced: TracedValue | null | undefined, options: { duration?: boolean } = {}): string {
  if (!traced) return "—";
  if (traced.basis === "unknown") return "Not available";
  if (traced.value === null || traced.value === undefined) {
    return traced.null_meaning ? NULL_MEANING_TEXT[traced.null_meaning] : "—";
  }
  if (isMoney(traced.value)) return formatMoney(traced.value);
  if (traced.unit === "day") {
    return options.duration ? `${traced.value} ${traced.value === 1 ? "day" : "days"}` : `Day ${traced.value}`;
  }
  const unit = traced.unit ? UNIT_TEXT[traced.unit] ?? traced.unit : "";
  const number = typeof traced.value === "number" ? traced.value.toLocaleString("en-US") : String(traced.value);
  return unit ? `${number} ${unit}` : number;
}

export function formatRaw(value: unknown, unit?: string | null): string {
  if (value === null || value === undefined) return "—";
  if (value === "unknown") return "Not available";
  if (isMoney(value)) return formatMoney(value);
  if (unit === "day" && typeof value === "number") return `Day ${value}`;
  if (typeof value === "object") return JSON.stringify(value);
  return unit ? `${String(value)} ${UNIT_TEXT[unit] ?? unit}`.trim() : String(value);
}

export function label(id: string): string {
  if (id.toLowerCase() === "executed_simulated") return "sandbox execution";
  return id.replace(/_/g, " ");
}
