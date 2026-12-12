"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { getRunEventLog } from "./api";
import { readWithDeadline } from "./read-with-deadline";
import type { RunEvent } from "./types";
import type { OwnershipGuard } from "./use-run-monitor";

type Trace = { runId: string; items: RunEvent[]; unavailable: boolean };
const emptyTrace: Trace = { runId: "", items: [], unavailable: false };
const pageSize = 200;

export function useRunEvents() {
  const [trace, setTrace] = useState(emptyTrace);
  const currentRead = useRef<AbortController | null>(null);
  const logCursor = useRef({ runId: "", sequence: 0 });

  const resetTrace = useCallback(() => {
    currentRead.current?.abort();
    currentRead.current = null;
    logCursor.current = { runId: "", sequence: 0 };
    setTrace(emptyTrace);
  }, []);
  useEffect(() => () => currentRead.current?.abort(), []);

  const recordEvent = useCallback((event: RunEvent, isCurrent: OwnershipGuard) => {
    if (!isCurrent()) return;
    setTrace((previous) => {
      const current = previous.runId === event.run_id ? previous : { ...emptyTrace, runId: event.run_id };
      if (current.items.some((item) => item.id === event.id)) return current;
      return { ...current, items: [...current.items, event].sort((left, right) => left.sequence - right.sequence) };
    });
  }, []);

  const readEvents = useCallback(async (runId: string, isCurrent: OwnershipGuard) => {
    if (!isCurrent()) return;
    currentRead.current?.abort();
    const request = new AbortController();
    currentRead.current = request;
    const ownsRead = () => isCurrent() && currentRead.current === request && !request.signal.aborted;
    try {
      const offset = logCursor.current.runId === runId ? logCursor.current.sequence : 0;
      const { entries, total } = await readWithDeadline("Run event history read", async (signal) => {
        const first = await getRunEventLog(runId, pageSize, offset, signal);
        const entries = [...first.items];
        // The API paginates stored sequences before filtering visibility.
        for (let sequence = offset + pageSize; sequence < first.total; sequence += pageSize) {
          signal.throwIfAborted();
          const page = await getRunEventLog(runId, pageSize, sequence, signal);
          entries.push(...page.items);
        }
        return { entries, total: first.total };
      }, request.signal);
      if (!ownsRead()) return;
      logCursor.current = { runId, sequence: total };
      setTrace((current) => {
        const items = new Map(
          (current.runId === runId ? current.items : []).map((event) => [event.id, event]),
        );
        for (const event of entries) {
          if (event.run_id === runId) items.set(event.id, event);
        }
        return { runId, items: [...items.values()].sort((left, right) => left.sequence - right.sequence), unavailable: false };
      });
    } catch {
      if (!ownsRead()) return;
      setTrace((current) => ({ runId, items: current.runId === runId ? current.items : [], unavailable: true }));
    } finally {
      if (currentRead.current === request) currentRead.current = null;
    }
  }, []);

  return { trace, resetTrace, recordEvent, readEvents };
}
