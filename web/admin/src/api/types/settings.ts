// Request and response shapes for the Settings endpoints (layer: converse-admin).
// Modelled on the utinix-admin mockup; owned by hand. Names and numbers are illustrative.
import type { KeyValue } from "./common";

/** Editable settings on Settings › Organisation. */
export interface OrgSettings {
  organisationName: string;
  workspaceAddress: string;
  defaultLanguage: string;
  timeZone: string;
}

export interface OrgSummary {
  settings: OrgSettings;
}

export interface Edition {
  name: string;
  forWhom: string;
  deployment: string;
  support: string;
  current: boolean;
}

export interface EditionSummary {
  editions: Edition[];
  details: KeyValue[];
  openCases: { id: string; severity: string; summary: string; opened: string }[];
}

export interface SupportCase {
  severity: string;
  description: string;
}

export interface BrandingSettings {
  workspaceName: string;
  signInMessage: string;
  disclaimer: string;
  accent: string;
}

export interface BannerRow {
  id: string;
  type: string;
  message: string;
  audience: string;
  when: string;
  status: string;
}

export interface BrandingView {
  settings: BrandingSettings;
  accents: string[];
  banners: BannerRow[];
  audiences: string[];
}

export interface BannerCreate {
  type: string;
  audience: string;
  message: string;
  start?: string;
  end?: string;
  dismissible: boolean;
}

export interface RetentionRow {
  id: string;
  data: string;
  keep: string;
  options: string[];
  why: string;
  /** Set when the law sets a floor; shorter choices are refused. */
  minimum?: string;
}

export interface RetentionUpdate {
  keep: string;
}

export interface LegalHoldRow {
  id: string;
  hold: string;
  covers: string;
  since: string;
  requestedBy: string;
}

export interface HoldCreate {
  name: string;
  covers: string;
}

export interface DsrRow {
  id: string;
  type: string;
  from: string;
  received: string;
  due: string;
  status: string;
}

export interface DataView {
  retention: RetentionRow[];
  holds: LegalHoldRow[];
  searches: { id: string; who: string; keywords: string; dates: string; status: string }[];
  dsr: DsrRow[];
  people: { id: string; label: string }[];
}

/** eDiscovery needs two approvers; a request waits for the second one. */
export interface SearchRequest {
  who: string;
  keywords: string;
  dates: string;
}

/** Erasure needs a second approver. Audit records stay for the legal minimum (180 days). */
export interface EraseRequest {
  personId: string;
}

export interface NotificationRow {
  id: string;
  event: string;
  email: boolean;
  teams: boolean;
  sms: boolean;
}

export interface NotificationUpdate {
  email?: boolean;
  teams?: boolean;
  sms?: boolean;
}

export interface WebhookRow {
  id: string;
  url: string;
  events: string;
  status: string;
}

export interface ApiView {
  examples: string;
  details: KeyValue[];
  webhooks: WebhookRow[];
  eventTypes: string[];
}

export interface WebhookCreate {
  url: string;
  events: string[];
}
