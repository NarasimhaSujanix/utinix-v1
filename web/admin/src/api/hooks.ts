// React Query bindings for endpoints declared with defineEndpoint.
import { useMutation, useQuery, useQueryClient, keepPreviousData } from "@tanstack/react-query";
import { useNotify } from "../components/notify";
import type { QueryParams } from "./client";
import { gatewayMock } from "../config/capabilities";
import { callEndpoint, type Endpoint } from "./endpoint";
import { liveReads } from "./live/gateway";

/** GET through an adapter where the page's shape differs from the backend's route (src/api/live). */
function read<R, P extends Record<string, string>>(ep: Endpoint<R, undefined, P>, params?: P, query?: QueryParams): Promise<R> {
  const live = gatewayMock ? undefined : liveReads[ep.id];
  if (live) return live({ params: params ?? {}, query: query ?? {} }) as Promise<R>;
  return callEndpoint(ep, { ...(params ? { params } : {}), ...(query ? { query } : {}) });
}

/** GET an endpoint. The query key is the endpoint id plus its params, so pages share the cache.
 *  `poll` refetches every that many milliseconds while it returns true for the latest data. */
export function useApiQuery<R, P extends Record<string, string>>(ep: Endpoint<R, undefined, P>, params?: P, query?: QueryParams, opts?: { enabled?: boolean; poll?: [number, (r: R) => boolean]; keepPrevious?: boolean }) {
  const poll = opts?.poll;
  return useQuery({
    enabled: opts?.enabled ?? true,
    ...(opts?.keepPrevious ? { placeholderData: keepPreviousData } : {}),
    ...(poll ? { refetchInterval: (q: { state: { data: R | undefined } }) => (q.state.data !== undefined && poll[1](q.state.data) ? poll[0] : false) } : {}),
    queryKey: [ep.id, params ?? {}, query ?? {}],
    queryFn: () => read(ep, params, query),
  });
}

/** PATCH, POST, PUT or DELETE an endpoint. On success, refetches everything in the same section. */
export function useApiMutation<R, B, P extends Record<string, string>>(ep: Endpoint<R, B, P>, params?: P) {
  const client = useQueryClient();
  const section = ep.id.split(".")[0] ?? "";
  return useMutation({
    mutationKey: [ep.id, params ?? {}],
    mutationFn: (body: B) => callEndpoint(ep, { ...(params ? { params } : {}), body }),
    onSuccess: () => client.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith(`${section}.`) }),
  });
}

/**
 * Sends a change and tells the person what happened: `done` builds the confirmation from the
 * response; a failure shows the API's message. Path params are given per call, so one hook serves
 * every row of a table. Refetches every query, since one change can show on several sections' pages.
 */
export function useApiSend<R, B, P extends Record<string, string>>(ep: Endpoint<R, B, P>) {
  const client = useQueryClient();
  const notify = useNotify();
  const m = useMutation({
    mutationKey: [ep.id],
    mutationFn: (v: { params?: P; body: B }) => callEndpoint(ep, { ...(v.params ? { params: v.params } : {}), body: v.body }),
    onSuccess: () => client.invalidateQueries(),
    onError: (e) => { notify(e.message, "error"); },
  });
  const send = (body: B, opts: { params?: P; done?: (r: R) => string; then?: (r: R) => void } = {}) => {
    m.mutate(
      { body, ...(opts.params ? { params: opts.params } : {}) },
      { onSuccess: (r) => { if (opts.done) notify(opts.done(r)); opts.then?.(r); } },
    );
  };
  return { send, pending: m.isPending };
}
