import { describe, expect, it } from "vitest";

import { LatestRequest } from "./latestRequest";

describe("LatestRequest (EC-WS-04)", () => {
  it("ignores a superseded response for the same variant", () => {
    const latest = new LatestRequest();
    const first = latest.start("variant-1");
    const second = latest.start("variant-1");
    expect(first()).toBe(false);
    expect(second()).toBe(true);
  });
  it("keeps variants independent", () => {
    const latest = new LatestRequest();
    const a = latest.start("a");
    latest.start("b");
    expect(a()).toBe(true);
  });
});
