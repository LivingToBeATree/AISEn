/**
 * Frontend configuration.
 *
 * Values are read from `import.meta.env` (VITE_* prefix) and inlined by Vite
 * at build time. Changing them requires a rebuild/restart.
 */

const FALLBACK = {
  // Dev default: backend runs on :8000 and Vite has no proxy.
  // Docker passes VITE_API_BASE_URL=/api so the UI calls its own origin.
  apiBaseUrl: "http://localhost:8000",
  // Keep above backend LLM budget (LLM_TIMEOUT_SECONDS default 15s).
  apiTimeoutMs: 30_000,
  defaultThreshold: 0.60,
  resultsPerPage: 10,
  relevanceLow: 0.60,
  relevanceMedium: 0.70,
  relevanceHigh: 0.80,
} as const;

const THRESHOLD_FLOOR = 0.1;
const THRESHOLD_CEILING = 0.9;

function toNumber(raw: string | undefined, fallback: number): number {
  if (raw === undefined || raw.trim() === "") {
    return fallback;
  }
  const value = Number(raw);
  return Number.isFinite(value) ? value : fallback;
}

function toInteger(raw: string | undefined, fallback: number, minimum: number): number {
  return Math.max(minimum, Math.round(toNumber(raw, fallback)));
}

function toThreshold(raw: string | undefined, fallback: number, name: string): number {
  const value = toNumber(raw, fallback);

  if (value < THRESHOLD_FLOOR || value > THRESHOLD_CEILING) {
    const clamped = Math.min(THRESHOLD_CEILING, Math.max(THRESHOLD_FLOOR, value));
    console.warn(
      `[config] ${name}=${value} is outside ${THRESHOLD_FLOOR}-${THRESHOLD_CEILING}; using ${clamped}.`,
    );
    return clamped;
  }

  return value;
}

function relevancePresets() {
  const low = toThreshold(import.meta.env.VITE_RELEVANCE_LOW, FALLBACK.relevanceLow, "VITE_RELEVANCE_LOW");
  const medium = toThreshold(
    import.meta.env.VITE_RELEVANCE_MEDIUM,
    FALLBACK.relevanceMedium,
    "VITE_RELEVANCE_MEDIUM",
  );
  const high = toThreshold(import.meta.env.VITE_RELEVANCE_HIGH, FALLBACK.relevanceHigh, "VITE_RELEVANCE_HIGH");

  if (low > medium || medium > high) {
    console.warn(
      `[config] Relevance presets must be ordered low <= medium <= high; ` +
        `found ${low}/${medium}/${high}, using defaults.`,
    );
    return {
      low: FALLBACK.relevanceLow,
      medium: FALLBACK.relevanceMedium,
      high: FALLBACK.relevanceHigh,
    };
  }

  return { low, medium, high };
}

export const config = {
  apiBaseUrl: (import.meta.env.VITE_API_BASE_URL ?? FALLBACK.apiBaseUrl).trim(),
  apiTimeoutMs: toInteger(import.meta.env.VITE_API_TIMEOUT_MS, FALLBACK.apiTimeoutMs, 1),
  defaultThreshold: toThreshold(
    import.meta.env.VITE_DEFAULT_THRESHOLD,
    FALLBACK.defaultThreshold,
    "VITE_DEFAULT_THRESHOLD",
  ),
  resultsPerPage: toInteger(import.meta.env.VITE_RESULTS_PER_PAGE, FALLBACK.resultsPerPage, 1),
  relevancePresets: relevancePresets(),
} as const;
