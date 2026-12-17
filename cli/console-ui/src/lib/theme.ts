import { useCallback, useSyncExternalStore } from "react";

// The theme lives on <html data-theme>. It follows the system until toggled, and is not stored:
// the console keeps nothing in the browser.
type Theme = "dark" | "light";
const listeners = new Set<() => void>();

function current(): Theme {
  return document.documentElement.dataset.theme === "light" ? "light" : "dark";
}

function set(theme: Theme): void {
  document.documentElement.dataset.theme = theme;
  listeners.forEach((listener) => {
    listener();
  });
}

export function initTheme(): void {
  const light = window.matchMedia("(prefers-color-scheme: light)");
  set(light.matches ? "light" : "dark");
  light.addEventListener("change", (event) => {
    set(event.matches ? "light" : "dark");
  });
}

export function useTheme(): [Theme, () => void] {
  const theme = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    current,
  );
  const toggle = useCallback(() => {
    set(current() === "dark" ? "light" : "dark");
  }, []);
  return [theme, toggle];
}
