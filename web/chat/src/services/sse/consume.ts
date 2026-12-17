// SSE consumer backed by fetch(). EventSource is GET-only; our /messages endpoint is POST.
// Resumption: callers pass `Last-Event-ID` in init.headers on reconnect; the server
// replays events with a higher seq from its 5-minute buffer.

export interface SseEnvelope {
  type: string;
  data: unknown;
}

export const consumeEventStream = async (
  input: string,
  init: RequestInit,
  onEvent: (evt: SseEnvelope) => void,
  signal: AbortSignal,
): Promise<void> => {
  const res = await fetch(input, { ...init, signal });
  if (!res.ok || !res.body) {
    let title = "";
    try {
      const problem = (await res.json()) as { title?: unknown };
      if (typeof problem.title === "string") title = problem.title;
    } catch {
      // body was not a Problem document; fall back to the status alone
    }
    throw new Error(title || `stream failed: ${String(res.status)}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    // Proxies and sse-starlette may frame with CRLF; normalise so a blank line always matches.
    buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n?/g, "\n");
    let idx: number;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      if (!frame) continue;
      const parsed = parseFrame(frame);
      if (parsed) onEvent(parsed);
    }
  }
};

const parseFrame = (frame: string): SseEnvelope | null => {
  let type = "message";
  const dataLines: string[] = [];
  for (const line of frame.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const sepIdx = line.indexOf(":");
    const field = sepIdx === -1 ? line : line.slice(0, sepIdx);
    const value = sepIdx === -1 ? "" : line.slice(sepIdx + 1).replace(/^ /, "");
    if (field === "event") type = value;
    else if (field === "data") dataLines.push(value);
  }
  if (dataLines.length === 0) return null;
  const raw = dataLines.join("\n");
  try {
    return { type, data: JSON.parse(raw) as unknown };
  } catch {
    return { type, data: raw };
  }
};
