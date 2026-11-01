import { describe, expect, it, vi } from "vitest";

import { debounce, DEBOUNCE_MS } from "./debounce";

describe("debounce (FR-WS-04: at most 400 ms)", () => {
  it("runs once with the last arguments after the delay", () => {
    vi.useFakeTimers();
    const calls: number[] = [];
    const run = debounce((n: number) => calls.push(n));
    run(1);
    run(2);
    vi.advanceTimersByTime(DEBOUNCE_MS);
    expect(calls).toEqual([2]);
    vi.useRealTimers();
  });
  it("refuses a delay above 400 ms", () => {
    expect(() => debounce(() => undefined, 401)).toThrow();
  });
});
