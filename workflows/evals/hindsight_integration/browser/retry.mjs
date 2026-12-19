import { randomUUID } from "node:crypto";
import { mkdtempSync, realpathSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { isAbsolute, join } from "node:path";
import { control, closeControl } from "./control.mjs";
import { check, digest, eventFields, evidence, Failure, observe, sessions, turns, until, uuid, watchSignals } from "./evidence.mjs";

// Observation only: no transport, timers or product state are replaced.
function installUi() {
  window.__adeReadStudio = () => {
    const $ = (selector) => document.querySelector(selector);
    return {
      selected: new URL(location.href).searchParams.get("conversation"),
      listed: $(".studio-session[aria-current=page] strong")?.textContent,
      title: $(".studio-conversation-heading h2")?.textContent,
      status: $(".studio-conversation-heading .studio-status")?.textContent,
      disabled: $("#studio-message")?.disabled,
      actionBusy: $(".studio-conversation-heading button")?.disabled,
      alerts: document.querySelectorAll(".agent-studio-root [role=alert]").length,
      warnings: document.querySelectorAll(".studio-conversation [role=status]").length,
      streamWarning: Boolean($(".studio-stream-warning")),
      runError: Boolean($(".studio-run-error")),
      messages: [...document.querySelectorAll(".studio-message-list > article")].map((node) => ({
        id: node.id.replace(/^message-/, ""), text: node.querySelector(":scope > p")?.textContent,
        role: node.classList.contains("studio-message-user") ? "user" : "assistant",
        activity: node.querySelector(".studio-turn-activity > small")?.textContent,
      })),
    };
  };
}

const view = (page) => page.evaluate(() => window.__adeReadStudio());
const button = (page, name) => page.getByRole("button", { name });
const retry = (page) => button(page, /^(Retry saved message|重试已保存消息)$/u);
const selected = (ui, chat) => ui.selected === chat.id && ui.title === chat.title && ui.listed === chat.title;
const msg = ({ id, role, content }) => ({ id, text: content, role });
const rendered = (ui, rows) => JSON.stringify(ui.messages.map(({ id, text, role }) => ({ id, text, role }))) ===
  JSON.stringify(rows.map(msg));
const clean = (ui) => !ui.disabled && !ui.actionBusy && !ui.alerts && !ui.warnings && !ui.runError;

async function main() {
  const mode = process.argv[2];
  check(process.argv.length === 3 && ["ordinary", "broken-observation", "late-ack", "return-before-forward"].includes(mode), "choose one journey");
  const { ADE_BROWSER_ORIGIN: origin, PLAYWRIGHT_PATH: playwright, ADE_BROWSER_EVIDENCE: parent,
    ADE_REVISION: revision, ADE_ACTIVATION_ID: activation } = process.env;
  check(/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(origin ?? "") && Number(origin.split(":").at(-1)) <= 65535,
    "origin must be the explicit IPv4 loopback tunnel");
  check(playwright && isAbsolute(playwright) && parent && isAbsolute(parent), "absolute module and evidence paths required");
  check(/^[0-9a-f]{40}$/.test(revision ?? "") && uuid(activation), "candidate SHA and activation UUID required");
  const root = realpathSync(parent);
  const stat = statSync(root);
  check(stat.isDirectory() && stat.uid === process.getuid() && (stat.mode & 0o077) === 0, "evidence parent must be private");
  process.umask(0o077);
  watchSignals();
  const dir = mkdtempSync(join(root, `studio-${mode}-`));
  const proof = evidence(dir, revision, activation);
  const { log, entries } = proof;
  console.log(dir);
  log("begin", { mode });

  let browser, context, holdId, restoreNative = false, stage = "launch", failure, wire;
  const chats = [];
  const marker = randomUUID().slice(0, 12);
  const last = () => entries.length;
  const saw = (kind, predicate) => entries.find((row) => row.kind === kind && predicate(row));
  const done = (action, payload) => control(action, payload).then((result) => {
    check(result.ok === true, `${action} did not confirm`);
    log("control-confirmed", { action });
  });

  async function launchPage(ctx) {
    await ctx.addInitScript(installUi);
    ctx.setDefaultTimeout(10_000);
    ctx.setDefaultNavigationTimeout(15_000);
    return ctx.newPage();
  }
  const chatUrl = (chat) => `${origin}/agent-studio?conversation=${chat.id}`;
  async function readSelected(page, chat, label, test) {
    return until(label, async () => {
      const ui = await view(page);
      return selected(ui, chat) && await test(ui) && ui;
    }, 210_000);
  }
  async function checkpoint(page, chat, label, ui) {
    check(selected(ui, chat), "checkpoint selected wrong chat");
    log("ui", { label, ...ui });
    await page.locator(".studio-conversation-card").screenshot({
      path: join(dir, `${label}.png`), animations: "disabled", timeout: 10_000,
      mask: [page.locator(".studio-run-error, .studio-stream-warning, [role=alert]")],
    });
  }
  async function createChat(page, letter, prior) {
    const title = `Retry lab ${marker} ${letter}`;
    await page.locator("#studio-chat-title").fill(title);
    if (!prior) {
      await page.locator("#studio-character-choice").selectOption("__new__");
      await page.locator("#studio-character-name").fill(`Lab character ${marker}`);
      await page.locator("#studio-person-choice").selectOption("__new__");
      await page.locator("#studio-person-name").fill(`Lab person ${marker}`);
    }
    wire.allow(sessions, (body) => check(body.title === title, "unexpected Studio create payload"));
    const [res] = await Promise.all([
      page.waitForResponse((r) => r.url() === origin + sessions && r.request().method() === "POST"),
      button(page, /^(Start chat|开始聊天)$/u).click(),
    ]);
    check(res.status() === 201, "Studio create was not 201");
    const data = await res.json();
    const chat = { title, id: data.conversation.id, subject: data.memory_subject.id, definition: data.agent_definition.id };
    check(uuid(chat.id) && uuid(chat.subject) && uuid(chat.definition) &&
      data.conversation.title === title && data.conversation.purpose === "agent_studio" &&
      (!prior || (chat.id !== prior.id && chat.subject === prior.subject && chat.definition === prior.definition)),
    "Studio chat binding mismatch");
    chats.push(chat);
    await readSelected(page, chat, "new chat not selected empty", (ui) => clean(ui) && !ui.messages.length);
    return chat;
  }
  async function send(page, chat, input) {
    const path = turns(chat.id);
    wire.allow(path, (body) => {
      check(body.content === input && typeof body.idempotency_key === "string" &&
        body.idempotency_key.startsWith("turn-") && uuid(body.idempotency_key.slice(5)) &&
        body.retry_count === 0, "unexpected turn payload");
      log("turn-payload", { conversation_id: chat.id, content_sha256: digest(input), idempotency_key: body.idempotency_key });
    });
    await page.locator("#studio-message").fill(input);
    const [res] = await Promise.all([
      page.waitForResponse((r) => r.url() === origin + path && r.request().method() === "POST"),
      button(page, /^(Send|发送)$/u).click(),
    ]);
    check(res.status() === 202, "turn was not accepted with HTTP 202");
    const receipt = await res.json();
    proof.add(receipt.run_id, chat.id);
    check(receipt.idempotent_replay === false, "unexpected turn replay");
    chat.run = receipt.run_id;
    chat.input = input;
    log("turn-accepted", { run_id: chat.run, conversation_id: chat.id });
  }
  async function inspect(chat) {
    const { run, state, events } = await control("verify-run", { run_id: chat.run, conversation_id: chat.id });
    check(run.id === chat.run && run.conversation_id === chat.id && state.id === chat.id &&
      state.message_total === state.messages.length && !state.messages_truncated, "operator readback identity or pagination");
    check(events.length > 0 && events.every((e, i) => e.run_id === chat.run && uuid(e.id) &&
      Number.isInteger(e.sequence) && (!i || e.sequence > events[i - 1].sequence)), "operator event sequence");
    const rows = state.messages;
    log("operator-read", { run_id: chat.run, conversation_id: chat.id, status: run.status,
      attempt: run.attempt_count, messages: rows.map(msg), events: events.map(eventFields) });
    return { run, rows, events };
  }
  function verifySaved(chat, saved, status, attempt, userId) {
    const { run, rows, events } = saved;
    const commits = events.filter((e) => e.type === "message.committed");
    check(run.status === status && run.attempt_count === attempt &&
      rows.length === (status === "paused" ? 1 : 2) && commits.length === rows.length &&
      rows.every((m, i) => uuid(m.id) && m.run_id === chat.run && m.sequence === i + 1 &&
        m.role === (i ? "assistant" : "user") && commits[i].payload.message_id === m.id &&
        commits[i].payload.role === m.role) && rows[0].content === chat.input &&
      (!userId || rows[0].id === userId) && (!rows[1] || rows[1].content.trim()), "saved message or attempt mismatch");
    check(events.filter((e) => e.type === "run.accepted").length === 1, "unexpected accepted input count");
    return rows;
  }
  const succeeded = (ui) => ui.status === "succeeded" && clean(ui) && ui.messages.length === 2 &&
    ui.messages[1].role === "assistant" && Boolean(ui.messages[1].activity);
  const paused = (page, rows) => (ui) => ui.status === "paused" && ui.disabled && ui.warnings > 0 &&
    !ui.alerts && rendered(ui, rows) && retry(page).isVisible().then((visible) => visible && retry(page).isEnabled());
  async function select(page, chat) {
    log("select-chat", { conversation_id: chat.id });
    await page.locator(".studio-session").filter({ has: page.getByText(chat.title, { exact: true }) }).click();
  }

  try {
    const { chromium } = createRequire(import.meta.url)(playwright);
    const launch = { channel: "chrome", headless: true, args: [
      "--disable-background-networking", "--disable-quic",
      "--proxy-server=http://ade-browser-denied.invalid:9",
      `--proxy-bypass-list=<-loopback>;${origin}`,
      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
    ] };
    browser = await chromium.launch(launch);
    context = await browser.newContext({ locale: "en-US", serviceWorkers: "block" });
    const page = await launchPage(context);
    wire = await observe(context, page, origin, log);
    stage = "admission";
    const owned = await control("admit", { activation_id: activation });
    const readiness = await context.request.get(origin + "/api/v3/worker-health", {
      timeout: 10_000, maxRedirects: 0,
    });
    check(readiness.status() === 200, "Studio proxy did not reach a ready worker");
    const proxied = await readiness.json();
    await readiness.dispose();
    check(owned.source_revision === revision && proxied.worker_ready && !proxied.source_dirty &&
      ["source_revision", "source_fingerprint", "compatibility_fingerprint"].every((key) =>
        owned[key] && owned[key] === proxied[key]), "wrong Studio proxy build");
    log("admission", owned);
    await page.goto(`${origin}/agent-studio`, { waitUntil: "domcontentloaded" });

    stage = "normal setup";
    const b = await createChat(page, "B");
    await send(page, b, `Synthetic setup ${marker}: the kite is orange. Say hello briefly.`);
    const setupUi = await readSelected(page, b, "normal setup did not settle", succeeded);
    const setup = await inspect(b);
    const bRows = verifySaved(b, setup, "succeeded", 1);
    check(rendered(setupUi, bRows), "normal setup UI and readback disagree");
    const bank = setup.events.find((e) => e.type === "run.completed")?.payload.memory_lookups?.find((x) => x.phase === "automatic")?.bank_id;
    check(/^ade-[a-f0-9]{32}$/.test(bank ?? ""), "setup did not establish a native lookup bank");
    await checkpoint(page, b, "01-setup", setupUi);
    const a = await createChat(page, "A", b);

    stage = "recall outage and paused reload";
    restoreNative = true; // Also restore if the stop receipt is lost.
    await done("stop-native");
    await send(page, a, `Synthetic saved input ${marker}: the paper boat is green. Respond in one sentence.`);
    await readSelected(page, a, "no honest pause with a usable Retry", async (ui) =>
      ui.status === "paused" && !ui.alerts && ui.messages.length === 1 && ui.warnings > 0 &&
      ui.messages[0].text === a.input && await retry(page).isVisible() && await retry(page).isEnabled());
    const before = await inspect(a);
    const user = verifySaved(a, before, "paused", 1)[0];
    const pause = before.events.find((e) => e.type === "run.paused" && e.attempt === 1);
    check(before.run.error_code === "memory_lookup_failed" && pause &&
      !before.events.some((e) => e.type === "model.request.started"), "pause was not before Character dispatch");
    await page.reload({ waitUntil: "domcontentloaded" });
    await checkpoint(page, a, "02-paused-after-reload",
      await readSelected(page, a, "saved input did not survive reload", paused(page, [user])));
    await done("start-native");
    restoreNative = false;

    stage = "retry interleaving";
    if (mode === "ordinary" || mode === "broken-observation") {
      const held = await control("hold", { conversation_id: a.id });
      holdId = held.hold_id;
      check(uuid(holdId), "missing scoped hold identity");
      log("hold-installed", { hold_id: holdId, conversation_id: a.id });
    }
    const fault = wire.arm(mode, a.run);
    wire.allow(fault.retry, (body) => {
      check(body.expected_attempt_count === 1 && typeof body.idempotency_key === "string" &&
        body.idempotency_key.startsWith("saved-input-retry-") &&
        uuid(body.idempotency_key.slice("saved-input-retry-".length)), "invalid paused-attempt retry payload");
      log("retry-payload", { run_id: a.run, ...body });
    });
    await retry(page).click();
    if (mode === "late-ack" || mode === "return-before-forward") {
      await until("the UI Retry POST did not reach the gate", () => fault.intercepted);
      if (mode === "late-ack") {
        await until("no upstream 202 held back from the browser", () => fault.upstream === 202);
      }
      await select(page, b);
      const bUi = await readSelected(page, b, "B did not load on first selection",
        (ui) => succeeded(ui) && rendered(ui, bRows));
      await checkpoint(page, b, "03-B-while-retry-pending", bUi);
      check(!fault.receipt, "retry receipt escaped gate");
      if (mode === "late-ack") {
        await page.evaluate((expected) => {
          window.__adeBChanged = false;
          window.__adeBObserver = new MutationObserver(() => {
            if (JSON.stringify(window.__adeReadStudio()) !== expected) window.__adeBChanged = true;
          });
          window.__adeBObserver.observe(document.querySelector(".agent-studio-root"), {
            subtree: true, childList: true, attributes: true, characterData: true,
          });
        }, JSON.stringify(bUi));
        await until("A did not commit while B was selected and 202 withheld", async () => {
          await new Promise(resolve => setTimeout(resolve, 750));
          const saved = await inspect(a);
          if (saved.run.status !== "succeeded") return false;
          verifySaved(a, saved, "succeeded", 2, user.id);
          return true;
        }, 195_000);
        check(!fault.receipt, "202 arrived before A commit readback");
        await checkpoint(page, b, "04-B-after-A-commit", await view(page));
        fault.deliver = true;
        await until("late 202 did not reach the browser", () => fault.receipt);
        await until("late receipt body did not finish", () => {
          const response = entries[fault.receipt - 1];
          return saw("browser-request-finished", (row) => row.request === response.request);
        });
        const stayed = await page.evaluate(async (expected) => {
          await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
          window.__adeBObserver.disconnect();
          return !window.__adeBChanged && JSON.stringify(window.__adeReadStudio()) === expected;
        }, JSON.stringify(bUi));
        check(stayed, "B changed while A committed or received its late receipt");
        await checkpoint(page, b, "05-B-after-late-202", await view(page));
        await select(page, a);
      } else {
        const mark = last();
        await select(page, a);
        const returned = await readSelected(page, a, "returned A did not read paused input with Retry suppressed",
          async (ui) => rendered(ui, [user]) && ui.disabled && !ui.alerts && !(await retry(page).isVisible()));
        for (const suffix of ["", "/state"]) {
          const path = `${sessions}/${a.id}${suffix}`;
          await until("returned A session/state read did not finish", () => saw("browser-response", (row) =>
            row.path === path && row.request > mark && row.status === 200 &&
            saw("browser-request-finished", (end) => end.request === row.request)));
        }
        check(!fault.forwarded && !fault.receipt, "retry forwarded before the return read");
        verifySaved(a, await inspect(a), "paused", 1, user.id);
        await checkpoint(page, a, "04-returned-A-before-forward", returned);
        fault.forward = true;
      }
    }
    await until("browser Retry 202 missing or did not match its run", () => fault.accepted);
    if (holdId) {
      await done("wait-held", { hold_id: holdId });
      if (mode === "ordinary") {
        const replay = await until("new SSE did not replay the old pause", () => saw("sse-frame", (row) =>
          row.opened > fault.receipt && row.id === pause.id && row.sequence === pause.sequence &&
          row.type === "run.paused" && row.attempt === 1));
        await until("new SSE did not carry the next attempt", () => saw("sse-frame", (row) =>
          row.requestId === replay.requestId && row.sequence > replay.sequence &&
          row.run_id === a.run && row.type === "attempt.started" && row.attempt === 2));
      } else {
        await until("one or both planned browser reads did not fail", () =>
          [fault.getFault, fault.streamFault].every((id) => id > fault.receipt &&
            saw("browser-request-failed", (row) => row.request === id)));
        await until("no successful later status poll with SSE blocked", () => saw("browser-run-read", (row) =>
          row.path === fault.base && row.request > fault.getFault && row.conversation_id === a.id &&
          row.status === "running" && row.attempt === 2));
        await checkpoint(page, a, "03-polling-with-stream-blocked",
          await readSelected(page, a, "interruption was not visible in Studio", (ui) => ui.streamWarning && rendered(ui, [user])));
      }
      await done("release", { hold_id: holdId });
      holdId = undefined;
    }

    stage = "automatic settlement and fresh profile";
    const finalUi = await readSelected(page, a, "A did not settle unaided", succeeded);
    const after = await inspect(a);
    const rows = verifySaved(a, after, "succeeded", 2, user.id);
    const retryEvent = after.events.filter((e) => e.type === "run.retry_requested");
    const second = after.events.find((e) => e.type === "attempt.started" && e.attempt === 2);
    const complete = after.events.find((e) => e.type === "run.completed" && e.attempt === 2);
    check(rendered(finalUi, rows) && retryEvent.length === 1 && retryEvent[0].payload.expected_attempt_count === 1 &&
      pause.sequence < retryEvent[0].sequence && retryEvent[0].sequence < second?.sequence &&
      second.sequence < complete?.sequence &&
      complete.payload.memory_lookups?.some((x) => x.phase === "automatic" && x.bank_id === bank),
    "retry did not reconcile with a fresh scoped lookup and a single committed reply");
    const expectedWrites = [sessions, turns(b.id), sessions, turns(a.id), fault.retry];
    check(!wire.failed && JSON.stringify(wire.writes.map((r) => r.path)) === JSON.stringify(expectedWrites),
      "unexpected browser write count or order");
    await checkpoint(page, a, "06-settled-A", finalUi);
    const fresh = await browser.newContext({ locale: "en-US", serviceWorkers: "block" });
    try {
      const reopened = await launchPage(fresh);
      // Reopen for readback only. The launch-level proxy still denies other origins.
      await fresh.route("**/*", (route) => {
        const req = route.request();
        return new URL(req.url()).origin === origin && ["GET", "HEAD"].includes(req.method())
          ? route.continue() : route.abort("blockedbyclient");
      });
      await fresh.routeWebSocket("**/*", (socket) => socket.close());
      await reopened.goto(chatUrl(a), { waitUntil: "domcontentloaded" });
      await checkpoint(reopened, a, "07-fresh-context-A",
        await readSelected(reopened, a, "fresh context did not show the same two messages",
          (ui) => succeeded(ui) && rendered(ui, rows)));
    } finally {
      await fresh.close();
    }
  } catch (error) {
    failure = { stage, label: error instanceof Failure ? error.message : "browser or control error" };
    log("failure", failure);
  } finally {
    async function cleanup(label, action) {
      try { await action(); }
      catch { failure ??= { stage: "cleanup", label }; log("cleanup-failure", { label }); }
    }
    if (holdId) log("hold-left-to-expire", { hold_id: holdId });
    if (restoreNative) await cleanup("restore owned native", () => done("start-native"));
    // A POST may have committed without a readable receipt. Inventory only
    // the newly created own chats, using the real same-origin browser proxy.
    for (const chat of chats) {
      await cleanup("complete browser run inventory", async () => {
        const res = await context.request.get(`${origin}/api/v3/conversations/${chat.id}/runs`, {
          maxRedirects: 0, timeout: 10_000,
        });
        try {
          check(res.status() === 200, "run inventory unavailable");
          const listed = await res.json();
          for (const row of listed.items) {
            check(row.conversation_id === chat.id, "foreign run inventory row");
            proof.add(row.id, chat.id);
          }
          check(listed.total === listed.items.length, "run inventory truncated");
          if (!failure) check(listed.total === 1 && listed.items[0].id === chat.run, "unexpected persisted runs");
          log("inventory", { conversation_id: chat.id, total: listed.total });
        } finally { await res.dispose(); }
      });
    }
    if (browser) await cleanup("close Chrome", () => browser.close());
  }
  log("result", { passed: !failure, failure });
  if (failure) throw new Failure(`${failure.stage}: ${failure.label}`);
}

try {
  await main();
} catch (error) {
  console.error(error instanceof Failure ? error.message : "browser harness failed before its final receipt");
  process.exitCode = 1;
} finally {
  try { await closeControl(); }
  catch {
    console.error("operator control cleanup did not confirm; reconcile the owned activation");
    process.exitCode = 1;
  }
}
