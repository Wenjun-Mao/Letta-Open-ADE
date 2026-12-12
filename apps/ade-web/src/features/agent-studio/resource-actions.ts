"use client";

// Agent Studio resource archive and subject-rename commands.

import {
  archiveAgentStudioDefinition,
  archiveAgentStudioSession,
  archiveAgentStudioSubject,
  restoreAgentStudioDefinition,
  restoreAgentStudioSession,
  restoreAgentStudioSubject,
  updateAgentStudioSubject,
} from "./api";
import type { AgentStudioSession } from "./types";
import type { OwnershipGuard } from "./use-run-monitor";

type SelectionAction = { isCurrent: OwnershipGuard; finish: () => void };

type ResourceActionDependencies = {
  session: AgentStudioSession | null;
  subjectRename: string;
  refreshWorkspace: (isCurrent: OwnershipGuard) => Promise<void>;
  refreshSelected: (conversationId: string, isCurrent: OwnershipGuard) => Promise<unknown>;
  beginAction: (conversationId: string) => SelectionAction | null;
  setError: (error: string) => void;
};

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error || "Unexpected Agent Studio error.");
}

export function useResourceActions({
  session, subjectRename, refreshWorkspace, refreshSelected, beginAction, setError,
}: ResourceActionDependencies) {
  async function mutate(conversationId: string, write: () => Promise<unknown>) {
    const action = beginAction(conversationId);
    if (!action) return;
    try {
      await write();
      const workspace = refreshWorkspace(action.isCurrent);
      if (action.isCurrent()) await Promise.all([workspace, refreshSelected(conversationId, action.isCurrent)]);
      else await workspace;
    } catch (error) {
      if (action.isCurrent()) setError(errorMessage(error));
    } finally {
      action.finish();
    }
  }

  async function setSessionArchived(archived: boolean) {
    if (!session) return;
    const id = session.conversation.id;
    await mutate(id, () => archived ? archiveAgentStudioSession(id) : restoreAgentStudioSession(id));
  }

  async function setDefinitionArchived(archived: boolean) {
    const rootId = session?.agent_definition.agent_definition_id;
    if (!rootId || !session) return;
    await mutate(session.conversation.id, () => archived ? archiveAgentStudioDefinition(rootId) : restoreAgentStudioDefinition(rootId));
  }

  async function setSubjectArchived(archived: boolean) {
    if (!session) return;
    const id = session.memory_subject.id;
    await mutate(session.conversation.id, () => archived ? archiveAgentStudioSubject(id) : restoreAgentStudioSubject(id));
  }

  async function renameSubject() {
    if (!session || !subjectRename.trim() || subjectRename.trim() === session.memory_subject.display_name) return;
    await mutate(session.conversation.id, () =>
      updateAgentStudioSubject(session.memory_subject.id, {
        display_name: subjectRename.trim(),
        expected_version: session.memory_subject.version,
      }));
  }

  return { setSessionArchived, setDefinitionArchived, setSubjectArchived, renameSubject };
}
