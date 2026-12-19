// The browser process never receives the candidate's server credentials.
import { spawn } from "node:child_process";
import { createInterface } from "node:readline";

let session;

function connect() {
  const { ADE_BROWSER_SSH_HOST: host, ADE_ACTIVATION: name, ADE_REVISION: revision,
    ADE_BROWSER_RECEIPT: receipt } = process.env;
  if (!host || !/^[a-zA-Z0-9][a-zA-Z0-9_.-]*$/.test(host) ||
      ![name, receipt].every(x => x && /^[a-z0-9][a-z0-9-]{1,79}$/.test(x)) ||
      !revision || !/^[0-9a-f]{40}$/.test(revision)) {
    throw new Error("Expected explicit browser SSH host, activation, revision and receipt name");
  }
  const base = "/mnt/projects/apps/ade-hindsight-integration";
  const root = base + "/private/activations/" + name;
  const command = [
    "env", "PYTHONDONTWRITEBYTECODE=1", "PYTHONPATH=" + base + "/releases/" + revision,
    "python3", "-m", "workflows.evals.hindsight_integration.browser_host",
    "--root", root, "--environment", base + "/private/" + name + ".env",
    "--out", root + "/evidence/" + receipt,
  ];
  const child = spawn("ssh", [
    "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
    "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=10",
    "-o", "ServerAliveCountMax=3", host, ...command,
  ], { stdio: ["pipe", "pipe", "inherit"] });
  const output = createInterface({ input: child.stdout, crlfDelay: Infinity });
  const exited = new Promise(resolve => {
    child.on("error", () => resolve(1));
    child.on("close", resolve);
  });
  return { child, rows: output[Symbol.asyncIterator](), exited, busy: false };
}

export async function control(action, payload = {}) {
  const active = session ??= connect();
  if (active.busy) throw new Error("Concurrent browser controls are not allowed");
  active.busy = true;
  try {
    const request = JSON.stringify({ ...payload, action }) + "\n";
    await new Promise((resolve, reject) =>
      active.child.stdin.write(request, error => error ? reject(error) : resolve()));
    const { value, done } = await active.rows.next();
    if (done) throw new Error("Browser host closed during " + action);
    return JSON.parse(value);
  } finally {
    active.busy = false;
  }
}

export async function closeControl() {
  if (!session) return;
  const active = session;
  session = undefined;
  active.child.stdin.end();
  if ((await active.exited) !== 0) throw new Error("Check browser host failure and restoration");
}
