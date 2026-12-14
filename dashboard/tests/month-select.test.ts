import { describe, expect, it } from "vitest";
import { shownMonth } from "@/lib/month-select";

const MONTHS = ["2026-08", "2026-07", "2026-06"];

describe("shownMonth", () => {
  it("shows the profile's own month on a profile page", () => {
    expect(shownMonth("/p/1/2026-06", null, MONTHS)).toBe("2026-06");
  });

  it("shows the ?month the team board was opened with", () => {
    expect(shownMonth("/", "2026-07", MONTHS)).toBe("2026-07");
  });

  it("falls back to the latest month when neither names a month the selector offers", () => {
    expect(shownMonth("/", null, MONTHS)).toBe("2026-08");
    expect(shownMonth("/", "1999-01", MONTHS)).toBe("2026-08");
    expect(shownMonth("/p/1/2026-01", null, MONTHS)).toBe("2026-08");
  });
});
