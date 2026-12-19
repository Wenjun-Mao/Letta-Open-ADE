import { createHash } from "node:crypto";
import { appendFileSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";

export const uuid = (value) => typeof value === "string" &&
  /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(value);
export const turns = (id) => `/api/v3/conversations/${id}/turns`;
export const runs = (id) => `/api/v3/runs/${id}`;
export const sessions = "/api/v3/agent-studio/sessions";
export const digest = (value) => createHash("sha256").update(value).digest("hex");

export class Failure extends Error {}
export function check(value, label) {
  if (!value) throw new Failure(label);
}

let cancelled = false;
export function watchSignals() {
  for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => { cancelled = true; });
}
export async function until(label, probe, ms = 15_000) {
  const deadline = performance.now() + ms;
  do {
    check(!cancelled, "interrupted");
    const result = await probe();
    if (result) return result;
    await delay(75);
  } while (performance.now() < deadline);
  throw new Failure(label);
}

const token = (value) => typeof value === "string" && /^[\w.-]{1,100}$/.test(value) ? value : null;
export function eventFields(event) {
  const p = event.payload ?? {};
  return {
    id: uuid(event.id) ? event.id : null, run_id: uuid(event.run_id) ? event.run_id : null,
    sequence: event.sequence, type: token(event.type), attempt: event.attempt,
    role: token(p.role), message_id: uuid(p.message_id) ? p.message_id : null,
    operation_id: token(p.operation_id), expected_attempt_count: p.expected_attempt_count,
    error_code: token(p.error_code),
    automatic_banks: p.memory_lookups?.filter((x) => x.phase === "automatic").map((x) => token(x.bank_id)),
  };
}

export function evidence(dir, source_revision, activation_id) {
  const entries = [], manifest = { source_revision, activation_id, runs: [] };
  const inventory = join(dir, "browser-runs.json");
  function save() {
    writeFileSync(`${inventory}.tmp`, `${JSON.stringify(manifest, null, 2)}\n`, { mode: 0o600 });
    renameSync(`${inventory}.tmp`, inventory);
  }
  save();
  return {
    entries, dir,
    add(run_id, conversation_id) {
      check(uuid(run_id) && uuid(conversation_id), "invalid run identity");
      const prior = manifest.runs.find((row) => row.run_id === run_id);
      check(!prior || prior.conversation_id === conversation_id, "inconsistent run identity");
      if (!prior) {
        manifest.runs.push({ run_id, conversation_id });
        save();
      }
    },
    log(kind, fields = {}) {
      const entry = { n: entries.length + 1, at: new Date().toISOString(), kind, ...fields };
      appendFileSync(join(dir, "timeline.jsonl"), `${JSON.stringify(entry)}\n`, { mode: 0o600 });
      entries.push(entry);
      return entry;
    },
  };
}

const v3 = /^\/api\/v3\/(?:agent-studio\/sessions(?:\/[\da-f-]+(?:\/state)?)?|conversations\/[\da-f-]+\/(?:turns|runs|activity)|runs\/[\da-f-]+(?:\/(?:retry|events|event-log))?)$/i;

export async function observe(context, page, origin, log) {
  const writes = [], requests = new WeakMap(), connections = new Map();
  const allowed = new Map();
  let fault, failed = false;
  const pathOf = (url) => {
    const parsed = new URL(url);
    return parsed.origin === origin && v3.test(parsed.pathname) ? parsed.pathname : null;
  };
  const cdp = await context.newCDPSession(page);
  await cdp.send("Network.enable");
  cdp.on("Network.requestWillBeSent", ({ requestId, request }) => {
    const path = pathOf(request.url);
    if (path) {
      const entry = log("cdp-request", { requestId, path, method: request.method });
      connections.set(requestId, entry);
    }
  });
  cdp.on("Network.responseReceived", ({ requestId, response }) => {
    if (connections.has(requestId)) log("cdp-response", { requestId, status: response.status });
  });
  cdp.on("Network.loadingFailed", ({ requestId, canceled }) => {
    if (connections.has(requestId)) log("cdp-read-failed", { requestId, canceled: Boolean(canceled) });
  });
  cdp.on("Network.eventSourceMessageReceived", (frame) => {
    const opened = connections.get(frame.requestId);
    if (!opened?.path.endsWith("/events")) return;
    try {
      const event = eventFields(JSON.parse(frame.data));
      if (`${runs(event.run_id)}/events` === opened.path && event.type === frame.eventName &&
          Number.isInteger(event.sequence) && String(event.sequence) === frame.eventId) {
        log("sse-frame", { requestId: frame.requestId, opened: opened.n, ...event });
      }
    } catch {
      log("unparsed-sse-frame", { requestId: frame.requestId });
    }
  });

  page.on("request", (req) => {
    const path = pathOf(req.url());
    if (!path) return;
    const row = log("browser-request", { path, method: req.method() });
    requests.set(req, row);
    if (req.method() === "POST") writes.push(row);
  });
  page.on("requestfailed", (req) => {
    const row = requests.get(req);
    if (row) log("browser-request-failed", { path: row.path, request: row.n });
  });
  page.on("response", (res) => {
    const row = requests.get(res.request());
    if (!row) return;
    const receipt = log("browser-response", { path: row.path, request: row.n, status: res.status() });
    if (row.path === fault?.retry && res.status() === 202) {
      fault.receipt = receipt.n;
      void res.json().then((body) => {
        check(body.run_id === fault.runId && body.idempotent_replay === false, "wrong Retry run");
        fault.accepted = log("browser-retry-202", { request: row.n, run_id: body.run_id }).n;
      }).catch(() => { failed = true; });
    }
    if (row.path === fault?.base && res.status() === 200) {
      void res.json().then((run) => {
        if (row.path === runs(run.id) && uuid(run.conversation_id)) {
          log("browser-run-read", { request: row.n, path: row.path, conversation_id: run.conversation_id,
            status: token(run.status), attempt: run.attempt_count });
        }
      }).catch(() => {}); // A read cancelled before its body arrived is not a poll success.
    }
  });
  page.on("requestfinished", (req) => {
    const row = requests.get(req);
    if (row) log("browser-request-finished", { path: row.path, request: row.n });
  });

  await context.routeWebSocket("**/*", (socket) => socket.close());
  await context.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.abort("blockedbyclient");
    const { pathname: path } = url;
    try {
      if (!["GET", "HEAD", "OPTIONS"].includes(req.method())) {
        const validate = req.method() === "POST" && allowed.get(path);
        check(validate, "unexpected or repeated browser write");
        allowed.delete(path);
        validate(req.postDataJSON());
      }
      if (fault && path === fault.retry && ["late-ack", "return-before-forward"].includes(fault.mode)) {
        fault.intercepted = log("retry-intercepted", { path }).n;
        if (fault.mode === "return-before-forward") {
          await until("retry forward gate timed out", () => fault.forward, 45_000);
        }
        fault.forwarded = log("retry-forwarded", { path }).n;
        const upstream = await route.fetch({ maxRedirects: 0, maxRetries: 0, timeout: 15_000 });
        try {
          fault.upstream = upstream.status();
          const body = fault.upstream === 202 ? await upstream.json() : {};
          check(body.run_id === fault.runId && body.idempotent_replay === false, "upstream retry receipt");
          log("upstream-retry-202", { run_id: body.run_id, status: token(body.status) });
          if (fault.mode === "late-ack") {
            await until("retry acknowledgement gate timed out", () => fault.deliver, 240_000);
          }
          await route.fulfill({ response: upstream });
        } finally {
          await upstream.dispose();
        }
        return;
      }
      if (fault?.receipt && fault.mode === "broken-observation" && req.method() === "GET" &&
          (path === `${fault.base}/events` || (path === fault.base && !fault.getFault))) {
        const row = requests.get(req);
        check(row, "untracked browser fault target");
        log("browser-read-abort", { path, request: row.n });
        if (path === fault.base) fault.getFault = row.n;
        else fault.streamFault ??= row.n;
        return await route.abort("connectionreset");
      }
      await route.continue();
    } catch (error) {
      failed = true;
      log("route-failure", { path: pathOf(req.url()), label: error instanceof Failure ? error.message : "transport" });
      await route.abort().catch(() => {});
    }
  });
  return {
    allow(path, validate) { allowed.set(path, validate); },
    arm(mode, runId) {
      fault = { mode, runId, base: runs(runId), retry: `${runs(runId)}/retry` };
      return fault;
    },
    get failed() { return failed; },
    writes,
  };
}
