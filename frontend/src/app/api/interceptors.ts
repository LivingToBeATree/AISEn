/**
 * Interceptor order in `createApiClient`:
 *   request  -> jsonHeaders -> (optional auth) -> custom
 *   response -> custom
 */

import { isExplicitBodyInit } from "./body";
import type {
  RequestInterceptor,
  ResponseInterceptor,
} from "./types";

export const jsonHeadersInterceptor: RequestInterceptor = (options) => {
  const headers: Record<string, string> = {
    Accept: "application/json, application/vnd.api+json",
    ...options.headers,
  };

  const hasBody =
    options.body !== undefined &&
    options.body !== null &&
    options.method !== "GET";

  const hasContentType = Object.keys(headers).some(
    (name) => name.toLowerCase() === "content-type",
  );

  // Only set JSON content type for plain objects that will be JSON-stringified.
  if (!hasContentType && hasBody && !isExplicitBodyInit(options.body)) {
    headers["Content-Type"] = "application/json";
  }

  return { ...options, headers };
};

/** Inject `Authorization: Bearer <token>` when a token is available. */
export function createAuthInterceptor(
  getAccessToken: () => string | null | undefined,
): RequestInterceptor {
  return (options) => {
    const token = getAccessToken();
    if (!token) {
      return options;
    }

    const hasAuthorization = Object.keys(options.headers ?? {}).some(
      (name) => name.toLowerCase() === "authorization",
    );
    if (hasAuthorization) {
      return options;
    }

    return {
      ...options,
      headers: { ...options.headers, Authorization: `Bearer ${token}` },
    };
  };
}

export interface NetworkLogger {
  debug(message: string, ...args: unknown[]): void;
  info(message: string, ...args: unknown[]): void;
  warn(message: string, ...args: unknown[]): void;
  error(message: string, ...args: unknown[]): void;
}

/** Request/response logger for network debugging. */
export function createLoggingInterceptor(logger: NetworkLogger = console): {
  request: RequestInterceptor;
  response: ResponseInterceptor;
} {
  return {
    request: (options) => {
      logger.debug(`[api] -> ${options.method} ${options.url}`);
      return options;
    },
    response: (payload, context) => {
      const duration = Date.now() - context.startedAt;
      logger.debug(
        `[api] <- ${context.status} ${context.method} ${context.path} (${duration}ms, ${context.requestId})`,
      );
      return payload;
    },
  };
}
