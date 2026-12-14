import { describe, expect, it } from "vitest";
import { largestTierSentence } from "@/lib/tiers";

describe("largestTierSentence", () => {
  it("names the single largest tier without claiming a majority", () => {
    const counts = [
      { tier: "Novice", count: 2 },
      { tier: "Apprentice", count: 1 },
      { tier: "Adequate", count: 1 },
      { tier: "Proficient", count: 1 },
    ];
    expect(largestTierSentence(counts)).toBe("Novice is the largest group.");
  });

  it("names every tier tied for the largest group", () => {
    const counts = [
      { tier: "Novice", count: 2 },
      { tier: "Apprentice", count: 2 },
      { tier: "Adequate", count: 1 },
    ];
    expect(largestTierSentence(counts)).toBe("Novice and Apprentice tie as the largest groups.");
  });

  it("says nothing when nobody uploaded", () => {
    expect(largestTierSentence([{ tier: "Novice", count: 0 }])).toBe("");
    expect(largestTierSentence([])).toBe("");
  });
});
