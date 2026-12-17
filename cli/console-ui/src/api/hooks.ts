import { useQuery } from "@tanstack/react-query";
import { getJson } from "./client";
import type {
  CommandSpec,
  DataOverview,
  Doc,
  Job,
  JobDetail,
  LayerDetail,
  LayerId,
  LogInfo,
  LogTail,
  Overview,
  Specs,
} from "./types";

/** Everything the shell and the overview need. One poll, shared by every page. */
export function useOverview() {
  return useQuery({
    queryKey: ["overview"],
    queryFn: ({ signal }) => getJson<Overview>("/api/v2/overview", signal),
    refetchInterval: 5000,
    staleTime: 2000,
  });
}

export function useLayer(id: LayerId | undefined) {
  return useQuery({
    queryKey: ["layer", id],
    queryFn: ({ signal }) => getJson<LayerDetail>(`/api/v2/layers/${id ?? ""}`, signal),
    enabled: id !== undefined,
    staleTime: 30_000,
  });
}

export function useSpecs() {
  return useQuery({
    queryKey: ["specs"],
    queryFn: ({ signal }) => getJson<Specs>("/api/v2/specs", signal),
    staleTime: 60_000,
  });
}

export function useDoc(path: string | undefined) {
  return useQuery({
    queryKey: ["doc", path],
    queryFn: ({ signal }) =>
      getJson<Doc>(`/api/v2/doc?path=${encodeURIComponent(path ?? "")}`, signal),
    enabled: path !== undefined && path !== "",
    staleTime: 60_000,
  });
}

export function useCommands() {
  return useQuery({
    queryKey: ["commands"],
    queryFn: ({ signal }) => getJson<CommandSpec[]>("/api/v2/commands", signal),
    staleTime: Infinity,
  });
}

export function useJobs() {
  return useQuery({
    queryKey: ["jobs"],
    queryFn: ({ signal }) => getJson<Job[]>("/api/v2/jobs", signal),
    refetchInterval: 4000,
  });
}

export function useJob(id: string | undefined) {
  return useQuery({
    queryKey: ["job", id],
    queryFn: ({ signal }) => getJson<JobDetail>(`/api/v2/jobs/${id ?? ""}`, signal),
    enabled: id !== undefined,
  });
}

export function useLogs() {
  return useQuery({
    queryKey: ["logs"],
    queryFn: ({ signal }) => getJson<LogInfo[]>("/api/v2/logs", signal),
    refetchInterval: 10_000,
  });
}

export function useLogTail(name: string | undefined, lines = 300) {
  return useQuery({
    queryKey: ["log", name, lines],
    queryFn: ({ signal }) =>
      getJson<LogTail>(`/api/v2/logs/${name ?? ""}?lines=${lines}`, signal),
    enabled: name !== undefined,
    refetchInterval: 3000,
  });
}

export function useData() {
  return useQuery({
    queryKey: ["data"],
    queryFn: ({ signal }) => getJson<DataOverview>("/api/v2/data", signal),
    refetchInterval: 15_000,
  });
}
