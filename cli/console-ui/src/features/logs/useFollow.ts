import { useEffect, useMemo, useRef, useState } from "react";
import { streamJson } from "@/api/client";
import { MAX_LINES } from "./lines";

/** One act of following: created when Follow is switched on, dropped when it goes off. */
export interface FollowTarget {
  name: string;
  /** The tail on screen when following began; streamed lines are added after it. */
  base: readonly string[];
}

const FLUSH_MS = 150;
const RECONNECT_AFTER_MS = 30_000;

/** Stream `/api/v2/logs/{name}/follow` while `target` is set. Lines are gathered and drawn a few
 * times a second, however fast they arrive. The stream is aborted when the target changes or the
 * component goes away. `onStop` is told when the stream ends by itself, with the reason. */
export function useFollow(
  target: FollowTarget | null,
  onStop: (reason: string) => void,
): readonly string[] {
  const [state, setState] = useState<{ target: FollowTarget | null; lines: readonly string[] }>({
    target: null,
    lines: [],
  });
  const stop = useRef(onStop);
  useEffect(() => {
    stop.current = onStop;
  }, [onStop]);

  useEffect(() => {
    if (!target) return;
    const controller = new AbortController();
    let waiting: string[] = [];
    let timer = 0;
    const flush = () => {
      timer = 0;
      if (waiting.length === 0) return;
      const batch = waiting;
      waiting = [];
      setState((previous) => ({
        target,
        lines: [...(previous.target === target ? previous.lines : []), ...batch].slice(-MAX_LINES),
      }));
    };
    // The server ends a follow after an hour. A stream that ran for a while and then closed
    // cleanly is picked up again; one that closes at once is reported instead of retried.
    const run = async (): Promise<string> => {
      for (;;) {
        const began = Date.now();
        await streamJson<{ line: string }>(
          `/api/v2/logs/${encodeURIComponent(target.name)}/follow`,
          undefined,
          (event) => {
            waiting.push(event.line);
            if (timer === 0) timer = window.setTimeout(flush, FLUSH_MS);
          },
          controller.signal,
        );
        if (Date.now() - began < RECONNECT_AFTER_MS) return "The server closed the stream.";
      }
    };
    run()
      .catch((error: unknown) => (error instanceof Error ? error.message : String(error)))
      .then((reason) => {
        if (controller.signal.aborted) return;
        flush();
        stop.current(reason);
      })
      .catch(() => undefined);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [target]);

  return useMemo(() => {
    if (!target) return [];
    const streamed = state.target === target ? state.lines : [];
    return streamed.length === 0 ? target.base : [...target.base, ...streamed];
  }, [state, target]);
}
