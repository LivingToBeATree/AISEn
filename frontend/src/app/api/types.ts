export type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

/** `null`/`undefined`/`""` values are omitted from the query string. */
export type QueryParams = Record<string, string | number | boolean | null | undefined>;

export interface RequestOptions {
  /** Path relative to the base URL, e.g. "/api/v1/journals". */
  readonly url: string;
  readonly method: HttpMethod;
  readonly params?: QueryParams;
  readonly body?: unknown;
  readonly headers?: Record<string, string>;
  /** Cancellation signal from the caller (e.g. a UI hook). */
  readonly signal?: AbortSignal;
  /** Per-request timeout in milliseconds. Default: config.apiTimeoutMs. */
  readonly timeoutMs?: number;
}

/**
 * Request interceptor: receives options, returns new options.
 * Runs in declaration order.
 */
export type RequestInterceptor = (
  options: RequestOptions
) => RequestOptions | Promise<RequestOptions>;

export interface RequestContext {
  /** Unique request id used for logging/tracing. */
  readonly requestId: string;
  readonly method: HttpMethod;
  readonly path: string;
  readonly startedAt: number;
}

export interface ResponseContext extends RequestContext {
  /** Full URL (baseUrl + path + query). */
  readonly url: string;
  readonly status: number;
  readonly headers: Headers;
}

/**
 * Response interceptor: receives the decoded payload and may transform it.
 * Runs in declaration order.
 */
export type ResponseInterceptor = (
  payload: unknown,
  context: ResponseContext
) => unknown | Promise<unknown>;

export interface ApiClientConfig {
  /** Default: import.meta.env.VITE_API_BASE_URL. */
  readonly baseUrl?: string;
  /** Default timeout in ms. */
  readonly defaultTimeoutMs?: number;
  /**
   * Auth token provider for the Authorization header.
   * Disabled by default in the shared app client.
   */
  readonly getAccessToken?: () => string | null | undefined;
  /** Enable auth header injection. Default: false. */
  readonly enableAuth?: boolean;
  readonly requestInterceptors?: readonly RequestInterceptor[];
  readonly responseInterceptors?: readonly ResponseInterceptor[];
}
