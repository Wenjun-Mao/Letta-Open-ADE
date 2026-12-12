// @vitest-environment jsdom
import { act } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { activityPath, runPath, sessionPath, StudioHarness, TestEventSource, tick, unavailable } from "./studio-test-harness";

let studio: StudioHarness;
beforeEach(() => { studio = new StudioHarness(); });
afterEach(async () => { await studio.dispose(); });

const retryPath = `${runPath}/retry`;

function expectSavedReply() {
  studio.expectMessages("A");
  expect(studio.text(".studio-conversation-heading")).toContain("succeeded");
  const evidence = studio.container.querySelector<HTMLDetailsElement>(".studio-run-evidence")!;
  if (!evidence.open) evidence.querySelector("summary")!.click();
  expect(evidence.open).toBe(true);
  expect(studio.text(".studio-run-row-active")).toContain("succeeded");
  expect(studio.text("#message-A-assistant")).toContain("Provider requests: 2");
  expect(studio.eventLabels()).toEqual(studio.api.events.map(({ sequence, type }) => `#${sequence} ${type}`));
  expect(studio.text(".studio-event-list")).toContain("run.paused");
  expect(studio.text(".studio-event-list")).toContain("run.retry_requested");
  expect(studio.text(".studio-event-list")).toContain("run.completed");
  expect(studio.text(".studio-conversation-card")).not.toContain("Recall is unavailable.");
  expect(studio.text(".studio-stream-warning")).toBe("");
  expect(studio.text(".studio-error")).toBe("");
  expect(studio.button("Retry saved message")).toBeUndefined();
  expect(studio.button("Cancel")).toBeUndefined();
  expect(studio.button("Start chat")?.disabled).toBe(false);
}

function expectOneRetry(receipts = 1) {
  expect(studio.api.requests.filter((request) => request.method !== "GET")).toEqual(
    studio.api.calls("POST", retryPath),
  );
  expect(studio.api.receipts.size).toBe(receipts);
  expect(studio.api.messages.A.map((entry) => [entry.id, entry.run_id])).toEqual([
    ["A-user", "run-A"], ["A-assistant", "run-A"],
  ]);
}

it("keeps the live stream on the same run through a replayed pause and displays the one committed reply", async () => {
  await studio.mount();
  studio.expectMessages("A", false);
  await studio.click("Retry saved message");
  const [stream] = TestEventSource.connections;
  expect(stream?.url).toBe(`${runPath}/events`);
  await act(async () => {
    studio.api.events.slice().forEach((event) => stream.emit(event));
    stream.emit(studio.api.transition("running"));
  });
  expect(stream.closed).toBe(false);
  expect(TestEventSource.connections).toHaveLength(1);
  expect(studio.button("Retry saved message")).toBeUndefined();
  await act(async () => stream.emit(studio.api.transition("succeeded")));
  expectSavedReply();
  expectOneRetry();
  expect(studio.api.calls("POST", retryPath)).toHaveLength(1);
  expect(stream.closed).toBe(true);
  const observed = studio.api.calls("GET", runPath).length;
  await tick(6000);
  expect(studio.api.calls("GET", runPath)).toHaveLength(observed);
  expect(TestEventSource.connections).toHaveLength(1);
  await studio.unmount();
  await studio.mount();
  expectSavedReply();
});

it("shows an immediate success and its retained evidence without another click", async () => {
  studio.api.immediately = "succeeded";
  await studio.mount();
  await studio.click("Retry saved message");
  expectSavedReply();
  expectOneRetry();
  expect(studio.api.calls("POST", retryPath)).toHaveLength(1);
  expect(TestEventSource.connections.every((connection) => connection.closed)).toBe(true);
});

it("owns recovery from the acknowledgement when the very first run GET fails", async () => {
  await studio.mount();
  studio.api.once("GET", runPath, () => unavailable("First run read unavailable"));
  await studio.click("Retry saved message");
  expect(studio.api.calls("GET", runPath)).toHaveLength(1);
  expect(studio.text(".studio-conversation-card")).toMatch(/checking|unavailable/i);
  expect(studio.button("Retry saved message")).toBeUndefined();
  studio.api.transition("succeeded");
  await tick();
  expectSavedReply();
  expectOneRetry();
  expect(studio.api.calls("POST", retryPath)).toHaveLength(1);
});

it.each([
  [runPath, "Run status read timed out."],
  [`${sessionPath("A")}/state`, "Saved chat readback timed out."],
] as const)("times out a hanging %s read, resumes polling and ignores a late old response", async (path, warning) => {
  await studio.mount();
  const read = studio.api.hold("GET", path);
  if (path !== runPath) studio.api.immediately = "succeeded";
  await studio.click("Retry saved message");
  const pending = studio.api.calls("GET", path).at(-1);
  expect(pending?.signal?.aborted).toBe(false);
  if (path === runPath) studio.api.transition("succeeded");
  await tick(6000);
  expect(pending?.signal?.aborted).toBe(true);
  expect(studio.text(".studio-stream-warning")).toContain(warning);
  expect(studio.button("Retry saved message")).toBeUndefined();
  await tick(1500);
  expectSavedReply();
  await act(async () => read.release(unavailable("Old response arrived late")));
  expectSavedReply();
  expectOneRetry();
});

it("recovers from SSE loss and a later status read failure using the existing poller", async () => {
  await studio.mount();
  await studio.click("Retry saved message");
  const [stream] = TestEventSource.connections;
  await act(async () => stream.disconnect());
  studio.api.once("GET", runPath, () => unavailable("Later run read unavailable"));
  await tick();
  expect(studio.text(".studio-stream-warning")).toContain("Later run read unavailable");
  studio.api.transition("succeeded");
  await tick();
  expectSavedReply();
  expectOneRetry();
  expect(TestEventSource.connections).toEqual([stream]);
  expect(stream.closed).toBe(true);
});

it("waits through a stale paused status and serializes a slow poll with the terminal SSE hint", async () => {
  await studio.mount();
  const stalePause = studio.api.sessions.A.latest_run;
  studio.api.once("GET", runPath, () => Response.json(stalePause));
  await studio.click("Retry saved message");
  expect(studio.text(".studio-conversation-heading")).toContain("Checking saved reply");
  expect(studio.button("Retry saved message")).toBeUndefined();
  const [stream] = TestEventSource.connections;
  const slow = studio.api.hold("GET", runPath);
  await tick(); // This request sees pending with attempt one's count.
  await act(async () => stream.emit(studio.api.transition("succeeded")));
  await tick(4500);
  expect(studio.api.calls("GET", runPath)).toHaveLength(2);
  expect(stream.closed).toBe(false);
  await act(async () => slow.release());
  expect(studio.api.calls("GET", runPath)).toHaveLength(3);
  expectSavedReply();
  expectOneRetry();
  expect(stream.closed).toBe(true);
});

it("replays one receipt when the first acknowledgement was lost", async () => {
  studio.api.dropAcknowledgement = true;
  await studio.mount();
  await studio.click("Retry saved message");
  expect(studio.text(".studio-error")).toContain("acknowledgement lost");
  studio.api.transition("succeeded");
  await studio.click("Retry saved message");
  expectSavedReply();
  expectOneRetry();
  const calls = studio.api.calls("POST", retryPath);
  expect(calls).toHaveLength(2);
  expect(calls[1].body).toEqual(calls[0].body);
  expect(calls[0].body).toMatchObject({ expected_attempt_count: 1 });
});

it("retries a failed transcript readback automatically and keeps the saved input visible while checking", async () => {
  await studio.mount();
  await studio.click("Retry saved message");
  const [stream] = TestEventSource.connections;
  studio.api.once("GET", `${sessionPath("A")}/state`, () => unavailable("Transcript read unavailable"));
  await act(async () => stream.emit(studio.api.transition("succeeded")));
  studio.expectMessages("A", false);
  expect(studio.text(".studio-conversation-card")).toContain("Transcript read unavailable");
  expect(studio.button("Retry saved message")).toBeUndefined();
  await tick();
  expectSavedReply();
  expectOneRetry();
  expect(stream.closed).toBe(true);
});

it("shows the committed reply before delayed diagnostics and offers a read-only recovery for unavailable evidence", async () => {
  studio.api.addDelivery(studio.api.messages.A[0]);
  await studio.mount();
  await studio.click("Retry saved message");
  const [stream] = TestEventSource.connections;
  const log = studio.api.hold("GET", `${runPath}/event-log`);
  const activity = studio.api.hold("GET", activityPath("A"));
  await act(async () => stream.emit(studio.api.transition("succeeded")));
  studio.expectMessages("A");
  expect(studio.text(".studio-conversation-heading")).toContain("succeeded");
  expect(studio.button("Retry saved message")).toBeUndefined();
  expect(studio.button("Retry delivery")).toBeDefined();
  expect(studio.text(".studio-relationship-memory")).toContain("Retention completed: not confirmed");
  expect(studio.button("Start chat")?.disabled).toBe(false);
  expect(stream.closed).toBe(true);
  await act(async () => log.release(unavailable("Event history read unavailable")));
  expect(studio.text(".studio-conversation")).toContain("Run event history unavailable");
  await studio.click("Refresh chat");
  await act(async () => activity.release(unavailable("Old activity read unavailable")));
  expectSavedReply();
  expect(studio.text(".studio-conversation")).not.toContain("unavailable");
  expect(studio.button("Refresh chat")).toBeUndefined();
  expectOneRetry();
  expect(studio.api.calls("POST", retryPath)).toHaveLength(1);
});

it("lets slower evidence finish across repeated transcript failures without starting duplicate reads", async () => {
  await studio.mount();
  await studio.click("Retry saved message");
  const [stream] = TestEventSource.connections;
  const activity = studio.api.hold("GET", activityPath("A"));
  const log = studio.api.hold("GET", `${runPath}/event-log`);
  const activityReads = studio.api.calls("GET", activityPath("A")).length;
  const logReads = studio.api.calls("GET", `${runPath}/event-log`).length;
  for (let i = 0; i < 3; i += 1) {
    studio.api.once("GET", `${sessionPath("A")}/state`, () => unavailable("Transcript temporarily unavailable"));
  }
  await act(async () => stream.emit(studio.api.transition("succeeded")));
  await tick(3000);
  studio.expectMessages("A", false);
  expect(studio.api.calls("GET", activityPath("A"))).toHaveLength(activityReads + 1);
  expect(studio.api.calls("GET", `${runPath}/event-log`)).toHaveLength(logReads + 1);
  await act(async () => { activity.release(); log.release(); });
  expect(studio.text("#message-A-user")).toContain("Provider requests: 2");
  expect(studio.text(".studio-event-list")).toContain("run.completed");
  await tick();
  expectSavedReply();
  expectOneRetry();
});

it("reads all retained events across pages on polling-only recovery and on remount", async () => {
  studio.api.seedEventHistory(203);
  await studio.mount();
  await studio.click("Retry saved message");
  const [stream] = TestEventSource.connections;
  await act(async () => stream.disconnect());
  studio.api.transition("succeeded");
  await tick();
  expectSavedReply();
  expectOneRetry();
  await studio.unmount();
  await studio.mount();
  expectSavedReply();
});

it("lets the new attempt pause again and accepts a fresh Retry key for that attempt", async () => {
  await studio.mount();
  await studio.click("Retry saved message");
  const [stream] = TestEventSource.connections;
  await act(async () => stream.emit(studio.api.transition("paused")));
  studio.expectMessages("A", false);
  expect(studio.text(".studio-conversation-heading")).toContain("paused");
  expect(studio.button("Retry saved message")?.disabled).toBe(false);
  expect(stream.closed).toBe(true);
  studio.api.immediately = "succeeded";
  await studio.click("Retry saved message");
  studio.expectMessages("A");
  expect(studio.text(".studio-conversation-heading")).toContain("succeeded");
  expectOneRetry(2);
  const calls = studio.api.calls("POST", retryPath);
  expect(calls.map(({ body }) => body)).toEqual([
    { expected_attempt_count: 1, idempotency_key: expect.any(String) },
    { expected_attempt_count: 2, idempotency_key: expect.any(String) },
  ]);
  expect(studio.api.events.filter((event) => event.type === "run.paused").map((event) => event.attempt)).toEqual([1, 2]);
});

it.each(["failed", "cancelled"] as const)("settles a genuine %s run without inventing a reply", async (status) => {
  await studio.mount();
  await studio.click("Retry saved message");
  const [stream] = TestEventSource.connections;
  await act(async () => stream.emit(studio.api.transition(status)));
  studio.expectMessages("A", false);
  expect(studio.text(".studio-conversation-heading")).toContain(status);
  expect(studio.text(".studio-run-row-active")).toContain(status);
  expect(studio.text(".studio-event-list")).toContain(`run.${status}`);
  expect(studio.button("Cancel")).toBeUndefined();
  expect(studio.button("Retry saved message")).toBeUndefined();
  expect(stream.closed).toBe(true);
  expect(studio.api.calls("POST", retryPath)).toHaveLength(1);
  const observed = studio.api.calls("GET", runPath).length;
  await tick(4500);
  expect(studio.api.calls("GET", runPath)).toHaveLength(observed);
});

it("cancels an acknowledged Retry via the real Cancel control without creating a turn", async () => {
  await studio.mount();
  await studio.click("Retry saved message");
  const [stream] = TestEventSource.connections;
  await studio.click("Cancel");
  studio.expectMessages("A", false);
  expect(studio.text(".studio-conversation-heading")).toContain("cancelled");
  expect(studio.text(".studio-event-list")).toContain("run.cancelled");
  expect(studio.button("Cancel")).toBeUndefined();
  expect(studio.button("Retry saved message")).toBeUndefined();
  expect(stream.closed).toBe(true);
  expect(studio.api.requests.filter((request) => request.method !== "GET").map(({ path }) => path))
    .toEqual([retryPath, `${runPath}/cancel`]);
});

it("ignores a delayed running cancellation receipt after polling has settled as cancelled", async () => {
  await studio.mount();
  await studio.click("Retry saved message");
  const [stream] = TestEventSource.connections;
  await act(async () => stream.emit(studio.api.transition("running")));
  const cancel = studio.api.hold("POST", `${runPath}/cancel`);
  await studio.click("Cancel");
  studio.api.transition("cancelled");
  await tick();
  expect(studio.text(".studio-conversation-heading")).toContain("cancelled");
  await act(async () => cancel.release());
  expect(studio.text(".studio-conversation-heading")).toContain("cancelled");
  expect(studio.button("Cancel")).toBeUndefined();
  studio.expectMessages("A", false);
  expect(studio.api.calls("POST", `${runPath}/cancel`)).toHaveLength(1);
  expect(stream.closed).toBe(true);
});

it("disposes an unsettled monitor when unmounted during a read", async () => {
  await studio.mount();
  const pending = studio.api.hold("GET", runPath);
  const retry = studio.click("Retry saved message");
  await retry;
  const read = studio.api.calls("GET", runPath).at(-1);
  await studio.unmount();
  expect(read?.signal?.aborted).toBe(true);
  const [stream] = TestEventSource.connections;
  expect(stream?.closed).toBe(true);
  expect(vi.getTimerCount()).toBe(0);
  const count = studio.api.requests.length;
  await act(async () => pending.release());
  await tick(6000);
  expect(studio.api.requests).toHaveLength(count);
  expect(TestEventSource.connections).toEqual([stream]);
});
