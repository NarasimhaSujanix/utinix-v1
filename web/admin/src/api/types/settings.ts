// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Settings endpoints (layer: converse-admin).
import type { KeyValue } from "./common";

/** Editable settings on Settings › Organisation. */
export interface OrgSettings {
  organisationName: string;
  workspaceAddress: string;
  defaultLanguage: string;
  timeZone: string;
}

/** Everything Settings › Organisation shows apart from its tables. */
export interface OrgSummary {
  settings: OrgSettings;
}

/** Everything Settings › Edition & support shows apart from its tables. */
export interface EditionSummary {
  launchDetails: KeyValue[];
  enterpriseBadge: string;
  enterpriseDetails: KeyValue[];
  sovereignDetails: KeyValue[];
  detailsDetails: KeyValue[];
}

/** Editable settings on Settings › Branding & banners. */
export interface BrandingSettings {
  workspaceName: string;
  signPageMessage: string;
  disclaimerUnderEveryAnswer: string;
}

/** Everything Settings › Branding & banners shows apart from its tables. */
export interface BrandingSummary {
  settings: BrandingSettings;
}

/** A row of the "Banners" table on Settings › Branding & banners. */
export interface BannersRow {
  id: string;
  type: string;
  message: string;
  audience: string;
  when: string;
  status: string;
}

/** Editable settings on Settings › Data & privacy. */
export interface DataSettings {
  peopleGroup: string;
  keywords: string;
  dates: string;
}

/** Everything Settings › Data & privacy shows apart from its tables. */
export interface DataSummary {
  settings: DataSettings;
}

/** A row of the "Retention" table on Settings › Data & privacy. */
export interface RetentionRow {
  id: string;
  data: string;
  keep: string;
  why: string;
}

/** A row of the "Legal holds" table on Settings › Data & privacy. */
export interface LegalHoldsRow {
  id: string;
  hold: string;
  covers: string;
  since: string;
  requested: string;
}

/** A row of the "Personal data requests (DPDP)" table on Settings › Data & privacy. */
export interface PersonalDataRequestsDpdpRow {
  id: string;
  request: string;
  type: string;
  from: string;
  received: string;
  due: string;
  status: string;
}

/** A row of the "Notifications" table on Settings › Notifications. */
export interface NotificationsRow {
  id: string;
  event: string;
  email: boolean;
  teams: boolean;
  sms: boolean;
}

/** Everything Settings › Admin API & webhooks shows apart from its tables. */
export interface ApiSummary {
  adminApiDetails: KeyValue[];
}

/** A row of the "Admin API & webhooks" table on Settings › Admin API & webhooks. */
export interface ApiRow {
  id: string;
  webhook: string;
  events: string;
  status: string;
}
