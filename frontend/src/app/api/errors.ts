/**
 * All network failures are normalized into `ApiError`.
 * `message` is safe to show to users; `detail`/`code`/`status` are for debugging.
 */

export type ApiErrorKind =
  /** Failed to reach the server (offline, DNS, CORS, etc.). */
  | "network"
  /** Server did not respond within the configured timeout. */
  | "timeout"
  /** Request was cancelled (unmount, query change, etc.). Not a real failure. */
  | "abort"
  | "unauthorized"
  | "forbidden"
  | "notFound"
  /** Request rejected because input is invalid (400/422). */
  | "validation"
  /** Too many requests (429). */
  | "rateLimited"
  /** Server-side failure (5xx). */
  | "server"
  /** Other client-side failure (4xx not covered above). */
  | "client"
  /** Response body could not be decoded. */
  | "parse"
  | "unknown";

export interface ApiErrorInit {
  readonly kind: ApiErrorKind;
  /** User-safe message. */
  readonly message: string;
  /** Technical detail for debugging. */
  readonly detail?: string;
  readonly status?: number;
  /** Server error code, when available (e.g. "invalid_query_parameter"). */
  readonly code?: string;
  /** Raw server error body. */
  readonly details?: unknown;
  /** Retry delay in seconds, when provided by the server (e.g. 429). */
  readonly retryAfterSeconds?: number;
  readonly cause?: unknown;
}

export class ApiError extends Error {
  readonly kind: ApiErrorKind;
  readonly status: number | undefined;
  readonly detail: string | undefined;
  readonly code: string | undefined;
  readonly details: unknown;
  readonly retryAfterSeconds: number | undefined;

  constructor(init: ApiErrorInit) {
    super(init.message, { cause: init.cause });
    this.name = "ApiError";
    this.kind = init.kind;
    this.status = init.status;
    this.detail = init.detail;
    this.code = init.code;
    this.details = init.details;
    this.retryAfterSeconds = init.retryAfterSeconds;
  }

  /** True when this is only a request cancellation, not a real failure. */
  get isAbort(): boolean {
    return this.kind === "abort";
  }
}

export const DEFAULT_USER_MESSAGES: Record<ApiErrorKind, string> = {
  network:
    "Tidak dapat terhubung ke server. Periksa koneksi internetmu, lalu coba lagi.",
  timeout: "Server terlalu lama merespons. Coba lagi beberapa saat lagi.",
  abort: "Permintaan dibatalkan.",
  unauthorized: "Sesi kamu telah berakhir. Silakan masuk kembali untuk melanjutkan.",
  forbidden: "Kamu tidak memiliki akses untuk melihat data ini.",
  notFound: "Data yang diminta tidak ditemukan.",
  validation:
    "Permintaan tidak valid. Periksa kembali inputmu, lalu coba lagi.",
  rateLimited:
    "Terlalu banyak permintaan. Tunggu sebentar, lalu coba lagi.",
  server: "Server sedang mengalami gangguan. Coba lagi beberapa saat lagi.",
  client: "Permintaan gagal diproses. Coba lagi beberapa saat lagi.",
  parse: "Respons dari server tidak dapat diproses. Coba lagi nanti.",
  unknown: "Terjadi kesalahan yang tidak terduga. Coba lagi nanti.",
};

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError;
}

/** True when an error object has the given `name` (e.g. "AbortError"). */
export function isNamedError(value: unknown, name: string): boolean {
  return (
    typeof value === "object" &&
    value !== null &&
    "name" in value &&
    (value as { name: unknown }).name === name
  );
}

export function describeError(value: unknown): string {
  if (value instanceof Error) {
    return `${value.name}: ${value.message}`;
  }
  if (value === undefined || value === null) {
    return String(value);
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

/**
 * Convert any unknown error into an `ApiError`.
 * Used as a safety net at request boundaries and in UI hooks.
 */
export function toApiError(error: unknown): ApiError {
  if (isApiError(error)) {
    return error;
  }

  if (isNamedError(error, "AbortError")) {
    return new ApiError({
      kind: "abort",
      message: DEFAULT_USER_MESSAGES.abort,
      detail: describeError(error),
      cause: error,
    });
  }

  // `TypeError` from `fetch` is almost always a connection failure.
  if (error instanceof TypeError) {
    return new ApiError({
      kind: "network",
      message: DEFAULT_USER_MESSAGES.network,
      detail: describeError(error),
      cause: error,
    });
  }

  return new ApiError({
    kind: "unknown",
    message: DEFAULT_USER_MESSAGES.unknown,
    detail: describeError(error),
    cause: error,
  });
}

/** Get a user-safe message from any error. */
export function getErrorMessage(
  error: unknown,
  fallback: string = DEFAULT_USER_MESSAGES.unknown,
): string {
  if (isApiError(error)) {
    return error.message;
  }
  if (error instanceof Error && error.message.trim().length > 0) {
    return error.message;
  }
  return fallback;
}
