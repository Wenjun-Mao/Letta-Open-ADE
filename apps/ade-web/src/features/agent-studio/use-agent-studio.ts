"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import {
  acceptTurn, cancelRun, createAgentStudioSession, getAgentStudioOptions, listAgentStudioDefinitions,
  listAgentStudioSessions, listAgentStudioSubjects, retryRun,
} from "./api";
import { useResourceActions } from "./resource-actions";
import { identityKey, isArchived, NEW_RESOURCE_VALUE, selectedConversationFromQuery } from "./selection";
import { sessionDraftPayload } from "./session-draft";
import { useDefinitionVersion } from "./use-definition-version";
import { useRelationshipMemory } from "./use-relationship-memory";
import { useRunEvents } from "./use-run-events";
import { useRunMonitor, TERMINAL_RUN_STATUSES, QUIESCENT_RUN_STATUSES, type OwnershipGuard } from "./use-run-monitor";
import { useSelectedConversation } from "./use-selected-conversation";
import type { AgentDefinition, AgentStudioOptions, AgentStudioSession, MemorySubject, MessageSource, Run } from "./types";

function messageFrom(error: unknown): string {
  return error instanceof Error ? error.message : String(error || "Unexpected Agent Studio error.");
}

function clampNumber(value: number, minimum: number, maximum: number): number {
  if (!Number.isFinite(value)) return minimum;
  return Math.max(minimum, Math.min(maximum, value));
}

export function useAgentStudio() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const conversationId = selectedConversationFromQuery(searchParams.get("conversation"));
  const selectedId = useRef<string | null | undefined>(undefined);
  const selectionEpoch = useRef(0);
  const workspaceEpoch = useRef(0);
  const mounted = useRef(false);
  const includeArchivedRef = useRef(false);
  const bindingSelection = useRef<string | null>(null);
  const selectedAction = useRef<symbol | null>(null);
  const createAttempt = useRef<{ signature: string; idempotencyKey: string } | null>(null);
  const turnAttempt = useRef<{ signature: string; idempotencyKey: string } | null>(null);
  const retryAttempts = useRef(new Map<string, { attempt: number; key: string; posting: boolean }>());

  const [options, setOptions] = useState<AgentStudioOptions | null>(null);
  const [sessions, setSessions] = useState<AgentStudioSession[]>([]);
  const [definitions, setDefinitions] = useState<AgentDefinition[]>([]);
  const [subjects, setSubjects] = useState<MemorySubject[]>([]);
  const [observedRun, setObservedRun] = useState<Run | null>(null);
  const [checkingReadback, setCheckingReadback] = useState(false);
  const [postingRetries, setPostingRetries] = useState<ReadonlySet<string>>(() => new Set());
  const [loading, setLoading] = useState(true);
  const [workspaceBusy, setWorkspaceBusy] = useState(false);
  const [actionBusy, setActionBusy] = useState(false);
  const [error, setError] = useState("");
  const [selectedError, setSelectedError] = useState("");
  const [workspaceError, setWorkspaceError] = useState("");
  const [streamWarning, setStreamWarning] = useState("");
  const [includeArchived, setIncludeArchived] = useState(false);
  const [message, setMessage] = useState("");
  const [timeoutSeconds, setTimeoutSeconds] = useState(180);
  const [retryCount, setRetryCount] = useState(0);
  const [title, setTitle] = useState("New conversation");
  const [definitionChoice, setDefinitionChoice] = useState(NEW_RESOURCE_VALUE);
  const [definitionName, setDefinitionName] = useState("ADE Companion");
  const [definitionKey, setDefinitionKey] = useState(() => identityKey("studio-character"));
  const [subjectChoice, setSubjectChoice] = useState(NEW_RESOURCE_VALUE);
  const [subjectName, setSubjectName] = useState("New memory subject");
  const [subjectKey, setSubjectKey] = useState(() => identityKey("studio-person"));
  const [subjectRename, setSubjectRename] = useState("");

  const bindSelection = useCallback((id: string | null): OwnershipGuard => {
    const epoch = selectionEpoch.current;
    return () => mounted.current && selectedId.current === id && selectionEpoch.current === epoch;
  }, []);

  const beginAction = useCallback((id: string) => {
    const isCurrent = bindSelection(id);
    if (!isCurrent() || selectedAction.current) return null;
    const action = Symbol();
    selectedAction.current = action;
    setActionBusy(true);
    setError("");
    return {
      isCurrent,
      finish() {
        if (!isCurrent() || selectedAction.current !== action) return;
        selectedAction.current = null;
        setActionBusy(false);
      },
    };
  }, [bindSelection]);

  const refreshWorkspace = useCallback(async (ownerIsCurrent?: OwnershipGuard) => {
    if (!mounted.current) return;
    const epoch = ++workspaceEpoch.current;
    const showArchived = includeArchivedRef.current;
    setLoading(true);
    try {
      const [nextOptions, nextSessions, nextDefinitions, nextSubjects] = await Promise.all([
        getAgentStudioOptions(), listAgentStudioSessions(showArchived),
        listAgentStudioDefinitions(showArchived), listAgentStudioSubjects(showArchived),
      ]);
      if (epoch !== workspaceEpoch.current) return;
      setOptions(nextOptions);
      setSessions(nextSessions.items);
      setDefinitions(nextDefinitions.items);
      setSubjects(nextSubjects.items);
      setTimeoutSeconds((current) => current || nextOptions.default_timeout_seconds);
      setRetryCount((current) => current || nextOptions.default_retry_count);
      if (!ownerIsCurrent || ownerIsCurrent()) setWorkspaceError("");
    } catch (exc) {
      if (epoch === workspaceEpoch.current && (!ownerIsCurrent || ownerIsCurrent())) setWorkspaceError(messageFrom(exc));
    } finally {
      if (epoch === workspaceEpoch.current) setLoading(false);
    }
  }, []);

  const {
    session, conversation, history, turnActivity, evidenceMessageId, evidenceError,
    reset: resetConversation, showEvidence, latestOnReply, getLoadedRunId,
    refresh: readSelected, refreshDetails, loadOlderMessages: readOlderMessages,
  } = useSelectedConversation(bindSelection);
  const memory = useRelationshipMemory(session);
  const { trace, resetTrace, recordEvent, readEvents } = useRunEvents();

  const readChat = useCallback(async (id: string, isCurrent: OwnershipGuard, signal?: AbortSignal) => {
    const applied = await readSelected(id, isCurrent, signal);
    if (applied && isCurrent() && !signal?.aborted) setSelectedError("");
    return applied;
  }, [readSelected]);

  const refreshSelected = useCallback(async (id: string, isCurrent: OwnershipGuard) => {
    refreshDetails(id, isCurrent);
    try {
      await readChat(id, isCurrent);
    } catch (exc) {
      if (isCurrent()) setSelectedError(messageFrom(exc));
    }
  }, [readChat, refreshDetails]);

  const onComplete = useCallback((nextRun: Run, isCurrent: OwnershipGuard, signal: AbortSignal) => {
    return readChat(nextRun.conversation_id, isCurrent, signal);
  }, [readChat]);

  const { monitorRun, stopMonitoring, isMonitoring, ownsRun, hasTerminalOutcome } = useRunMonitor({
    onEvent: recordEvent, readEvents, onSnapshot: setObservedRun, onReadDetails: refreshDetails, onComplete,
    onChecking: setCheckingReadback, onWarning: setStreamWarning,
  });
  const latestRun = session?.latest_run;
  const run = latestRun && observedRun && latestRun.id !== observedRun.id && !isMonitoring(observedRun.id)
    ? latestRun : observedRun ?? latestRun ?? null;
  const checkingRun = checkingReadback || Boolean(run && postingRetries.has(run.id));
  const activeRun = checkingRun || Boolean(run && !TERMINAL_RUN_STATUSES.has(run.status));

  const { setSessionArchived, setDefinitionArchived, setSubjectArchived, renameSubject } = useResourceActions({
    session, subjectRename, refreshWorkspace, refreshSelected, beginAction, setError,
  });
  const definitionVersion = useDefinitionVersion({
    session, definitions, refreshWorkspace, setDefinitionChoice, setBusy: setWorkspaceBusy, setError,
  });

  const activateSelection = useCallback((id: string | null) => {
    if (id === selectedId.current) return;
    selectedId.current = id;
    selectionEpoch.current += 1;
    bindingSelection.current = null;
    selectedAction.current = null;
    stopMonitoring();
    resetConversation(id);
    resetTrace();
    setObservedRun(null);
    setCheckingReadback(false);
    setActionBusy(false);
    setError("");
    setSelectedError("");
    setStreamWarning("");
    if (id) void refreshSelected(id, bindSelection(id));
  }, [bindSelection, refreshSelected, resetConversation, resetTrace, stopMonitoring]);

  const selectConversation = useCallback((id: string | null) => {
    if (id === selectedId.current) return;
    activateSelection(id);
    const params = new URLSearchParams(searchParams.toString());
    if (id) params.set("conversation", id);
    else params.delete("conversation");
    const query = params.toString();
    router.replace(query ? `${pathname}?${query}` : pathname);
  }, [pathname, router, searchParams, activateSelection]);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      selectedId.current = undefined;
      selectionEpoch.current += 1;
      workspaceEpoch.current += 1;
    };
  }, []);

  useEffect(() => { void refreshWorkspace(); }, [includeArchived, refreshWorkspace]);
  useEffect(() => activateSelection(conversationId), [conversationId, activateSelection]);

  useEffect(() => {
    if (!session || !bindSelection(session.conversation.id)()) return;
    setSubjectRename(session.memory_subject.display_name);
    if (bindingSelection.current === session.conversation.id) return;
    bindingSelection.current = session.conversation.id;
    setSubjectChoice(session.memory_subject.id);
    setDefinitionChoice(session.agent_definition.id);
  }, [bindSelection, session]);

  const latestConversation = session?.conversation.id;
  const latestId = latestRun?.id;
  const latestStatus = latestRun?.status;
  const retryPosting = Boolean(latestId && postingRetries.has(latestId));
  useEffect(() => {
    if (!latestConversation || !latestId || !latestStatus || retryPosting || isMonitoring(latestId)) return;
    const isCurrent = bindSelection(latestConversation);
    if (QUIESCENT_RUN_STATUSES.has(latestStatus)) {
      if (!ownsRun(latestId)) void readEvents(latestId, isCurrent);
    } else monitorRun(latestId, latestConversation, isCurrent);
  }, [bindSelection, isMonitoring, latestConversation, latestId, latestStatus, monitorRun, ownsRun, readEvents, retryPosting]);

  async function createSession() {
    const isCurrent = bindSelection(selectedId.current ?? null);
    try {
      const draft = { title, definitionChoice, definitionName, definitionKey, subjectChoice, subjectName, subjectKey };
      const signature = JSON.stringify(draft);
      if (createAttempt.current?.signature !== signature) {
        createAttempt.current = { signature, idempotencyKey: identityKey("studio-session") };
      }
      const payload = sessionDraftPayload(options, draft, createAttempt.current.idempotencyKey);
      setWorkspaceBusy(true);
      setError("");
      const created = await createAgentStudioSession(payload);
      createAttempt.current = null;
      await refreshWorkspace(isCurrent);
      if (!isCurrent()) return;
      setDefinitionChoice(created.agent_definition.id);
      setSubjectChoice(created.memory_subject.id);
      setDefinitionKey(identityKey("studio-character"));
      setSubjectKey(identityKey("studio-person"));
      setSubjectName("");
      setTitle("New conversation");
      selectConversation(created.conversation.id);
    } catch (exc) {
      if (isCurrent()) setError(messageFrom(exc));
    } finally {
      setWorkspaceBusy(false);
    }
  }

  async function refreshChat() {
    const id = selectedId.current;
    if (!id) return;
    const isCurrent = bindSelection(id);
    await Promise.all([refreshSelected(id, isCurrent), run?.conversation_id === id && readEvents(run.id, isCurrent)]);
  }

  async function loadOlderMessages() {
    const isCurrent = bindSelection(conversation?.id ?? null);
    try {
      await readOlderMessages();
    } catch (exc) {
      if (isCurrent()) setError(messageFrom(exc));
    }
  }

  async function openEvidence(evidence: MessageSource) {
    showEvidence(evidence);
    if (selectedId.current === evidence.conversation_id) {
      await refreshSelected(evidence.conversation_id, bindSelection(evidence.conversation_id));
    } else selectConversation(evidence.conversation_id);
  }

  async function returnToLatestMessages() {
    if (!session) return;
    const id = session.conversation.id;
    showEvidence(null);
    await refreshSelected(id, bindSelection(id));
  }

  async function sendMessage() {
    const content = message.trim();
    if (!session || !content || isArchived(session.conversation) || activeRun) return;
    const id = session.conversation.id;
    const action = beginAction(id);
    if (!action) return;
    const payload = { content, timeout_seconds: clampNumber(timeoutSeconds, 5, 600), retry_count: clampNumber(retryCount, 0, options?.max_retry_count || 5) };
    const signature = JSON.stringify({ conversationId: id, ...payload });
    if (turnAttempt.current?.signature !== signature) {
      turnAttempt.current = { signature, idempotencyKey: identityKey("turn") };
    }
    const key = turnAttempt.current.idempotencyKey;
    setMessage("");
    try {
      const accepted = await acceptTurn(id, { ...payload, idempotency_key: key });
      if (turnAttempt.current?.idempotencyKey === key) turnAttempt.current = null;
      if (!action.isCurrent()) return;
      showEvidence(null);
      resetTrace();
      void refreshSelected(id, action.isCurrent); // Read the accepted user message while the reply is running.
      monitorRun(accepted.run_id, id, action.isCurrent, { openStream: !QUIESCENT_RUN_STATUSES.has(accepted.status) });
    } catch (exc) {
      if (!action.isCurrent()) return;
      setMessage(content);
      setError(messageFrom(exc));
      await refreshSelected(id, action.isCurrent);
    } finally {
      action.finish();
    }
  }

  async function cancelActiveRun() {
    if (!run || checkingRun || TERMINAL_RUN_STATUSES.has(run.status)) return;
    const id = run.conversation_id;
    const action = beginAction(id);
    if (!action) return;
    try {
      const cancelled = await cancelRun(run.id);
      if (!action.isCurrent() || hasTerminalOutcome(run.id)) return;
      if (cancelled.id !== run.id || cancelled.conversation_id !== id) throw new Error("Cancel returned an unexpected run identity.");
      if (TERMINAL_RUN_STATUSES.has(cancelled.status)) {
        stopMonitoring();
        monitorRun(run.id, id, action.isCurrent, { openStream: false, snapshot: cancelled });
      }
    } catch (exc) {
      if (action.isCurrent() && !hasTerminalOutcome(run.id)) setError(messageFrom(exc));
    } finally {
      action.finish();
    }
  }

  async function retryPausedRun() {
    if (!run || run.status !== "paused" || checkingRun) return;
    const saved = run;
    let retry = retryAttempts.current.get(saved.id);
    if (retry?.posting) return;
    const action = beginAction(saved.conversation_id);
    if (!action) return;
    if (!retry || retry.attempt !== saved.attempt_count) {
      retry = { attempt: saved.attempt_count, key: identityKey("saved-input-retry"), posting: false };
      retryAttempts.current.set(saved.id, retry);
    }
    const revealReply = latestOnReply();
    retry.posting = true;
    setPostingRetries((current) => new Set(current).add(saved.id));
    try {
      const accepted = await retryRun(saved.id, retry.attempt, retry.key);
      if (accepted.run_id !== saved.id) throw new Error("Retry returned an unexpected saved run identity.");
      // A return to the same chat may have loaded the old pause before the
      // write committed. Only the newly selected generation owns readback.
      const currentSelection = bindSelection(saved.conversation_id);
      const loadedId = getLoadedRunId();
      if (!currentSelection() || (loadedId && loadedId !== saved.id)) return;
      monitorRun(saved.id, saved.conversation_id, currentSelection, {
        retryOf: retry.attempt, openStream: !QUIESCENT_RUN_STATUSES.has(accepted.status),
        beforeReply: () => { if (action.isCurrent()) revealReply(); },
      });
    } catch (exc) {
      if (action.isCurrent()) setError(messageFrom(exc));
    } finally {
      retry.posting = false;
      if (mounted.current) setPostingRetries((current) => {
        const next = new Set(current);
        next.delete(saved.id);
        return next;
      });
      action.finish();
    }
  }

  return {
    options, sessions, definitions, subjects, session, conversation, memory, run,
    runs: history.items, activity: turnActivity.items, events: trace.runId === run?.id ? trace.items : [],
    historyUnavailable: history.unavailable, activityUnavailable: turnActivity.unavailable,
    eventsUnavailable: trace.runId === run?.id && trace.unavailable,
    canRefreshChat: Boolean(selectedError || history.unavailable || turnActivity.unavailable || (trace.runId === run?.id && trace.unavailable)),
    loading, busy: workspaceBusy || actionBusy, error: selectedError || error || workspaceError, streamWarning,
    includeArchived, message, timeoutSeconds, retryCount, title, definitionChoice, definitionName, definitionKey,
    subjectChoice, subjectName, subjectKey, subjectRename, evidenceMessageId, evidenceError, ...definitionVersion,
    activeRun, checkingRun,
    setIncludeArchived(value: boolean) { includeArchivedRef.current = value; setIncludeArchived(value); },
    setMessage, setTimeoutSeconds: (value: number) => setTimeoutSeconds(clampNumber(value, 5, 600)),
    setRetryCount: (value: number) => setRetryCount(clampNumber(value, 0, options?.max_retry_count || 5)),
    setTitle, setDefinitionChoice, setDefinitionName, setDefinitionKey, setSubjectChoice,
    selectSubjectForNewConversation: setSubjectChoice, setSubjectName, setSubjectKey, setSubjectRename,
    selectConversation, refreshWorkspace, createSession, setSessionArchived, setDefinitionArchived, setSubjectArchived,
    renameSubject, sendMessage, cancelActiveRun, retryPausedRun, loadOlderMessages, openEvidence, returnToLatestMessages, refreshChat,
  };
}
