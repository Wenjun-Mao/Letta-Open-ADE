import { act, useSyncExternalStore } from "react";
import { createRoot, type Root } from "react-dom/client";
import { expect, vi } from "vitest";

import { AgentStudioView } from "./agent-studio-view";
import type {
  AgentStudioOptions, AgentStudioSession, ConversationState, MemoryDelivery, Message, Run, RunEvent, TurnActivity,
} from "./types";
import { useAgentStudio } from "./use-agent-studio";

const navigation = vi.hoisted(() => {
  let query = "conversation=A";
  const listeners = new Set<() => void>();
  return {
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    snapshot: () => query,
    router: {
      replace(url: string) {
        query = url.split("?")[1] || "";
        listeners.forEach((listener) => listener());
      },
    },
  };
});

vi.mock("next/navigation", () => ({
  usePathname: () => "/agent-studio",
  useRouter: () => navigation.router,
  useSearchParams: () => new URLSearchParams(useSyncExternalStore(navigation.subscribe, navigation.snapshot)),
}));

const timestamp = "2026-12-11T13:00:00Z";
const options: AgentStudioOptions = {
  runtime: "ade_native", default_bundle_key: "bundle", default_timeout_seconds: 180,
  default_retry_count: 0, max_retry_count: 5, bundles: [{
    key: "bundle", name: "Bundle", model_key: "model", compaction_model_key: "compaction",
    prompt_key: "prompt", persona_key: "persona", tool_names: [], memory_policy_version: "v1",
    qualification_state: "qualified", deployments: [],
  }],
};

function run(chat: string, status: Run["status"], attempt: number): Run {
  return {
    id: `run-${chat}`, conversation_id: chat, status, attempt_count: attempt,
    qualification_state: "qualified", timeout_seconds: 180, retry_count: 0,
    cancellation_requested_at: null, error_code: status === "paused" ? "memory_recall_failed" : null,
    error_message: status === "paused" ? "Recall is unavailable." : null,
    paused_at: status === "paused" ? timestamp : null, created_at: timestamp, started_at: null, finished_at: null,
  };
}

function session(chat: string, latest: Run): AgentStudioSession {
  return {
    session_id: chat, idempotent_replay: false, latest_run: latest,
    agent_definition: {
      id: "character-v1", agent_definition_id: "character", definition_key: "native",
      name: "Companion", version: 1, prompt_key: "prompt", prompt_sha256: "p", persona_key: "persona",
      persona_sha256: "c", tool_names: [], memory_policy_version: "v1", qualification_state: "qualified",
      deployments: [], archived_at: null, created_at: timestamp,
    },
    memory_subject: {
      id: `subject-${chat}`, display_name: `Person ${chat}`, external_key: chat, version: 1,
      archived_at: null, created_at: timestamp, updated_at: null,
    },
    conversation: {
      id: chat, title: `Chat ${chat}`, agent_definition_id: "character-v1", memory_subject_id: `subject-${chat}`,
      purpose: "agent_studio", version: 1, archived_at: null, created_at: timestamp,
    },
  };
}

function message(chat: string, role: Message["role"]): Message {
  return {
    id: `${chat}-${role}`, run_id: `run-${chat}`, sequence: role === "user" ? 2 : 3, role,
    content: role === "user" ? `Saved question from ${chat}` : `Committed reply in ${chat}`, created_at: timestamp,
  };
}

function activity(current: Run): TurnActivity {
  return {
    run_id: current.id, status: current.status,
    provider: { generation: current.status === "succeeded" ? current.attempt_count : 0, compaction: 0, other: 0 },
    provider_complete: true, provider_observed: true, tools: [], tools_complete: true,
    context: { current_chat: true, automatic_memory_ids: [], tool_memory_ids: [] },
  };
}

export class TestEventSource extends EventTarget {
  static connections: TestEventSource[] = [];
  readonly url: string;
  closed = false;
  disconnected = false;
  onerror: (() => void) | null = null;

  constructor(url: string) {
    super();
    this.url = url;
    TestEventSource.connections.push(this);
  }

  close() { this.closed = true; }

  emit(event: RunEvent) {
    if (!this.closed && !this.disconnected) this.dispatchEvent(new MessageEvent(event.type, {
      data: JSON.stringify(event), lastEventId: String(event.sequence),
    }));
  }

  disconnect() {
    if (this.closed) return;
    this.disconnected = true;
    this.onerror?.();
  }
}

export const runPath = "/api/v3/runs/run-A";
export const sessionPath = (chat: string) => `/api/v3/agent-studio/sessions/${chat}`;
export const activityPath = (chat: string) => `/api/v3/conversations/${chat}/activity`;
export const historyPath = (chat: string) => `/api/v3/conversations/${chat}/runs`;
export const renamePath = "/api/v3/agent-studio/subjects/subject-A";
export const unavailable = (detail: string) => Response.json({ detail }, { status: 503 });
type RequestRecord = { method: string; path: string; body: unknown; signal?: AbortSignal | null };

export class StudioApi {
  readonly requests: RequestRecord[] = [];
  readonly unhandled: string[] = [];
  readonly sessions = { A: session("A", run("A", "paused", 1)), B: session("B", run("B", "succeeded", 4)) };
  readonly messages = { A: [message("A", "user")], B: [message("B", "user"), message("B", "assistant")] };
  readonly events: RunEvent[] = [];
  readonly deliveries: MemoryDelivery[] = [];
  readonly receipts = new Map<string, number>();
  private readonly overrides = new Map<string, Array<(response: Response) => Response | Promise<Response>>>();
  private readonly pendingWrites = new Map<string, Promise<void>>();
  immediately?: Run["status"];
  dropAcknowledgement = false;
  transcriptWindow = 120;

  constructor() {
    this.addEvent("run.accepted", null);
    this.addEvent("message.committed", null, { message_id: "A-user", role: "user" });
    this.oldPause = this.addEvent("run.paused", 1);
  }

  readonly oldPause: RunEvent;

  addDelivery(entry: Message) {
    this.deliveries.push({
      operation_id: "delivery-1", document_id: "document-1", relationship_sequence: 1, role: entry.role,
      message_id: entry.id, conversation_id: "A", message_sequence: entry.sequence,
      status: "failed", attempt_count: 1, check_count: 1, retry_requested: false, last_error_code: "retention_failed",
      native_status: "failed", native_progress: {}, accepted_at: timestamp, retained_at: null, last_checked_at: timestamp,
      created_at: timestamp, updated_at: timestamp, queue_age_seconds: 3, blocked_by_operation_id: null,
    });
  }

  seedEventHistory(count: number) {
    for (let i = 0; i < count; i += 1) this.addEvent("context.built", 1);
  }

  once(method: string, path: string, override: (response: Response) => Response | Promise<Response>) {
    const key = `${method} ${path}`;
    const queue = this.overrides.get(key) ?? [];
    queue.push(override);
    this.overrides.set(key, queue);
  }

  hold(method: string, path: string) {
    let complete!: (value: Response) => void;
    let saved!: Response;
    const promise = new Promise<Response>((resolve) => { complete = resolve; });
    this.once(method, path, (response) => { saved = response; return promise; });
    return { release: (response = saved) => complete(response) };
  }

  holdWrite(method: string, path: string) {
    let release!: () => void;
    this.pendingWrites.set(`${method} ${path}`, new Promise<void>((resume) => { release = resume; }));
    return release;
  }

  calls(method: string, path: string) {
    return this.requests.filter((request) => request.method === method && request.path === path);
  }

  private addEvent(type: string, attempt: number | null, payload = {}): RunEvent {
    const sequence = this.events.length + 1;
    const event: RunEvent = {
      id: `event-${sequence}`, run_id: "run-A", sequence, schema_version: 1, type, attempt, payload,
      occurred_at: timestamp, correlation_id: "run-A", causation_id: null, visibility: "operator",
    };
    this.events.push(event);
    return event;
  }

  transition(status: Run["status"], attempt = 2) {
    this.sessions.A.latest_run = run("A", status, attempt);
    if (status === "succeeded") {
      this.messages.A.push(message("A", "assistant"));
      this.addEvent("message.committed", attempt, { message_id: "A-assistant", role: "assistant" });
    }
    const type = { running: "attempt.started", paused: "run.paused", succeeded: "run.completed",
      failed: "run.failed", cancelled: "run.cancelled", pending: "run.retry_requested" }[status];
    return this.addEvent(type, status === "pending" ? null : attempt);
  }

  private reply(url: URL, method: string, body: unknown): Response {
    const path = url.pathname;
    const json = (value: unknown) => Response.json(value);
    const list = (items: unknown[]) => json({ items, total: items.length });
    const studio = "/api/v3/agent-studio";
    if (method === "GET") {
      if (path.startsWith("/api/v2/prompt-center/")) return list([]);
      if (path === `${studio}/options`) return json(options);
      if (path === `${studio}/sessions`) return list(Object.values(this.sessions).filter(
        (item) => !item.conversation.archived_at || url.searchParams.has("include_archived")));
      if (path === `${studio}/definitions`) return list([this.sessions.A.agent_definition]);
      if (path === `${studio}/subjects`) return list(Object.values(this.sessions).map((item) => item.memory_subject));
      for (const chat of ["A", "B"] as const) {
        const current = this.sessions[chat];
        if (path === sessionPath(chat)) return json(current);
        if (path === `${sessionPath(chat)}/state`) {
          const before = Number(url.searchParams.get("before_sequence")) || Infinity;
          const all = this.messages[chat].filter((entry) => entry.sequence < before);
          const messages = all.slice(-this.transcriptWindow);
          const truncated = all.length > messages.length;
          const state: ConversationState = {
            ...current.conversation, messages, message_total: this.messages[chat].length, messages_truncated: truncated,
            next_before_sequence: truncated ? messages[0].sequence : null, summary: null,
          };
          return json(state);
        }
        if (path === activityPath(chat)) return list([activity(current.latest_run!)]);
        if (path === historyPath(chat)) return list([current.latest_run]);
        if (path.startsWith(`/api/v3/memory/subjects/subject-${chat}/characters/character/`)) {
          const items = chat === "A" && path.endsWith("/deliveries") ? this.deliveries : [];
          return json({ relationship: { subject_id: `subject-${chat}`, character_root_id: "character", state: "ready" },
            items, total: items.length, counts: items.length ? { failed: items.length } : {}, offset: 0, limit: 100 });
        }
      }
      if (path === runPath) return json(this.sessions.A.latest_run);
      if (path === `${runPath}/event-log`) {
        const after = Number(url.searchParams.get("after_sequence")) || 0;
        const limit = Number(url.searchParams.get("limit")) || 200;
        return json({ total: this.events.length, items: this.events.slice(after, after + limit) });
      }
      if (path === "/api/v3/runs/run-B/event-log") return list([]);
    }
    if (method === "POST" && path === `${runPath}/retry`) {
      const { idempotency_key: key, expected_attempt_count: attempt } =
        body as { idempotency_key: string; expected_attempt_count: number };
      const replay = this.receipts.has(key);
      if (replay && this.receipts.get(key) !== attempt) return unavailable("Retry receipt mismatch");
      if (!replay) {
        expect(this.sessions.A.latest_run).toMatchObject({ status: "paused", attempt_count: attempt });
        this.receipts.set(key, attempt);
        this.transition("pending", attempt);
        if (this.immediately) this.transition(this.immediately, attempt + 1);
      }
      return Response.json({
        run_id: "run-A", status: this.sessions.A.latest_run?.status,
        events_url: `${runPath}/events`, idempotent_replay: replay,
      }, { status: 202 });
    }
    if (method === "POST" && path === `${runPath}/cancel`) {
      const current = this.sessions.A.latest_run!;
      if (current.status === "running") this.addEvent("run.cancel_requested", null);
      else this.transition("cancelled", current.attempt_count);
      return json(this.sessions.A.latest_run);
    }
    if (method === "PATCH" && path === renamePath) {
      const { display_name } = body as { display_name: string };
      this.sessions.A.memory_subject.display_name = display_name;
      this.sessions.A.memory_subject.version += 1;
      return json(this.sessions.A.memory_subject);
    }
    if (method === "DELETE" && path === sessionPath("A")) {
      this.sessions.A.conversation.archived_at = timestamp;
      return json(this.sessions.A);
    }
    this.unhandled.push(`${method} ${path}`);
    return Response.json({ detail: "Unexpected synthetic endpoint" }, { status: 500 });
  }

  readonly fetch = async (input: string, init?: RequestInit) => {
    const url = new URL(input, "http://studio.test");
    const method = init?.method ?? "GET";
    const body: unknown = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    const path = url.pathname;
    this.requests.push({ method, path, body, signal: init?.signal });
    const writeKey = `${method} ${path}`;
    const pending = this.pendingWrites.get(writeKey);
    if (pending) {
      this.pendingWrites.delete(writeKey);
      await pending;
    }
    const response = this.reply(url, method, body);
    if (this.dropAcknowledgement && method === "POST" && path === `${runPath}/retry`) {
      this.dropAcknowledgement = false;
      throw new Error("acknowledgement lost");
    }
    return this.overrides.get(`${method} ${path}`)?.shift()?.(response) ?? response;
  };
}

function Studio() {
  const controller = useAgentStudio();
  return <AgentStudioView controller={controller} t={(english) => english} />;
}

export class StudioHarness {
  readonly api = new StudioApi();
  readonly container = document.createElement("div");
  private root: Root | null = null;

  constructor() {
    navigation.router.replace("?conversation=A");
    TestEventSource.connections = [];
    vi.useFakeTimers();
    vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
    vi.stubGlobal("EventSource", TestEventSource);
    vi.stubGlobal("fetch", this.api.fetch);
    document.body.append(this.container);
  }

  async mount() {
    this.root = createRoot(this.container);
    await act(async () => this.root!.render(<Studio />));
  }

  async unmount() {
    if (this.root) await act(async () => this.root?.unmount());
    this.root = null;
  }

  async dispose() {
    await this.unmount();
    this.container.remove();
    vi.useRealTimers();
    vi.unstubAllGlobals();
    expect(this.api.unhandled).toEqual([]);
  }

  button(text: string) {
    return [...this.container.querySelectorAll("button")].find((button) => button.textContent?.trim() === text);
  }

  async click(text: string) {
    const button = this.button(text);
    expect(button?.disabled, text).toBe(false);
    await act(async () => button!.click());
  }

  async select(chat: "A" | "B") {
    await act(async () => this.selectButton(chat).click());
  }

  selectButton(chat: "A" | "B") {
    const button = [...this.container.querySelectorAll<HTMLButtonElement>(".studio-session")]
      .find((entry) => entry.querySelector("strong")?.textContent === `Chat ${chat}`);
    expect(button).toBeDefined();
    return button!;
  }

  async rename(name: string) {
    const input = this.container.querySelector<HTMLInputElement>("#studio-rename-person")!;
    const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    await act(async () => {
      setValue.call(input, name);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    });
    await this.click("Rename");
  }

  text(selector = "*") { return this.container.querySelector(selector)?.textContent ?? ""; }

  messageIds() { return [...this.container.querySelectorAll(".studio-message")].map((entry) => entry.id); }

  eventLabels() {
    return [...this.container.querySelectorAll(".studio-event-list details > summary > span:first-child")]
      .map((entry) => entry.textContent);
  }

  expectMessages(chat: "A" | "B", withReply = true) {
    expect(this.messageIds()).toEqual([`message-${chat}-user`, ...(withReply ? [`message-${chat}-assistant`] : [])]);
    expect(this.text(".studio-message-list")).toContain(`Saved question from ${chat}`);
    if (withReply) expect(this.text(".studio-message-list")).toContain(`Committed reply in ${chat}`);
  }
}

export async function tick(ms = 1500) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}
