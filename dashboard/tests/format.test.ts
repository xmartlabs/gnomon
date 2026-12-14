import { describe, it, expect } from "vitest";
import { fmtMonthLabel, fmtMonthShort } from "@/lib/format";

describe("fmtMonthShort", () => {
  it("abbreviates to the month's first three letters, capitalised as in the full label", () => {
    expect(fmtMonthShort("2026-08")).toBe("Aug");
    expect(fmtMonthShort("2026-01")).toBe("Jan");
  });

  it("stays a prefix of fmtMonthLabel", () => {
    expect(fmtMonthLabel("2026-06").startsWith(fmtMonthShort("2026-06"))).toBe(true);
  });
});
