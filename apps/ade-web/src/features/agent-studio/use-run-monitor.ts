"use client";

import { useCallback, useEffect, useRef } from "react";

import { getRun } from "./api";
import { openRunEventStream } from "./event-stream";
import { readWithDeadline } from "./read-with-deadline";
import type { Run, RunEvent } from "./types";

export const TERMINAL_RUN_STATUSES = new Set(["succeeded", "failed", "cancelled"]);
export const QUIESCENT_RUN_STATUSES = new Set([...TERMINAL_RUN_STATUSES, "paused"]);
export type OwnershipGuard = () => boolean;

type RunMonitorCallbacks = {
  onEvent: (event: RunEvent, isCurrent: OwnershipGuard) => void;
  readEvents: (runId: string, isCurrent: OwnershipGuard) => Promise<void>;
  onSnapshot: (run: Run) => void;
  onReadDetails: (conversationId: string, isCurrent: OwnershipGuard) => void;
  onComplete: (run: Run, isCurrent: OwnershipGuard, signal: AbortSignal) => Promise<boolean>;
  onChecking: (checking: boolean) => void;
  onWarning: (warning: string) => void;
};

type Monitor = { runId: string; settled: Run["status"] | null; dispose: () => void };
type AcceptedAttempt = { retryOf?: number; openStream: boolean; snapshot?: Run; beforeReply?: () => void };

export function useRunMonitor({
  onEvent, readEvents, onSnapshot, onReadDetails, onComplete, onChecking, onWarning,
}: RunMonitorCallbacks) {
  const monitorRef = useRef<Monitor | null>(null);

  const stopMonitoring = useCallback(() => {
    const monitor = monitorRef.current;
    monitorRef.current = null;
    monitor?.dispose();
  }, []);

  const isMonitoring = useCallback((runId: string) => {
    return monitorRef.current?.runId === runId && !monitorRef.current.settled;
  }, []);
  const ownsRun = useCallback((runId: string) => monitorRef.current?.runId === runId, []);
  const hasTerminalOutcome = useCallback((runId: string) => {
    const monitor = monitorRef.current;
    return monitor?.runId === runId && monitor.settled !== null && TERMINAL_RUN_STATUSES.has(monitor.settled);
  }, []);

  const monitorRun = useCallback((
    runId: string, conversationId: string, selectionIsCurrent: OwnershipGuard, accepted?: AcceptedAttempt,
  ) => {
    if (!selectionIsCurrent() || isMonitoring(runId)) return;
    stopMonitoring();
    const owner = new AbortController();
    let source: EventSource | undefined;
    let poll: ReturnType<typeof setInterval> | undefined;
    function closeStream() {
      source?.close();
      source = undefined;
    }
    const monitor: Monitor = {
      runId, settled: null,
      dispose() { closeStream(); clearInterval(poll); owner.abort(); },
    };
    monitorRef.current = monitor;
    // The final evidence reads may finish after observation ends. They lose
    // ownership on selection change or when a newer monitor takes over.
    const isCurrent = () => monitorRef.current === monitor && selectionIsCurrent();
    const isObserving = () => isCurrent() && !monitor.settled;
    let reading = false;
    let eventsRead: Promise<void> | undefined;
    let requested = false;
    let terminalHint = 0;
    let streamInterrupted = false;
    let evidenceFor = "";
    let snapshot = accepted?.snapshot;
    onChecking(Boolean(accepted));
    onWarning("");

    async function reconcile() {
      if (!isObserving() || reading) return;
      reading = true;
      requested = false;
      try {
        const next = snapshot ?? await readWithDeadline("Run status read", (signal) => getRun(runId, signal), owner.signal);
        snapshot = undefined;
        if (!isObserving()) return;
        if (next.id !== runId || next.conversation_id !== conversationId) {
          throw new Error("Run status returned an unexpected run or conversation identity.");
        }
        // Retry can be pending with the old count. Only the superseded
        // paused snapshot is ineligible to settle this acknowledged retry.
        if (next.status === "paused" && accepted?.retryOf !== undefined && next.attempt_count <= accepted.retryOf) return;
        const quiescent = QUIESCENT_RUN_STATUSES.has(next.status);
        if (quiescent) {
          closeStream();
          onChecking(true);
          const outcome = `${next.attempt_count}:${next.status}`;
          if (evidenceFor !== outcome) {
            evidenceFor = outcome;
            onReadDetails(conversationId, isCurrent);
            // Let any earlier log read finish, then fetch the newly settled
            // evidence independently of retries of the transcript read.
            requestEvents();
          }
          if (next.status === "succeeded") accepted?.beforeReply?.();
          const complete = await readWithDeadline(
            "Saved chat readback", (signal) => onComplete(next, isCurrent, signal), owner.signal,
          );
          if (!complete || !isObserving()) return;
        } else {
          evidenceFor = "";
          if (!eventsRead) requestEvents();
        }
        onSnapshot(next);
        onChecking(false);
        onWarning(!quiescent && streamInterrupted ? "Event stream interrupted; status polling remains active." : "");
        if (quiescent) {
          monitor.settled = next.status;
          clearInterval(poll);
        }
      } catch (error) {
        if (isObserving()) {
          const detail = error instanceof Error ? error.message : String(error);
          onWarning(`Could not verify the saved reply. Status polling remains active. ${detail}`);
        }
      } finally {
        reading = false;
        if (requested) void reconcile();
      }
    }

    function requestEvents() {
      const previous = eventsRead ?? Promise.resolve();
      const read = previous.then(() => readEvents(runId, isCurrent));
      eventsRead = read;
      void read.finally(() => { if (eventsRead === read) eventsRead = undefined; });
    }

    if (accepted?.openStream !== false) {
      source = openRunEventStream(runId, {
        onEvent: (event) => {
          if (!source || !isObserving() || event.run_id !== runId) return;
          streamInterrupted = false;
          onEvent(event, isCurrent);
        },
        onTerminal: (event) => {
          if (!source || !isObserving() || event.run_id !== runId) return;
          if (reading && event.sequence <= terminalHint) return;
          terminalHint = event.sequence;
          requested = true;
          void reconcile();
        },
        onError: () => {
          if (!source || !isObserving()) return;
          streamInterrupted = true;
          onWarning("Event stream interrupted; status polling remains active.");
        },
      });
    }
    poll = setInterval(() => { void reconcile(); }, 1500);
    if (accepted) void reconcile();
  }, [isMonitoring, onChecking, onComplete, onEvent, onReadDetails, onSnapshot, onWarning, readEvents, stopMonitoring]);

  useEffect(() => () => stopMonitoring(), [stopMonitoring]);

  return { monitorRun, stopMonitoring, isMonitoring, ownsRun, hasTerminalOutcome };
}
