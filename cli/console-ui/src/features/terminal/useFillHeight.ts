import { useEffect, useRef, useState, type RefObject } from "react";

/** The height that makes an element reach the bottom of the page's scrolling area, so a terminal
 * or a log can scroll inside itself instead of the page. It follows the window and the dock.
 * Null until measured. */
export function useFillHeight<T extends HTMLElement>(
  bottomGap = 24,
): [RefObject<T | null>, number | null] {
  const ref = useRef<T>(null);
  const [height, setHeight] = useState<number | null>(null);
  useEffect(() => {
    const element = ref.current;
    const main = element?.closest("main");
    if (!element || !main) return;
    const measure = () => {
      const top =
        element.getBoundingClientRect().top - main.getBoundingClientRect().top + main.scrollTop;
      setHeight(Math.max(280, Math.floor(main.clientHeight - top - bottomGap)));
    };
    const observer = new ResizeObserver(measure);
    observer.observe(main);
    const above = element.previousElementSibling;
    if (above) observer.observe(above);
    return () => {
      observer.disconnect();
    };
  }, [bottomGap]);
  return [ref, height];
}
