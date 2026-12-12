import { requestJson as baseRequestJson, type ApiRequestOptions, type RequestOptions } from "@/shared/api/client";

import type {
  AgentDefinition,
  AgentStudioOptions,
  AgentStudioSession,
  ConversationState,
  CreateDefinition,
  CreateSession,
  MemorySubject,
  MemoryDelivery,
  MemoryDeliveries,
  MemorySource,
  MemoryOperations,
  Run,
  TurnAccepted,
  RunEvent,
  RelationshipMemories,
  TurnActivity,
} from "./types";

type ListResponse<T> = { total: number; items: T[] };

function requestJson<T>(path: string, options?: RequestOptions): Promise<T> {
  return baseRequestJson<T>(path, options);
}

function listPath(path: string, includeArchived: boolean): string {
  const query = new URLSearchParams({ limit: "200", offset: "0" });
  if (includeArchived) query.set("include_archived", "true");
  return `${path}?${query.toString()}`;
}

export function getAgentStudioOptions(): Promise<AgentStudioOptions> {
  return requestJson("/api/v3/agent-studio/options");
}

export function listAgentStudioSessions(includeArchived = false): Promise<ListResponse<AgentStudioSession>> {
  return requestJson(listPath("/api/v3/agent-studio/sessions", includeArchived));
}

export function getAgentStudioSession(conversationId: string, signal?: AbortSignal): Promise<AgentStudioSession> {
  return requestJson(`/api/v3/agent-studio/sessions/${encodeURIComponent(conversationId)}`, { signal });
}

export function createAgentStudioSession(payload: CreateSession): Promise<AgentStudioSession> {
  return requestJson("/api/v3/agent-studio/sessions", { method: "POST", body: payload });
}

export function archiveAgentStudioSession(conversationId: string): Promise<AgentStudioSession> {
  return requestJson(`/api/v3/agent-studio/sessions/${encodeURIComponent(conversationId)}`, { method: "DELETE" });
}

export function restoreAgentStudioSession(conversationId: string): Promise<AgentStudioSession> {
  return requestJson(`/api/v3/agent-studio/sessions/${encodeURIComponent(conversationId)}/restore`, { method: "POST" });
}

export function getConversationState(conversationId: string, beforeSequence?: number, signal?: AbortSignal): Promise<ConversationState> {
  const query = new URLSearchParams({ message_limit: "120" });
  if (beforeSequence) query.set("before_sequence", String(beforeSequence));
  return requestJson(`/api/v3/agent-studio/sessions/${encodeURIComponent(conversationId)}/state?${query.toString()}`, { signal });
}

export function listAgentStudioDefinitions(includeArchived = false): Promise<ListResponse<AgentDefinition>> {
  return requestJson(listPath("/api/v3/agent-studio/definitions", includeArchived));
}

export function createAgentStudioDefinition(payload: CreateDefinition): Promise<AgentDefinition> {
  return requestJson("/api/v3/agent-studio/definitions", { method: "POST", body: payload });
}

export function archiveAgentStudioDefinition(rootId: string): Promise<AgentDefinition> {
  return requestJson(`/api/v3/agent-studio/definitions/${encodeURIComponent(rootId)}`, { method: "DELETE" });
}

export function restoreAgentStudioDefinition(rootId: string): Promise<AgentDefinition> {
  return requestJson(`/api/v3/agent-studio/definitions/${encodeURIComponent(rootId)}/restore`, { method: "POST" });
}

export function listAgentStudioSubjects(includeArchived = false): Promise<ListResponse<MemorySubject>> {
  return requestJson(listPath("/api/v3/agent-studio/subjects", includeArchived));
}

export function createAgentStudioSubject(payload: { external_key: string; display_name: string }): Promise<MemorySubject> {
  return requestJson("/api/v3/agent-studio/subjects", { method: "POST", body: payload });
}

export function updateAgentStudioSubject(
  subjectId: string,
  payload: { display_name: string; expected_version: number },
): Promise<MemorySubject> {
  return requestJson(`/api/v3/agent-studio/subjects/${encodeURIComponent(subjectId)}`, { method: "PATCH", body: payload });
}

export function archiveAgentStudioSubject(subjectId: string): Promise<MemorySubject> {
  return requestJson(`/api/v3/agent-studio/subjects/${encodeURIComponent(subjectId)}`, { method: "DELETE" });
}

export function restoreAgentStudioSubject(subjectId: string): Promise<MemorySubject> {
  return requestJson(`/api/v3/agent-studio/subjects/${encodeURIComponent(subjectId)}/restore`, { method: "POST" });
}

function relationshipPath(subjectId: string, characterRootId: string): string {
  return `/api/v3/memory/subjects/${encodeURIComponent(subjectId)}/characters/${encodeURIComponent(characterRootId)}`;
}

export function getRelationshipMemories(subjectId: string, characterRootId: string, offset = 0): Promise<RelationshipMemories> {
  return requestJson(`${relationshipPath(subjectId, characterRootId)}/memories?limit=100&offset=${offset}`);
}

export function getMemoryDeliveries(subjectId: string, characterRootId: string, offset = 0): Promise<MemoryDeliveries> {
  return requestJson(`${relationshipPath(subjectId, characterRootId)}/deliveries?limit=100&offset=${offset}`);
}

export function getMemoryOperations(subjectId: string, characterRootId: string, offset = 0): Promise<MemoryOperations> {
  return requestJson(`${relationshipPath(subjectId, characterRootId)}/operations?limit=100&offset=${offset}`);
}

export function getMemorySource(subjectId: string, characterRootId: string, documentId: string): Promise<MemorySource> {
  return requestJson(`${relationshipPath(subjectId, characterRootId)}/sources/${encodeURIComponent(documentId)}`);
}

export function retryMemoryDelivery(subjectId: string, characterRootId: string, delivery: MemoryDelivery): Promise<MemoryDelivery> {
  return requestJson(`${relationshipPath(subjectId, characterRootId)}/deliveries/${encodeURIComponent(delivery.operation_id)}/retry`, {
    method: "POST", body: { expected_check_count: delivery.check_count },
  });
}

export function acceptTurn(
  conversationId: string,
  payload: { content: string; idempotency_key: string; timeout_seconds: number; retry_count: number },
): Promise<TurnAccepted> {
  return requestJson(`/api/v3/conversations/${encodeURIComponent(conversationId)}/turns`, { method: "POST", body: payload });
}

export function getRun(runId: string, signal?: AbortSignal): Promise<Run> {
  return requestJson(`/api/v3/runs/${encodeURIComponent(runId)}`, { signal });
}

export function listConversationRuns(conversationId: string, signal?: AbortSignal): Promise<ListResponse<Run>> {
  return requestJson(`/api/v3/conversations/${encodeURIComponent(conversationId)}/runs`, { signal });
}

export function listConversationActivity(conversationId: string, signal?: AbortSignal): Promise<{ items: TurnActivity[] }> {
  return requestJson(`/api/v3/conversations/${encodeURIComponent(conversationId)}/activity`, { signal });
}

export function cancelRun(runId: string): Promise<Run> {
  return requestJson(`/api/v3/runs/${encodeURIComponent(runId)}/cancel`, { method: "POST" });
}

export function retryRun(runId: string, expectedAttemptCount: number, idempotencyKey: string): Promise<TurnAccepted> {
  return requestJson(`/api/v3/runs/${encodeURIComponent(runId)}/retry`, {
    method: "POST", body: { expected_attempt_count: expectedAttemptCount, idempotency_key: idempotencyKey },
  });
}

export function getRunEventLog(runId: string, limit: number, afterSequence: number, signal?: AbortSignal): Promise<ListResponse<RunEvent>> {
  return requestJson(`/api/v3/runs/${encodeURIComponent(runId)}/event-log?limit=${limit}&after_sequence=${afterSequence}`, { signal });
}

export function runEventsUrl(runId: string): string {
  return `/api/v3/runs/${encodeURIComponent(runId)}/events`;
}

// Dashboard still consumes this small, read-only count adapter. It counts
// Agent Studio definition records without a second agent backend.
export type AgentListItem = {
  id: string;
  name: string;
  model: string;
  created_at: string;
  last_updated_at: string;
  last_interaction_at: string;
  archived: boolean;
};

export async function listAgents(
  _limit = 200,
  _includeLastInteraction = false,
  includeArchived = false,
  options?: ApiRequestOptions,
): Promise<ListResponse<AgentListItem>> {
  const response = await requestJson<ListResponse<AgentDefinition>>(
    listPath("/api/v3/agent-studio/definitions", includeArchived),
    options,
  );
  return {
    total: response.total,
    items: response.items.map((definition) => ({
      id: definition.agent_definition_id || definition.id,
      name: definition.name,
      model: definition.deployments.find((deployment) => deployment.role === "conversation")?.route_alias || "native",
      created_at: definition.created_at,
      last_updated_at: definition.created_at,
      last_interaction_at: definition.created_at,
      archived: Boolean(definition.archived_at),
    })),
  };
}
