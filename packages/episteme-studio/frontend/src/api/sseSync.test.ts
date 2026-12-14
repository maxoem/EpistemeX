import test from "node:test";
import assert from "node:assert/strict";
import {
  ACTIVE_COALESCE_MS,
  BACKGROUND_COALESCE_MS,
  createCoalescingSseSubscription,
  HIDDEN_RELEASE_MS,
} from "./sseSync.ts";

function createMockVisibilityTarget(initialState: DocumentVisibilityState = "visible") {
  let state = initialState;
  const listeners = new Set<() => void>();
  return {
    get visibilityState() {
      return state;
    },
    setVisibilityState(next: DocumentVisibilityState) {
      state = next;
      for (const listener of listeners) {
        listener();
      }
    },
    addEventListener(_type: "visibilitychange", listener: () => void) {
      listeners.add(listener);
    },
    removeEventListener(_type: "visibilitychange", listener: () => void) {
      listeners.delete(listener);
    },
  };
}

function createStreamingFetch(chunks: string[], onRequest?: (headers: Record<string, string>) => void) {
  let abortedSignals: AbortSignal[] = [];
  const fetchImpl: typeof fetch = async (_input, init) => {
    const headers = (init?.headers ?? {}) as Record<string, string>;
    onRequest?.(headers);
    if (init?.signal) {
      abortedSignals.push(init.signal);
    }
    const encoder = new TextEncoder();
    let index = 0;
    const body = new ReadableStream<Uint8Array>({
      pull(controller) {
        if (index < chunks.length) {
          controller.enqueue(encoder.encode(chunks[index]));
          index += 1;
        }
        // Keep stream open until aborted
      },
    });
    return new Response(body, {
      status: 200,
      headers: { "Content-Type": "text/event-stream" },
    });
  };
  return { fetchImpl, abortedSignals };
}

test("coalescing SSE batches burst events within 300ms when active", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const receivedBatches: number[] = [];
  const visibilityTarget = createMockVisibilityTarget("visible");
  const { fetchImpl } = createStreamingFetch([
    'id: 1\nevent: progress.step\ndata: {"seq":1}\n\n',
    'id: 2\nevent: progress.step\ndata: {"seq":2}\n\n',
  ]);

  const dispose = createCoalescingSseSubscription({
    url: "/api/runs/run-1/events",
    fetchImpl,
    visibilityTarget,
    onMessages: (messages) => {
      receivedBatches.push(messages.length);
    },
  });

  // Allow microtasks for fetch + stream reader to feed parser
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();

  assert.equal(receivedBatches.length, 0);
  t.mock.timers.tick(ACTIVE_COALESCE_MS);
  assert.deepEqual(receivedBatches, [2]);

  dispose();
});

test("coalescing SSE slows to 3000ms in background, releases at HIDDEN_RELEASE_MS, and recovers with Last-Event-ID", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const seenHeaders: Record<string, string>[] = [];
  const receivedIds: string[] = [];
  let recoverCount = 0;
  const visibilityTarget = createMockVisibilityTarget("hidden");
  const { fetchImpl, abortedSignals } = createStreamingFetch(
    ['id: 42\nevent: metric.execution.progress\ndata: {"status":"running"}\n\n'],
    (headers) => seenHeaders.push(headers),
  );

  const dispose = createCoalescingSseSubscription({
    url: "/api/metric-executions/exec-1/events",
    fetchImpl,
    visibilityTarget,
    onMessages: (messages) => {
      for (const m of messages) {
        if (m.id) receivedIds.push(m.id);
      }
    },
    onRecover: () => {
      recoverCount += 1;
    },
  });

  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();

  // At 300ms (active window), hidden tab has NOT flushed yet
  t.mock.timers.tick(ACTIVE_COALESCE_MS);
  assert.equal(receivedIds.length, 0);

  // At 3000ms (background window), hidden tab flushes
  t.mock.timers.tick(BACKGROUND_COALESCE_MS - ACTIVE_COALESCE_MS);
  assert.deepEqual(receivedIds, ["42"]);

  // At HIDDEN_RELEASE_MS (30_000ms), SSE stream is aborted/released
  t.mock.timers.tick(HIDDEN_RELEASE_MS);
  assert.equal(abortedSignals[0]?.aborted, true);

  // Returning to visible triggers onRecover and reconnects with Last-Event-ID: 42
  visibilityTarget.setVisibilityState("visible");
  await Promise.resolve();
  assert.equal(recoverCount, 1);
  assert.equal(seenHeaders.length, 2);
  assert.equal(seenHeaders[1]["Last-Event-ID"], "42");

  dispose();
});
