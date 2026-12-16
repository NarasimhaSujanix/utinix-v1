// Generated from the utinix-admin mockup, then owned by hand. Names and numbers are illustrative.
// Request and response shapes for the Integrations endpoints (layer: relay).
import type { Stat, ListItem } from "./common";

/** Everything Integrations › Installed shows apart from its tables. */
export interface InstalledSummary {
  stats: Stat[];
}

/** A row of the "Installed" table on Integrations › Installed. */
export interface InstalledRow {
  id: string;
  connector: string;
  connectorStatus: string;
  category: string;
  kinds: string[];
  sync: string;
  runs: string;
  writes?: string;
  writesNote?: string;
  health: string;
}

/** Everything Integrations › Catalog (149) shows apart from its tables. */
export interface CatalogSummary {
  items: ListItem[];
  identityAccess11Items: ListItem[];
  identityAccess11Items2: ListItem[];
  identityAccess11Items3: ListItem[];
  identityAccess11Items4: ListItem[];
  identityAccess11Items5: ListItem[];
  identityAccess11Items6: ListItem[];
  identityAccess11Items7: ListItem[];
  identityAccess11Items8: ListItem[];
  identityAccess11Items9: ListItem[];
  identityAccess11Items10: ListItem[];
  identityAccess11Items11: ListItem[];
  identityAccess11Items12: ListItem[];
  identityAccess11Items13: ListItem[];
  identityAccess11Items14: ListItem[];
  identityAccess11Items15: ListItem[];
  identityAccess11Items16: ListItem[];
  identityAccess11Items17: ListItem[];
  identityAccess11Items18: ListItem[];
  identityAccess11Items19: ListItem[];
  identityAccess11Items20: ListItem[];
  identityAccess11Items21: ListItem[];
  identityAccess11Items22: ListItem[];
  filesStorage13Items: ListItem[];
  filesStorage13Items2: ListItem[];
  filesStorage13Items3: ListItem[];
  filesStorage13Items4: ListItem[];
  filesStorage13Items5: ListItem[];
  filesStorage13Items6: ListItem[];
  filesStorage13Items7: ListItem[];
  filesStorage13Items8: ListItem[];
  filesStorage13Items9: ListItem[];
  filesStorage13Items10: ListItem[];
  filesStorage13Items11: ListItem[];
  filesStorage13Items12: ListItem[];
  filesStorage13Items13: ListItem[];
  filesStorage13Items14: ListItem[];
  filesStorage13Items15: ListItem[];
  filesStorage13Items16: ListItem[];
  filesStorage13Items17: ListItem[];
  filesStorage13Items18: ListItem[];
  filesStorage13Items19: ListItem[];
  filesStorage13Items20: ListItem[];
  filesStorage13Items21: ListItem[];
  filesStorage13Items22: ListItem[];
  filesStorage13Items23: ListItem[];
  filesStorage13Items24: ListItem[];
  filesStorage13Items25: ListItem[];
  filesStorage13Items26: ListItem[];
  documentRecordsManagement8: ListItem[];
  documentRecordsManagement82: ListItem[];
  documentRecordsManagement83: ListItem[];
  documentRecordsManagement84: ListItem[];
  documentRecordsManagement85: ListItem[];
  documentRecordsManagement86: ListItem[];
  documentRecordsManagement87: ListItem[];
  documentRecordsManagement88: ListItem[];
  documentRecordsManagement89: ListItem[];
  documentRecordsManagement810: ListItem[];
  documentRecordsManagement811: ListItem[];
  documentRecordsManagement812: ListItem[];
  documentRecordsManagement813: ListItem[];
  documentRecordsManagement814: ListItem[];
  documentRecordsManagement815: ListItem[];
  documentRecordsManagement816: ListItem[];
  emailCalendar8Items: ListItem[];
  emailCalendar8Items2: ListItem[];
  emailCalendar8Items3: ListItem[];
  emailCalendar8Items4: ListItem[];
  emailCalendar8Items5: ListItem[];
  emailCalendar8Items6: ListItem[];
  emailCalendar8Items7: ListItem[];
  emailCalendar8Items8: ListItem[];
  emailCalendar8Items9: ListItem[];
  emailCalendar8Items10: ListItem[];
  emailCalendar8Items11: ListItem[];
  emailCalendar8Items12: ListItem[];
  emailCalendar8Items13: ListItem[];
  emailCalendar8Items14: ListItem[];
  emailCalendar8Items15: ListItem[];
  emailCalendar8Items16: ListItem[];
  chatMeetingsCollaboration13: ListItem[];
  chatMeetingsCollaboration132: ListItem[];
  chatMeetingsCollaboration133: ListItem[];
  chatMeetingsCollaboration134: ListItem[];
  chatMeetingsCollaboration135: ListItem[];
  chatMeetingsCollaboration136: ListItem[];
  chatMeetingsCollaboration137: ListItem[];
  chatMeetingsCollaboration138: ListItem[];
  chatMeetingsCollaboration139: ListItem[];
  chatMeetingsCollaboration1310: ListItem[];
  chatMeetingsCollaboration1311: ListItem[];
  chatMeetingsCollaboration1312: ListItem[];
  chatMeetingsCollaboration1313: ListItem[];
  chatMeetingsCollaboration1314: ListItem[];
  chatMeetingsCollaboration1315: ListItem[];
  chatMeetingsCollaboration1316: ListItem[];
  chatMeetingsCollaboration1317: ListItem[];
  chatMeetingsCollaboration1318: ListItem[];
  chatMeetingsCollaboration1319: ListItem[];
  chatMeetingsCollaboration1320: ListItem[];
  chatMeetingsCollaboration1321: ListItem[];
  chatMeetingsCollaboration1322: ListItem[];
  chatMeetingsCollaboration1323: ListItem[];
  chatMeetingsCollaboration1324: ListItem[];
  chatMeetingsCollaboration1325: ListItem[];
  chatMeetingsCollaboration1326: ListItem[];
  serviceSupport8Items: ListItem[];
  serviceSupport8Items2: ListItem[];
  serviceSupport8Items3: ListItem[];
  serviceSupport8Items4: ListItem[];
  serviceSupport8Items5: ListItem[];
  serviceSupport8Items6: ListItem[];
  serviceSupport8Items7: ListItem[];
  serviceSupport8Items8: ListItem[];
  serviceSupport8Items9: ListItem[];
  serviceSupport8Items10: ListItem[];
  serviceSupport8Items11: ListItem[];
  serviceSupport8Items12: ListItem[];
  serviceSupport8Items13: ListItem[];
  serviceSupport8Items14: ListItem[];
  serviceSupport8Items15: ListItem[];
  serviceSupport8Items16: ListItem[];
  hrPayroll9Items: ListItem[];
  hrPayroll9Items2: ListItem[];
  hrPayroll9Items3: ListItem[];
  hrPayroll9Items4: ListItem[];
  hrPayroll9Items5: ListItem[];
  hrPayroll9Items6: ListItem[];
  hrPayroll9Items7: ListItem[];
  hrPayroll9Items8: ListItem[];
  hrPayroll9Items9: ListItem[];
  hrPayroll9Items10: ListItem[];
  hrPayroll9Items11: ListItem[];
  hrPayroll9Items12: ListItem[];
  hrPayroll9Items13: ListItem[];
  hrPayroll9Items14: ListItem[];
  hrPayroll9Items15: ListItem[];
  hrPayroll9Items16: ListItem[];
  hrPayroll9Items17: ListItem[];
  hrPayroll9Items18: ListItem[];
  erpFinance8Items: ListItem[];
  erpFinance8Items2: ListItem[];
  erpFinance8Items3: ListItem[];
  erpFinance8Items4: ListItem[];
  erpFinance8Items5: ListItem[];
  erpFinance8Items6: ListItem[];
  erpFinance8Items7: ListItem[];
  erpFinance8Items8: ListItem[];
  erpFinance8Items9: ListItem[];
  erpFinance8Items10: ListItem[];
  erpFinance8Items11: ListItem[];
  erpFinance8Items12: ListItem[];
  erpFinance8Items13: ListItem[];
  erpFinance8Items14: ListItem[];
  erpFinance8Items15: ListItem[];
  erpFinance8Items16: ListItem[];
  procurementContractsSignatures7: ListItem[];
  procurementContractsSignatures72: ListItem[];
  procurementContractsSignatures73: ListItem[];
  procurementContractsSignatures74: ListItem[];
  procurementContractsSignatures75: ListItem[];
  procurementContractsSignatures76: ListItem[];
  procurementContractsSignatures77: ListItem[];
  procurementContractsSignatures78: ListItem[];
  procurementContractsSignatures79: ListItem[];
  procurementContractsSignatures710: ListItem[];
  procurementContractsSignatures711: ListItem[];
  procurementContractsSignatures712: ListItem[];
  procurementContractsSignatures713: ListItem[];
  procurementContractsSignatures714: ListItem[];
  crmContactCentre8: ListItem[];
  crmContactCentre82: ListItem[];
  crmContactCentre83: ListItem[];
  crmContactCentre84: ListItem[];
  crmContactCentre85: ListItem[];
  crmContactCentre86: ListItem[];
  crmContactCentre87: ListItem[];
  crmContactCentre88: ListItem[];
  crmContactCentre89: ListItem[];
  crmContactCentre810: ListItem[];
  crmContactCentre811: ListItem[];
  crmContactCentre812: ListItem[];
  crmContactCentre813: ListItem[];
  crmContactCentre814: ListItem[];
  crmContactCentre815: ListItem[];
  crmContactCentre816: ListItem[];
  utilityOperationsBilling12: ListItem[];
  utilityOperationsBilling122: ListItem[];
  utilityOperationsBilling123: ListItem[];
  utilityOperationsBilling124: ListItem[];
  utilityOperationsBilling125: ListItem[];
  utilityOperationsBilling126: ListItem[];
  utilityOperationsBilling127: ListItem[];
  utilityOperationsBilling128: ListItem[];
  utilityOperationsBilling129: ListItem[];
  utilityOperationsBilling1210: ListItem[];
  utilityOperationsBilling1211: ListItem[];
  utilityOperationsBilling1212: ListItem[];
  utilityOperationsBilling1213: ListItem[];
  utilityOperationsBilling1214: ListItem[];
  utilityOperationsBilling1215: ListItem[];
  utilityOperationsBilling1216: ListItem[];
  utilityOperationsBilling1217: ListItem[];
  utilityOperationsBilling1218: ListItem[];
  utilityOperationsBilling1219: ListItem[];
  utilityOperationsBilling1220: ListItem[];
  utilityOperationsBilling1221: ListItem[];
  utilityOperationsBilling1222: ListItem[];
  utilityOperationsBilling1223: ListItem[];
  utilityOperationsBilling1224: ListItem[];
  databasesAnalytics13Items: ListItem[];
  databasesAnalytics13Items2: ListItem[];
  databasesAnalytics13Items3: ListItem[];
  databasesAnalytics13Items4: ListItem[];
  databasesAnalytics13Items5: ListItem[];
  databasesAnalytics13Items6: ListItem[];
  databasesAnalytics13Items7: ListItem[];
  databasesAnalytics13Items8: ListItem[];
  databasesAnalytics13Items9: ListItem[];
  databasesAnalytics13Items10: ListItem[];
  databasesAnalytics13Items11: ListItem[];
  databasesAnalytics13Items12: ListItem[];
  databasesAnalytics13Items13: ListItem[];
  databasesAnalytics13Items14: ListItem[];
  databasesAnalytics13Items15: ListItem[];
  databasesAnalytics13Items16: ListItem[];
  databasesAnalytics13Items17: ListItem[];
  databasesAnalytics13Items18: ListItem[];
  databasesAnalytics13Items19: ListItem[];
  databasesAnalytics13Items20: ListItem[];
  databasesAnalytics13Items21: ListItem[];
  databasesAnalytics13Items22: ListItem[];
  databasesAnalytics13Items23: ListItem[];
  databasesAnalytics13Items24: ListItem[];
  databasesAnalytics13Items25: ListItem[];
  databasesAnalytics13Items26: ListItem[];
  engineeringCode7Items: ListItem[];
  engineeringCode7Items2: ListItem[];
  engineeringCode7Items3: ListItem[];
  engineeringCode7Items4: ListItem[];
  engineeringCode7Items5: ListItem[];
  engineeringCode7Items6: ListItem[];
  engineeringCode7Items7: ListItem[];
  engineeringCode7Items8: ListItem[];
  engineeringCode7Items9: ListItem[];
  engineeringCode7Items10: ListItem[];
  engineeringCode7Items11: ListItem[];
  engineeringCode7Items12: ListItem[];
  engineeringCode7Items13: ListItem[];
  engineeringCode7Items14: ListItem[];
  securityMonitoring7Items: ListItem[];
  securityMonitoring7Items2: ListItem[];
  securityMonitoring7Items3: ListItem[];
  securityMonitoring7Items4: ListItem[];
  securityMonitoring7Items5: ListItem[];
  securityMonitoring7Items6: ListItem[];
  securityMonitoring7Items7: ListItem[];
  securityMonitoring7Items8: ListItem[];
  securityMonitoring7Items9: ListItem[];
  securityMonitoring7Items10: ListItem[];
  securityMonitoring7Items11: ListItem[];
  securityMonitoring7Items12: ListItem[];
  securityMonitoring7Items13: ListItem[];
  securityMonitoring7Items14: ListItem[];
  messagingNotifications5Items: ListItem[];
  messagingNotifications5Items2: ListItem[];
  messagingNotifications5Items3: ListItem[];
  messagingNotifications5Items4: ListItem[];
  messagingNotifications5Items5: ListItem[];
  messagingNotifications5Items6: ListItem[];
  messagingNotifications5Items7: ListItem[];
  messagingNotifications5Items8: ListItem[];
  messagingNotifications5Items9: ListItem[];
  messagingNotifications5Items10: ListItem[];
  paymentsPublicDigitalServices: ListItem[];
  paymentsPublicDigitalServices2: ListItem[];
  paymentsPublicDigitalServices3: ListItem[];
  paymentsPublicDigitalServices4: ListItem[];
  paymentsPublicDigitalServices5: ListItem[];
  paymentsPublicDigitalServices6: ListItem[];
  paymentsPublicDigitalServices7: ListItem[];
  paymentsPublicDigitalServices8: ListItem[];
  paymentsPublicDigitalServices9: ListItem[];
  paymentsPublicDigitalServices10: ListItem[];
  paymentsPublicDigitalServices11: ListItem[];
  paymentsPublicDigitalServices12: ListItem[];
  paymentsPublicDigitalServices13: ListItem[];
  paymentsPublicDigitalServices14: ListItem[];
  cloudPlatforms5Items: ListItem[];
  cloudPlatforms5Items2: ListItem[];
  cloudPlatforms5Items3: ListItem[];
  cloudPlatforms5Items4: ListItem[];
  cloudPlatforms5Items5: ListItem[];
  cloudPlatforms5Items6: ListItem[];
  cloudPlatforms5Items7: ListItem[];
  cloudPlatforms5Items8: ListItem[];
  cloudPlatforms5Items9: ListItem[];
  cloudPlatforms5Items10: ListItem[];
}

/** Everything Integrations › Approval queue shows apart from its tables. */
export interface ApprovalsSummary {
  saveCircularEOffice: string;
  sendSmsConsumerBadge: string;
  createTicketBadge: string;
  postBillAdjustmentRequest: string;
}

/** Editable settings on Integrations › Channels. */
export interface ChannelsSettings {
  lowBandwidthModeField: boolean;
  sameGuardrailsAuditEvery: boolean;
}

/** Everything Integrations › Channels shows apart from its tables. */
export interface ChannelsSummary {
  settings: ChannelsSettings;
}

/** A row of the "Channels" table on Integrations › Channels. */
export interface ChannelsRow {
  id: string;
  channel: string;
  how: string;
  assistants: string;
  users: string;
  status: string;
}

/** Everything Integrations › Portal automation shows apart from its tables. */
export interface AutomationSummary {
  ladderItems: ListItem[];
  ladderItems2: ListItem[];
  ladderItems3: ListItem[];
  ladderItems4: ListItem[];
  ladderItems5: ListItem[];
}

/** A row of the "Portal automation" table on Integrations › Portal automation. */
export interface AutomationRow {
  id: string;
  portal: string;
  flow: string;
  ladderLevel: number;
  runs: string;
  success: string;
  approverPerson: string;
  status: string;
}

/** A row of the "Custom MCP servers" table on Integrations › Custom MCP servers. */
export interface CustomRow {
  id: string;
  server: string;
  address: string;
  tools: string;
  review: string;
  available: string;
  health: string;
}
