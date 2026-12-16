// React Query bindings for endpoints declared with defineEndpoint.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { QueryParams } from "./client";
import { callEndpoint, type Endpoint } from "./endpoint";

/** GET an endpoint. The query key is the endpoint id plus its params, so pages share the cache. */
export function useApiQuery<R, P extends Record<string, string>>(ep: Endpoint<R, undefined, P>, params?: P, query?: QueryParams) {
  return useQuery({
    queryKey: [ep.id, params ?? {}, query ?? {}],
    queryFn: () => callEndpoint(ep, { ...(params ? { params } : {}), ...(query ? { query } : {}) }),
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
