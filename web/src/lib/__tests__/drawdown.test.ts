import { describe, expect, it } from "vitest";
import { worstFall } from "../drawdown";

describe("worstFall", () => {
  it("measures the worst fall from the peak before it", () => {
    // 1.2 -> 0.9 is -25%; the later 1.5 -> 1.2 is only -20%.
    const fall = worstFall([1, 1.2, 0.9, 1.5, 1.2]);
    expect(fall).toEqual({ from: 1, to: 2, fall: expect.closeTo(-0.25, 10) });
  });

  it("is null for a series that never closed below an earlier high", () => {
    expect(worstFall([1, 1, 1.1, 1.3])).toBeNull();
  });

  it("counts a fall from the very first close", () => {
    expect(worstFall([1, 0.8, 0.9])).toEqual({ from: 0, to: 1, fall: expect.closeTo(-0.2, 10) });
  });
});
