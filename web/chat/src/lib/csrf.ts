// Double-submit CSRF token. The BFF sets a readable __Host-utinix_csrf cookie next to the
// HttpOnly session cookie; every state-changing request echoes it in X-CSRF-Token.
// Read from document.cookie on each call and never stored anywhere else (I-3).

const COOKIE = "__Host-utinix_csrf";

export const csrfToken = (): string | null => {
  for (const part of document.cookie.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === COOKIE) return decodeURIComponent(rest.join("="));
  }
  return null;
};

const SAFE = new Set(["GET", "HEAD", "OPTIONS"]);

export const needsCsrf = (method: string | undefined): boolean => !SAFE.has((method ?? "GET").toUpperCase());
