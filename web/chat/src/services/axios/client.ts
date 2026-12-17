import axios, { type AxiosInstance } from "axios";
import { apiBase } from "config";
import { csrfToken, needsCsrf } from "lib/csrf";
import type { ApiError } from "services/api/types";

// BFF cookie flow. No Authorization header anywhere. withCredentials ensures the
// __Host-utinix_session cookie flows with every request (I-3).
export const axiosInstance: AxiosInstance = axios.create({
  baseURL: apiBase,
  withCredentials: true,
  headers: { Accept: "application/json" },
});

axiosInstance.interceptors.request.use((config) => {
  if (needsCsrf(config.method)) {
    const token = csrfToken();
    if (token) config.headers.set("X-CSRF-Token", token);
  }
  return config;
});

axiosInstance.interceptors.response.use(
  // Pass every body through untouched: unwrapping `{data}` would drop sibling fields
  // such as nextCursor or meta, and callers would see different shapes.
  (res) => res,
  (err: unknown) => {
    const e = err as {
      response?: {
        status?: number;
        data?: { code?: string; title?: string; detail?: string };
      };
      message?: string;
    };
    const status = e.response?.status ?? 0;
    const problem = e.response?.data ?? {};
    if (status === 401) {
      window.dispatchEvent(new CustomEvent("utinix:unauthorized"));
    }
    const apiError: ApiError = Object.assign(new Error(problem.title ?? e.message ?? "Request failed"), {
      status,
      code: problem.code ?? "unknown",
      title: problem.title,
      detail: problem.detail,
    });
    return Promise.reject(apiError);
  },
);
