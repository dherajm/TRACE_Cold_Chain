import { describe, expect, it } from "vitest";

import type { TracedValue } from "../api/types";
import { formatMoney, formatRaw, formatValue } from "./format";

const traced = (fields: Partial<TracedValue>): TracedValue => ({
  value: null, null_meaning: null, unit: null, basis: "derived", source: "simulated", supporting_inputs: [],
  trace_id: null, unknown_reason: null, ...fields,
});

describe("formatValue (FR-DOS-03, FR-UI-07)", () => {
  it("shows Not available for an unknown value, never a number", () => {
    expect(formatValue(traced({ basis: "unknown", value: null, unknown_reason: "closure duration unknown" }))).toBe("Not available");
  });
  it("shows the null meaning of a null value", () => {
    expect(formatValue(traced({ null_meaning: "does_not_occur" }))).toBe("None in horizon");
    expect(formatValue(traced({ null_meaning: "unbounded" }))).toBe("Unbounded");
    expect(formatValue(traced({ null_meaning: "not_applicable" }))).toBe("Not applicable");
  });
  it("shows days, units, and money", () => {
    expect(formatValue(traced({ value: 13, unit: "day" }))).toBe("Day 13");
    expect(formatValue(traced({ value: 10, unit: "day" }), { duration: true })).toBe("10 days");
    expect(formatValue(traced({ value: 1, unit: "day" }), { duration: true })).toBe("1 day");
    expect(formatValue(traced({ value: 12500, unit: "inventory_units" }))).toBe("12,500 units");
    expect(formatValue(traced({ value: 90, unit: "hours" }))).toBe("90 h");
    expect(formatValue(traced({ value: { amount_minor: 1367500, currency: "EUR" }, unit: "minor_units" }))).toBe("EUR 13,675.00");
  });
  it("shows a dash when there is no value at all", () => {
    expect(formatValue(null)).toBe("—");
  });
});

describe("formatRaw", () => {
  it("formats input values", () => {
    expect(formatRaw("unknown")).toBe("Not available");
    expect(formatRaw(12, "day")).toBe("Day 12");
    expect(formatRaw(420, "inventory_units_per_day")).toBe("420 units/day");
    expect(formatMoney({ amount_minor: 5, currency: "USD" })).toBe("USD 0.05");
  });
});
