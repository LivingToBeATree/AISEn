import { useEffect, useState } from "react";

import { buildUrl } from "./api";
import { config } from "./config";
import { logger } from "./logging";

export type ApiStatus = "checking" | "ok" | "down" | "not_ready";

interface ReadyBody {
  status?: string;
  problems?: string[];
  documents?: number;
}

const RETRY_MS = 30_000;
const TIMEOUT_MS = 5_000;

/**
 * Check `/ready` once at boot, then retry every 30 s while it is not OK.
 *
 * Distinguishes "not ready" (API reachable but index/problem reported) from
 * "down" (network/timeout/unexpected response).
 */
export function useApiStatus(): { status: ApiStatus; detail: string | null } {
  const [status, setStatus] = useState<ApiStatus>("checking");
  const [detail, setDetail] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;

    async function probe(): Promise<void> {
      let nextStatus: ApiStatus = "down";
      let message: string | null = null;

      try {
        const response = await fetch(buildUrl(config.apiBaseUrl, "/ready"), {
          headers: { Accept: "application/json" },
          signal: AbortSignal.timeout(TIMEOUT_MS),
        });
        const body = (await response.json().catch(() => null)) as ReadyBody | null;
        const ok = response.ok && body?.status === "ok";
        if (ok) {
          nextStatus = "ok";
        } else if (response.status === 503 && body?.status === "not_ready") {
          nextStatus = "not_ready";
          message = body?.problems?.join("; ") || "Layanan belum siap.";
        } else {
          nextStatus = "down";
          message = body?.problems?.join("; ") || `HTTP ${response.status}`;
        }
      } catch (error) {
        message = error instanceof Error ? error.message : "tidak dapat terhubung";
        logger.debug("readiness check failed", error);
      }

      if (cancelled) {
        return;
      }

      setStatus(nextStatus);
      setDetail(message);
      if (nextStatus !== "ok") {
        timer = window.setTimeout(probe, RETRY_MS);
      }
    }

    void probe();
    return () => {
      cancelled = true;
      if (timer !== undefined) {
        window.clearTimeout(timer);
      }
    };
  }, []);

  return { status, detail };
}
