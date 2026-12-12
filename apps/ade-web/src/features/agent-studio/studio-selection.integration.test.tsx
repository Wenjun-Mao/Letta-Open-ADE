// @vitest-environment jsdom
import { act } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import {
  activityPath, historyPath, renamePath, runPath, sessionPath, StudioHarness, TestEventSource, tick, unavailable,
} from "./studio-test-harness";

let studio: StudioHarness;
beforeEach(() => { studio = new StudioHarness(); });
afterEach(async () => { await studio.dispose(); });

function expectB() {
  studio.expectMessages("B");
  expect(studio.text(".studio-session-active")).toContain("Chat B");
  expect(studio.text(".studio-conversation-heading")).toContain("Person B");
  expect(studio.text("#message-B-assistant")).toContain("Provider requests: 4");
}

it.each(["rename", "archive"] as const)("keeps B's in-flight read when a late A %s updates the workspace lists", async (action) => {
  if (action === "archive") studio.api.transition("succeeded");
  await studio.mount();
  const mutation = action === "rename"
    ? studio.api.hold("PATCH", renamePath) : studio.api.hold("DELETE", sessionPath("A"));
  if (action === "rename") await studio.rename("Renamed person A");
  else await studio.click("Archive chat");
  const readB = studio.api.hold("GET", sessionPath("B"));
  await studio.select("B");
  expect(studio.api.calls("GET", sessionPath("B"))).toHaveLength(1);
  await act(async () => mutation.release());
  expect(studio.messageIds()).toEqual([]);
  await act(async () => readB.release());
  expectB();
  expect(studio.api.calls("GET", sessionPath("B"))).toHaveLength(1);
  expect(studio.api.calls("GET", sessionPath("A"))).toHaveLength(1);
  expect(studio.text(".studio-error")).toBe("");
  expect(studio.text(".studio-session-library")).toContain(action === "rename" ? "Renamed person A" : "Chat B");
  if (action === "archive") expect(studio.text(".studio-session-library")).not.toContain("Chat A");
});

it("keeps the new A generation's in-flight read when an earlier A rename completes", async () => {
  await studio.mount();
  const mutation = studio.api.hold("PATCH", renamePath);
  await studio.rename("Renamed person A");
  await studio.select("B");
  expectB();
  const active = studio.api.hold("GET", sessionPath("A"));
  await studio.select("A");
  await act(async () => mutation.release());
  expect(studio.messageIds()).toEqual([]);
  await act(async () => active.release());
  studio.expectMessages("A", false);
  expect(studio.text(".studio-conversation-heading")).toContain("Renamed person A");
  expect(studio.api.calls("GET", sessionPath("A"))).toHaveLength(2);
});

it("reads the returned-to chat even if A to B to A finishes within one render", async () => {
  await studio.mount();
  const readB = studio.api.hold("GET", sessionPath("B"));
  await act(async () => {
    const a = studio.selectButton("A");
    studio.selectButton("B").click();
    a.click();
  });
  studio.expectMessages("A", false);
  expect(studio.api.calls("GET", sessionPath("A"))).toHaveLength(2);
  expect(studio.api.calls("GET", sessionPath("B"))).toHaveLength(1);
  await act(async () => readB.release());
  studio.expectMessages("A", false);
  expect(studio.text(".studio-session-active")).toContain("Chat A");
});

it("preserves B's current error when a stale A workspace refresh or late action error finishes", async () => {
  await studio.mount();
  const mutation = studio.api.hold("PATCH", renamePath);
  await studio.rename("Renamed person A");
  studio.api.once("GET", sessionPath("B"), () => unavailable("B selected chat unavailable"));
  await studio.select("B");
  expect(studio.text(".studio-error")).toContain("B selected chat unavailable");
  await act(async () => mutation.release(unavailable("Late A rename failed")));
  expect(studio.text(".studio-error")).toContain("B selected chat unavailable");
  expect(studio.text(".studio-error")).not.toContain("Late A rename failed");
  expect(studio.messageIds()).toEqual([]);
});

it("leaves B intact when A's acknowledged Retry commits while B is selected", async () => {
  await studio.mount();
  const receipt = studio.api.hold("POST", `${runPath}/retry`);
  await studio.click("Retry saved message");
  await studio.select("B");
  expectB();
  studio.api.transition("succeeded");
  await act(async () => receipt.release());
  expectB();
  expect(studio.api.calls("GET", runPath)).toHaveLength(0);
  expect(TestEventSource.connections).toHaveLength(0);
  await studio.select("A");
  studio.expectMessages("A");
  expect(studio.text(".studio-conversation-heading")).toContain("succeeded");
});

it("reconciles an acknowledgement through the returned-to A generation without a second Retry POST", async () => {
  await studio.mount();
  studio.api.immediately = "succeeded";
  const release = studio.api.holdWrite("POST", `${runPath}/retry`);
  await studio.click("Retry saved message");
  await studio.select("B");
  expectB();
  await studio.select("A");
  studio.expectMessages("A", false);
  expect(studio.button("Retry saved message")).toBeUndefined();
  await act(async () => release());
  studio.expectMessages("A");
  expect(studio.text(".studio-conversation-heading")).toContain("succeeded");
  expect(studio.text("#message-A-assistant")).toContain("Provider requests: 2");
  expect(studio.api.calls("POST", `${runPath}/retry`)).toHaveLength(1);
});

it("leaves B's messages, activity and errors intact when A's terminal readback arrives late", async () => {
  await studio.mount();
  await studio.click("Retry saved message");
  const readA = studio.api.hold("GET", `${sessionPath("A")}/state`);
  await act(async () => TestEventSource.connections[0].emit(studio.api.transition("succeeded")));
  await studio.select("B");
  expectB();
  await act(async () => readA.release(unavailable("A terminal transcript unavailable")));
  expectB();
  expect(studio.text(".studio-stream-warning")).toBe("");
  expect(studio.text(".studio-error")).toBe("");
  expect(studio.api.calls("POST", `${runPath}/retry`)).toHaveLength(1);
});

it("ignores an old poll that completes after A to B to A with the same saved run", async () => {
  await studio.mount();
  await studio.click("Retry saved message");
  const poll = studio.api.hold("GET", runPath);
  await tick();
  await studio.select("B");
  expectB();
  studio.api.transition("succeeded");
  await studio.select("A");
  studio.expectMessages("A");
  await act(async () => poll.release());
  studio.expectMessages("A");
  expect(studio.text(".studio-conversation-heading")).toContain("succeeded");
  expect(studio.text(".studio-error")).toBe("");
  expect(TestEventSource.connections).toHaveLength(1);
  expect(TestEventSource.connections[0].closed).toBe(true);
});

it.each([
  [activityPath("B"), "Turn activity unavailable"],
  [historyPath("B"), "Run history unavailable"],
] as const)("loads B's transcript on the first selection when %s returns 503", async (path, warning) => {
  await studio.mount();
  studio.api.once("GET", path, () => unavailable("Ancillary evidence unavailable"));
  await studio.select("B");
  studio.expectMessages("B");
  expect(studio.text(".studio-session-active")).toContain("Chat B");
  expect(studio.text(".agent-studio-root")).toContain(warning);
  expect(studio.text(".agent-studio-root")).not.toContain("No runs yet.");
  expect(studio.text(".studio-conversation-card")).not.toContain("Saved question from A");
  await studio.click("Refresh chat");
  expectB();
  expect(studio.text(".agent-studio-root")).not.toContain(warning);
});

it("keeps loaded older pages while Retry refreshes the latest transcript", async () => {
  studio.api.transcriptWindow = 2;
  studio.api.messages.A.unshift(
    { id: "really-old-A", role: "user", sequence: 0, content: "A's oldest message", run_id: null, created_at: "" },
    { id: "older-A", role: "assistant", sequence: 1, content: "A's earlier reply", run_id: null, created_at: "" },
  );
  await studio.mount();
  await studio.click("Load older messages");
  expect(studio.messageIds()).toEqual(["message-really-old-A", "message-older-A", "message-A-user"]);
  studio.api.immediately = "succeeded";
  await studio.click("Retry saved message");
  expect(studio.messageIds()).toEqual(["message-really-old-A", "message-older-A", "message-A-user", "message-A-assistant"]);
  expect(studio.text("#message-A-assistant")).toContain("Committed reply in A");
});

it("returns from the cited history to the newly committed reply after Retry succeeds", async () => {
  const cited = { id: "A-citation", role: "user" as const, sequence: 1, content: "Original citation", run_id: null, created_at: "" };
  studio.api.messages.A.unshift(cited);
  studio.api.addDelivery(cited);
  const scrollIntoView = vi.fn();
  Object.defineProperty(Element.prototype, "scrollIntoView", { configurable: true, value: scrollIntoView });
  try {
    await studio.mount();
    await studio.click("Open saved message");
    await tick(32);
    expect(studio.messageIds()).toEqual(["message-A-citation"]);
    expect(studio.container.querySelector(".studio-message-cited")?.id).toBe("message-A-citation");
    expect(scrollIntoView).toHaveBeenCalledTimes(1);
    studio.api.immediately = "succeeded";
    await studio.click("Retry saved message");
    expect(studio.messageIds()).toEqual(["message-A-citation", "message-A-user", "message-A-assistant"]);
    expect(studio.container.querySelector(".studio-message-cited")).toBeNull();
    expect(studio.button("Return to latest messages")).toBeUndefined();
    expect(studio.api.requests.filter((request) => request.method !== "GET").map(({ path }) => path))
      .toEqual([`${runPath}/retry`]);
  } finally {
    Reflect.deleteProperty(Element.prototype, "scrollIntoView");
  }
});

it("preserves evidence deliberately opened after Retry began until Return to latest is clicked", async () => {
  studio.api.addDelivery(studio.api.messages.A[0]);
  await studio.mount();
  await studio.click("Retry saved message");
  await studio.click("Open saved message");
  await act(async () => TestEventSource.connections[0].emit(studio.api.transition("succeeded")));
  studio.expectMessages("A", false);
  expect(studio.container.querySelector(".studio-message-cited")?.id).toBe("message-A-user");
  await studio.click("Return to latest messages");
  studio.expectMessages("A");
  expect(studio.container.querySelector(".studio-message-cited")).toBeNull();
});
