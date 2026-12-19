// Transport fixture only: exercise Chromium/CDP and the fault gates without ADE.
import { strict as assert } from "node:assert";
import { randomUUID } from "node:crypto";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { test } from "node:test";
import { observe, runs, until } from "./evidence.mjs";
import { installUi } from "./studio-view.mjs";

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_PATH);

test("real browser Retry gates relay one receipt and perturb only designated reads", async (t) => {
  const replies = [], ids = new Map();
  const server = createServer((request, response) => {
    const run = request.url.split("/")[4];
    if (request.url.endsWith("/retry") && request.method === "POST") {
      replies.push(run);
      response.writeHead(202, { "Content-Type": "application/json" });
      response.end(JSON.stringify({ run_id: run, idempotent_replay: false }));
    } else if (request.url.endsWith("/events")) {
      const event = { id: randomUUID(), run_id: run, sequence: 4, type: "run.paused", attempt: 1 };
      response.writeHead(200, { "Content-Type": "text/event-stream" });
      response.end("id: 4\nevent: run.paused\ndata: " + JSON.stringify(event) + "\n\n");
    } else if (ids.has(run)) {
      response.writeHead(200, { "Content-Type": "application/json" });
      response.end(JSON.stringify({ id: run, conversation_id: ids.get(run), status: "running", attempt_count: 2 }));
    } else {
      response.writeHead(200, { "Content-Type": "text/html" });
      response.end("<title>Local transport only</title>");
    }
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  t.after(() => server.close());
  const origin = "http://127.0.0.1:" + server.address().port;
  const browser = await chromium.launch({ channel: "chrome", headless: true, args: [
    "--disable-background-networking", "--disable-quic",
    "--proxy-server=http://ade-browser-denied.invalid:9",
    "--proxy-bypass-list=<-loopback>;" + origin,
    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
  ] });
  t.after(() => browser.close());
  await t.test("memory inspection outage is distinct from a reply error", async () => {
    const page = await browser.newPage();
    try {
      await page.setContent(`<div class="agent-studio-root">
        <main class="studio-conversation"><div role="status">Saved, retry possible</div></main>
        <aside class="studio-relationship-memory"><p role="alert">Inspection unavailable</p>
          <details><p role="alert">Operations unavailable</p></details></aside>
      </div>`);
      await page.evaluate(installUi);
      const before = await page.evaluate(() => window.__adeReadStudio());
      assert.equal(before.memoryAlerts, 2);
      assert.equal(before.alerts, 0);
      assert.equal(before.warnings, 1);
      await page.locator(".studio-conversation").evaluate(node => {
        node.insertAdjacentHTML("beforeend", '<p role="alert" class="studio-run-error">Error</p>');
      });
      const after = await page.evaluate(() => window.__adeReadStudio());
      assert.equal(after.alerts, 1);
      assert.equal(after.runError, true);
    } finally {
      await page.close();
    }
  });
  for (const mode of ["ordinary", "broken-observation", "late-ack", "return-before-forward"]) {
    await t.test(mode, async () => {
      const context = await browser.newContext();
      try {
        const page = await context.newPage();
        const entries = [];
        const wire = await observe(context, page, origin, (kind, data) => {
          const row = { kind, ...data, n: entries.length + 1 };
          entries.push(row);
          return row;
        });
        await page.goto(origin);
        const id = randomUUID();
        ids.set(id, randomUUID());
        const fault = wire.arm(mode, id);
        wire.allow(fault.retry, data => assert.equal(data.attempt, 1));
        const post = page.evaluate(async url => {
          const response = await fetch(url, { method: "POST", body: JSON.stringify({ attempt: 1 }) });
          return response.json();
        }, fault.retry);
        if (mode === "late-ack") {
          await until("missing upstream response", () => fault.upstream === 202);
          assert(!fault.receipt && replies.includes(id));
          fault.deliver = true;
        }
        if (mode === "return-before-forward") {
          await until("missing intercept", () => fault.intercepted);
          assert(!fault.receipt && !replies.includes(id));
          fault.forward = true;
        }
        assert.equal((await post).run_id, id);
        await until("receipt unreadable", () => fault.accepted);
        assert.equal(replies.filter(row => row === id).length, 1);
        if (mode === "ordinary" || mode === "broken-observation") {
          const result = await page.evaluate(async path => {
            const stream = new EventSource(path + "/events");
            return new Promise(resolve => {
              stream.addEventListener("run.paused", () => { stream.close(); resolve("frame"); });
              stream.onerror = () => { stream.close(); resolve("aborted"); };
            });
          }, runs(id));
          if (mode === "ordinary") {
            assert.equal(result, "frame");
            await until("missing actual CDP frame", () => entries.some(row => row.kind === "sse-frame" && row.run_id === id));
          } else {
            assert.equal(result, "aborted");
            assert.equal(await page.evaluate(path => fetch(path).then(() => true, () => false), runs(id)), false);
            await page.evaluate(path => fetch(path).then(r => r.json()), runs(id));
            await until("missing later poll", () => entries.some(row => row.kind === "browser-run-read" && row.request > fault.getFault));
            assert(fault.getFault > fault.receipt && fault.streamFault > fault.receipt);
          }
        }
        assert.equal(wire.failed, false);
      } finally {
        await context.close();
      }
    });
  }
});
