/**
 * Citation markers used by the Gemini summary (`[n]`, `[n, m]`), shared by the
 * summary renderer and the copy-citations action.
 */

const CITATION_INNER = "\\d+(?:\\s*,\\s*\\d+)*";

export const CITATION_MARKER = new RegExp(`\\[(${CITATION_INNER})\\]`, "g");
export const SUMMARY_PARTS = new RegExp(
  `(\\*\\*[^\\*]+\\*\\*|\\*[^\\*]+\\*|\\[${CITATION_INNER}\\])`
);
export const CITATION_PART = new RegExp(`^\\[(${CITATION_INNER})\\]$`);

/** Parses the inner text of a `[n]` or `[n, m]` citation marker. */
export function parseCitationRanks(inner: string): number[] {
  return inner.split(",").map((rank) => Number(rank.trim()));
}

/** Unique citation ranks referenced in a summary, in ascending order. */
export function extractCitationRanks(text: string): number[] {
  const ranks = new Set<number>();
  for (const match of text.matchAll(CITATION_MARKER)) {
    for (const rank of parseCitationRanks(match[1])) {
      ranks.add(rank);
    }
  }
  return [...ranks].sort((a, b) => a - b);
}
