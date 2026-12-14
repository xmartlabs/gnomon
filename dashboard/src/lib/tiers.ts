const listFormat = new Intl.ListFormat("en", { style: "long", type: "conjunction" });

/**
 * One sentence naming the tier with the most people this month. It is a
 * plurality, not a majority, so it never says "most of the team"; when tiers
 * tie, it names all of them. Empty when nobody uploaded.
 */
export function largestTierSentence(counts: { tier: string; count: number }[]): string {
  const top = Math.max(0, ...counts.map((c) => c.count));
  if (top === 0) return "";
  const largest = counts.filter((c) => c.count === top).map((c) => c.tier);
  return largest.length === 1
    ? `${largest[0]} is the largest group.`
    : `${listFormat.format(largest)} tie as the largest groups.`;
}
