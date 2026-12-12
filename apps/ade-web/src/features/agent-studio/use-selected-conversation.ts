"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { getAgentStudioSession, getConversationState, listConversationActivity, listConversationRuns } from "./api";
import { readWithDeadline } from "./read-with-deadline";
import type { AgentStudioSession, ConversationState, MessageSource, Run, TurnActivity } from "./types";
import type { OwnershipGuard } from "./use-run-monitor";

type EvidenceRead<T> = { items: T[] | null; unavailable: boolean };
const pendingEvidence = { items: null, unavailable: false };

type EvidenceRequests = {
  controller: AbortController;
  reading: boolean;
  queued?: () => void;
};

function evidenceRequests(): EvidenceRequests {
  return { controller: new AbortController(), reading: false };
}

function withLoadedMessages(latest: ConversationState, loaded: ConversationState): ConversationState {
  const nextBefore = latest.next_before_sequence === null || loaded.next_before_sequence === null
    ? null : Math.min(latest.next_before_sequence, loaded.next_before_sequence);
  return {
    ...latest,
    messages: [...new Map([...loaded.messages, ...latest.messages].map((entry) => [entry.id, entry])).values()]
      .sort((left, right) => left.sequence - right.sequence),
    messages_truncated: nextBefore !== null,
    next_before_sequence: nextBefore,
  };
}

export function useSelectedConversation(bindSelection: (conversationId: string) => OwnershipGuard) {
  const [session, setSession] = useState<AgentStudioSession | null>(null);
  const [conversation, setConversation] = useState<ConversationState | null>(null);
  const [history, setHistory] = useState<EvidenceRead<Run>>(pendingEvidence);
  const [turnActivity, setTurnActivity] = useState<EvidenceRead<TurnActivity>>(pendingEvidence);
  const [evidenceMessageId, setEvidenceMessageId] = useState("");
  const [evidenceError, setEvidenceError] = useState("");
  const loadedRunId = useRef<string | undefined>(undefined);
  const readEpoch = useRef(0);
  const details = useRef<EvidenceRequests | null>(null);
  const view = useRef<{ evidence: MessageSource | null }>({ evidence: null });
  const appliedView = useRef<typeof view.current | null>(null);
  const olderPage = useRef<{ cursor: number; view: typeof view.current } | null>(null);

  const reset = useCallback((conversationId: string | null) => {
    readEpoch.current += 1;
    details.current?.controller.abort();
    details.current = null;
    const evidence = view.current.evidence;
    if (evidence?.conversation_id !== conversationId) view.current = { evidence: null };
    appliedView.current = null;
    loadedRunId.current = undefined;
    olderPage.current = null;
    setSession(null);
    setConversation(null);
    setHistory(pendingEvidence);
    setTurnActivity(pendingEvidence);
    setEvidenceMessageId("");
    setEvidenceError("");
  }, []);

  useEffect(() => () => details.current?.controller.abort(), []);

  const showEvidence = useCallback((evidence: MessageSource | null) => {
    if (evidence || view.current.evidence) view.current = { evidence };
    setEvidenceError("");
    setEvidenceMessageId("");
  }, []);

  const latestOnReply = useCallback(() => {
    const origin = view.current;
    return () => {
      if (origin === view.current && origin.evidence) showEvidence(null);
    };
  }, [showEvidence]);
  const getLoadedRunId = useCallback(() => loadedRunId.current, []);

  const refreshDetails = useCallback((conversationId: string, ownerIsCurrent: OwnershipGuard) => {
    if (!ownerIsCurrent()) return;
    const requests = details.current ??= evidenceRequests();
    const isCurrent = () => ownerIsCurrent() && details.current === requests;

    async function load<T>(
      name: string, read: (signal: AbortSignal) => Promise<{ items: T[] }>,
      publish: (state: EvidenceRead<T>) => void,
    ) {
      try {
        const result = await readWithDeadline(name, read, requests.controller.signal);
        if (isCurrent()) publish({ items: result.items, unavailable: false });
      } catch {
        if (isCurrent()) publish({ items: null, unavailable: true });
      }
    }

    function start() {
      if (!isCurrent()) return;
      requests.reading = true;
      void Promise.all([
        load("Run history read", (signal) => listConversationRuns(conversationId, signal), setHistory),
        load("Turn activity read", (signal) => listConversationActivity(conversationId, signal), setTurnActivity),
      ]).then(() => {
        requests.reading = false;
        const queued = requests.queued;
        requests.queued = undefined;
        queued?.();
      });
    }

    if (requests.reading) requests.queued = start;
    else start();
  }, []);

  const refresh = useCallback(async (
    conversationId: string, ownerIsCurrent: OwnershipGuard, signal?: AbortSignal,
  ): Promise<boolean> => {
    if (!ownerIsCurrent() || signal?.aborted) return false;
    const epoch = ++readEpoch.current;
    const requestedView = view.current;
    const target = requestedView.evidence;
    const isCurrent = () => ownerIsCurrent() && !signal?.aborted
      && epoch === readEpoch.current && view.current === requestedView;
    try {
      const [nextSession, page] = await Promise.all([
        getAgentStudioSession(conversationId, signal),
        getConversationState(conversationId, target ? target.message_sequence + 1 : undefined, signal),
      ]);
      if (!isCurrent()) return false;
      let latest = page;
      let anchor = target;
      if (target && !page.messages.some((entry) => entry.id === target.message_id && entry.sequence === target.message_sequence)) {
        setEvidenceMessageId("");
        setEvidenceError("The cited message could not be verified in its original conversation.");
        latest = await getConversationState(conversationId, undefined, signal);
        if (!isCurrent()) return false;
        anchor = null;
      }
      if (nextSession.conversation.id !== conversationId || latest.id !== conversationId) {
        throw new Error("Saved messages returned an unexpected conversation identity.");
      }
      const merge = appliedView.current === requestedView;
      appliedView.current = requestedView;
      loadedRunId.current = nextSession.latest_run?.id;
      setSession(nextSession);
      setConversation((current) => merge && current?.id === conversationId ? withLoadedMessages(latest, current) : latest);
      if (anchor && !merge) {
        setEvidenceMessageId(anchor.message_id);
        const messageId = anchor.message_id;
        window.requestAnimationFrame(() => {
          if (ownerIsCurrent() && view.current === requestedView) {
            document.getElementById(`message-${messageId}`)?.scrollIntoView({ block: "center" });
          }
        });
      }
      return true;
    } catch (error) {
      if (isCurrent()) throw error;
      return false;
    }
  }, []);

  async function loadOlderMessages() {
    const cursor = conversation?.next_before_sequence;
    if (!conversation || !cursor) return;
    const conversationId = conversation.id;
    const selectionIsCurrent = bindSelection(conversationId);
    const requestedView = view.current;
    if (!selectionIsCurrent() || appliedView.current !== requestedView
      || (olderPage.current?.cursor === cursor && olderPage.current.view === requestedView)) return;
    const request = { cursor, view: requestedView };
    olderPage.current = request;
    const isCurrent = () => selectionIsCurrent() && view.current === requestedView;
    try {
      const older = await getConversationState(conversationId, cursor);
      if (!isCurrent() || older.id !== conversationId) return;
      setConversation((current) => current?.id === conversationId
        && current.next_before_sequence === cursor ? withLoadedMessages(current, older) : current);
    } catch (error) {
      if (isCurrent()) throw error;
    } finally {
      if (olderPage.current === request) olderPage.current = null;
    }
  }

  return {
    session, conversation, history, turnActivity, evidenceMessageId, evidenceError,
    reset, showEvidence, latestOnReply, getLoadedRunId, refresh, refreshDetails, loadOlderMessages,
  };
}
