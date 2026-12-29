// Fixed lists from the prototype (template options, tool library, test-set categories, ...),
// exported from its globals as JSON alongside seed.json.
import constsJson from "./consts.json";

export interface Consts {
  TPL_UP: string[];
  TPL_ACROSS: string[];
  TPL_CONF: string[];
  TPL_MATCH: string[];
  TPL_CH: string[];
  TPL_AGENTS: string[];
  TOOL_SCOPES: string[];
  TOOL_APPROVALS: string[];
  TOOL_LIB: unknown[];
  [key: string]: unknown;
}

export const K: Consts = structuredClone(constsJson as unknown as Consts);
