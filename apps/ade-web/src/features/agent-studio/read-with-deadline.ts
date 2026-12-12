const READ_TIMEOUT_MS = 6000;

export async function readWithDeadline<T>(
  readName: string, read: (signal: AbortSignal) => Promise<T>, owner?: AbortSignal,
): Promise<T> {
  const controller = new AbortController();
  const abort = () => controller.abort(owner?.reason);
  const timeout = setTimeout(() => controller.abort(new Error(`${readName} timed out.`)), READ_TIMEOUT_MS);
  const interrupted = new Promise<never>((_, reject) => {
    controller.signal.addEventListener("abort", () => {
      clearTimeout(timeout);
      reject(controller.signal.reason);
    }, { once: true });
  });
  if (owner?.aborted) abort();
  else owner?.addEventListener("abort", abort, { once: true });
  try {
    if (controller.signal.aborted) return await interrupted;
    return await Promise.race([interrupted, read(controller.signal)]);
  } finally {
    clearTimeout(timeout);
    owner?.removeEventListener("abort", abort);
  }
}
