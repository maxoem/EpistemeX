import { createParser, type EventSourceMessage } from "eventsource-parser";
import type { QueryClient } from "@tanstack/react-query";
import { queryKeys } from "./queries.ts";
import type { StudioEvent } from "./types.ts";

export const ACTIVE_COALESCE_MS = 300;
export const BACKGROUND_COALESCE_MS = 3_000;
export const HIDDEN_RELEASE_MS = 30_000;
export const RECONNECT_DELAY_MS = 1_500;

export interface ParsedSseEvent {
  id?: string;
  event?: string;
  data: string;
}

export interface CoalescingSseOptions {
  url: string;
  initialLastEventId?: string | null;
  onMessages: (messages: ParsedSseEvent[]) => void;
  onRecover?: () => void;
  onOpen?: () => void;
  onError?: (err: unknown) => void;
  activeCoalesceMs?: number;
  backgroundCoalesceMs?: number;
  hiddenReleaseMs?: number;
  reconnectDelayMs?: number;
  fetchImpl?: typeof fetch;
  visibilityTarget?: {
    visibilityState: DocumentVisibilityState;
    addEventListener: (type: "visibilitychange", listener: () => void) => void;
    removeEventListener: (type: "visibilitychange", listener: () => void) => void;
  } | null;
}

/**
 * Connect to an SSE endpoint via fetch + eventsource-parser, coalescing bursts
 * (300ms active / 3000ms background) and releasing hidden-tab streams after 30s.
 */
export function createCoalescingSseSubscription(
  options: CoalescingSseOptions,
): () => void {
  const activeMs = options.activeCoalesceMs ?? ACTIVE_COALESCE_MS;
  const backgroundMs = options.backgroundCoalesceMs ?? BACKGROUND_COALESCE_MS;
  const hiddenReleaseMs = options.hiddenReleaseMs ?? HIDDEN_RELEASE_MS;
  const reconnectDelayMs = options.reconnectDelayMs ?? RECONNECT_DELAY_MS;
  const fetchFn = options.fetchImpl ?? fetch;
  const visibilityTarget =
    options.visibilityTarget !== undefined
      ? options.visibilityTarget
      : typeof document !== "undefined"
        ? document
        : null;

  let disposed = false;
  let lastEventId: string | null = options.initialLastEventId ?? null;
  let abortController: AbortController | null = null;
  let buffer: ParsedSseEvent[] = [];
  let flushTimer: ReturnType<typeof setTimeout> | null = null;
  let hiddenReleaseTimer: ReturnType<typeof setTimeout> | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let releasedForHidden = false;

  const isHidden = () => visibilityTarget?.visibilityState === "hidden";

  const flush = () => {
    if (flushTimer !== null) {
      clearTimeout(flushTimer);
      flushTimer = null;
    }
    if (buffer.length === 0) return;
    const batch = buffer;
    buffer = [];
    options.onMessages(batch);
  };

  const scheduleFlush = () => {
    if (flushTimer !== null) return;
    const delay = isHidden() ? backgroundMs : activeMs;
    flushTimer = setTimeout(flush, delay);
  };

  const clearReconnectTimer = () => {
    if (reconnectTimer !== null) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  };

  const clearHiddenReleaseTimer = () => {
    if (hiddenReleaseTimer !== null) {
      clearTimeout(hiddenReleaseTimer);
      hiddenReleaseTimer = null;
    }
  };

  const abortConnection = () => {
    if (abortController) {
      abortController.abort();
      abortController = null;
    }
  };

  const scheduleReconnect = () => {
    if (disposed || releasedForHidden || reconnectTimer !== null) return;
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      void connect();
    }, reconnectDelayMs);
  };

  const connect = async () => {
    if (disposed || releasedForHidden) return;
    clearReconnectTimer();
    abortConnection();

    const controller = new AbortController();
    abortController = controller;

    const headers: Record<string, string> = {
      Accept: "text/event-stream",
    };
    if (lastEventId) {
      headers["Last-Event-ID"] = lastEventId;
    }

    try {
      const response = await fetchFn(options.url, {
        headers,
        signal: controller.signal,
      });

      if (!response.ok || !response.body) {
        options.onError?.(
          new Error(`SSE connection failed with HTTP ${response.status}`),
        );
        scheduleReconnect();
        return;
      }

      options.onOpen?.();

      const parser = createParser({
        onEvent(event: EventSourceMessage) {
          if (event.id) {
            lastEventId = event.id;
          }
          buffer.push({
            id: event.id,
            event: event.event,
            data: event.data,
          });
          scheduleFlush();
        },
      });

      const reader = response.body.getReader();
      const decoder = new TextDecoder();

      while (!disposed && !controller.signal.aborted) {
        const { done, value } = await reader.read();
        if (done) break;
        if (value) {
          parser.feed(decoder.decode(value, { stream: true }));
        }
      }

      if (!disposed && !controller.signal.aborted) {
        flush();
        scheduleReconnect();
      }
    } catch (err) {
      if (disposed || controller.signal.aborted) return;
      options.onError?.(err);
      scheduleReconnect();
    }
  };

  const handleVisibilityChange = () => {
    if (disposed) return;
    if (isHidden()) {
      clearHiddenReleaseTimer();
      hiddenReleaseTimer = setTimeout(() => {
        if (disposed || !isHidden()) return;
        releasedForHidden = true;
        clearReconnectTimer();
        abortConnection();
        flush();
      }, hiddenReleaseMs);
    } else {
      clearHiddenReleaseTimer();
      if (releasedForHidden) {
        releasedForHidden = false;
        options.onRecover?.();
        void connect();
      } else if (flushTimer !== null) {
        // Tab became visible while a background flush was pending: flush sooner.
        clearTimeout(flushTimer);
        flushTimer = setTimeout(flush, activeMs);
      }
    }
  };

  if (visibilityTarget) {
    visibilityTarget.addEventListener("visibilitychange", handleVisibilityChange);
    if (isHidden()) {
      handleVisibilityChange();
    }
  }

  void connect();

  return () => {
    disposed = true;
    clearHiddenReleaseTimer();
    clearReconnectTimer();
    if (flushTimer !== null) {
      clearTimeout(flushTimer);
      flushTimer = null;
    }
    if (visibilityTarget) {
      visibilityTarget.removeEventListener(
        "visibilitychange",
        handleVisibilityChange,
      );
    }
    abortConnection();
    buffer = [];
  };
}

/**
 * Subscribe to `/api/runs/{run_id}/events` and coalesce TanStack Query cache invalidations.
 */
export function subscribeRunSseInvalidation(
  runId: string,
  queryClient: QueryClient,
  handlers?: {
    onEvents?: (events: StudioEvent[]) => void;
    onOpen?: () => void;
    onError?: (err: unknown) => void;
    sinceSeq?: number;
  },
): () => void {
  const url =
    handlers?.sinceSeq !== undefined
      ? `/api/runs/${encodeURIComponent(runId)}/events?since=${handlers.sinceSeq}`
      : `/api/runs/${encodeURIComponent(runId)}/events`;

  const invalidateRunQueries = () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.runs });
    void queryClient.invalidateQueries({ queryKey: queryKeys.runDetail(runId) });
    void queryClient.invalidateQueries({
      queryKey: ["runs", runId, "graph"],
    });
    void queryClient.invalidateQueries({
      queryKey: queryKeys.runDocuments(runId),
    });
  };

  return createCoalescingSseSubscription({
    url,
    initialLastEventId:
      handlers?.sinceSeq !== undefined ? String(handlers.sinceSeq) : null,
    onOpen: handlers?.onOpen,
    onError: handlers?.onError,
    onRecover: invalidateRunQueries,
    onMessages: (messages) => {
      const parsed: StudioEvent[] = [];
      for (const msg of messages) {
        if (!msg.data) continue;
        try {
          parsed.push(JSON.parse(msg.data) as StudioEvent);
        } catch {
          // Ignore malformed keepalive or non-JSON frames.
        }
      }
      if (parsed.length > 0) {
        handlers?.onEvents?.(parsed);
      }
      invalidateRunQueries();
    },
  });
}

export interface MetricExecutionSsePayload {
  execution_id?: string;
  status?: string;
  progress?: number;
  message?: string;
  error?: string;
  [key: string]: unknown;
}

/**
 * Subscribe to `/api/metric-executions/{execution_id}/events` with coalescing invalidation.
 */
export function subscribeMetricExecutionSse(
  executionId: string,
  queryClient: QueryClient,
  handlers: {
    onEvent?: (eventName: string, payload: MetricExecutionSsePayload) => void;
    onError?: (err: unknown) => void;
  },
): () => void {
  const url = `/api/metric-executions/${encodeURIComponent(executionId)}/events`;

  const invalidateMetricExecution = () => {
    void queryClient.invalidateQueries({
      queryKey: queryKeys.metricExecution(executionId),
    });
  };

  return createCoalescingSseSubscription({
    url,
    onError: handlers.onError,
    onRecover: invalidateMetricExecution,
    onMessages: (messages) => {
      for (const msg of messages) {
        if (!msg.data) continue;
        try {
          const payload = JSON.parse(msg.data) as MetricExecutionSsePayload;
          handlers.onEvent?.(msg.event || "message", payload);
        } catch {
          // Ignore malformed frames.
        }
      }
      invalidateMetricExecution();
    },
  });
}
