import { useEffect, useState } from "react";

/** The current time, refreshed every `every` ms while `active`: for clocks on running work. */
export function useNow(active: boolean, every = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const tick = () => {
      setNow(Date.now());
    };
    const first = window.setTimeout(tick, 0);
    const timer = window.setInterval(tick, every);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(timer);
    };
  }, [active, every]);
  return now;
}
