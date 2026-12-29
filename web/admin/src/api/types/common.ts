// Shapes shared by many admin endpoints.

/** A collection response. Pagination (cursor) is added when the backend implements it. */
export interface ListResponse<T> {
  items: T[];
  /** Total number of items matching, before any page limit. */
  total: number;
}

/** Result of a POST action. */
export interface ActionResult {
  ok: boolean;
  /** Short, user-facing confirmation, shown as a notice. */
  message: string;
  /** Id of a created or affected object, when there is one. */
  id?: string;
}

/** Body of a POST action. Most actions take no input; forms send their fields. */
export type ActionRequest = Record<string, string | number | boolean>;

/** Headline figure on a page. `tone` is the status colour the figure should carry. */
export interface Stat {
  label: string;
  value: string;
  tone: "ok" | "warn" | "err" | "pri" | "sec" | "mut";
  note?: string;
  /** Icon name from the console's icon set; defaults to one for the tone. */
  icon?: string;
}

/** A time or category series for a bar chart. */
export interface Series {
  labels: string[];
  values: number[];
  unit?: string;
}

/** One bar of a horizontal breakdown: label, display value and share (0-100). */
export interface BreakdownItem {
  label: string;
  value: string;
  pct: number;
}

export interface KeyValue {
  label: string;
  value: string;
}

/** A row in a short list on a card. */
export interface ListItem {
  label: string;
  note?: string;
  value?: string;
  /** Status label, shown as a chip. */
  status?: string;
  /** Health dot. */
  health?: "ok" | "warn" | "err" | "sec" | "mut";
  /** Person the item is about, by display name. */
  person?: string;
  /** Console route this item opens. */
  to?: string;
}

export interface PipelineStep {
  label: string;
  value: string;
  note: string;
}

export interface MaturityLevel {
  level: string;
  title: string;
  description: string;
  current: boolean;
}

/** One span of a request trace. `start` and `width` are percentages of the whole trace. */
export interface TraceSpan {
  label: string;
  note: string;
  duration: string;
  start: number;
  width: number;
}

export interface Notice {
  title: string;
  text: string;
}
