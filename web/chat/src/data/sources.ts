import type { Source } from "services/api/types";
import { hoursAgo } from "lib/time";
import { refSources } from "data/refSources";

const baseSources: Source[] = [
  { id: "s1", title: "billing_db.monthly_reads", kind: "db-table", via: "Billing DB", excerpt: "consumer_no, division, read_at, units, ocr_confidence · 2,48,31,906 rows · filtered to read_month = 2026-11 and units = 0", accessOk: true, retrievedAt: hoursAgo(2) },
  { id: "s2", title: "Meter Reading SOP v3.pdf · p. 14", kind: "pdf-project", via: "Project knowledge", excerpt: "“Where three consecutive readings record zero consumption, the section office shall schedule a field verification visit within 7 days.”", accessOk: true, retrievedAt: hoursAgo(2) },
  { id: "s3", title: "HHD_Vendor_SLA_2026.pdf · p. 6", kind: "pdf-attached", via: "Upload", excerpt: "“The Service Provider shall ensure 99.5% availability of the synchronisation service measured monthly.”", accessOk: true, retrievedAt: hoursAgo(26) },
  { id: "s4", title: "HHD_Vendor_SLA_2026.pdf · p. 11", kind: "pdf-attached", via: "Upload", excerpt: "“…a penalty of 0.5% of the monthly fee per hour of breach, subject to a maximum of 10% of the monthly fee.”", accessOk: true, retrievedAt: hoursAgo(26) },
  { id: "s5", title: "PMO weekly report – week 46.docx", kind: "sharepoint-doc", via: "SharePoint", excerpt: "Complaint analysis: 61% related to billing during the switch-over month; meter faults 14%.", accessOk: true, retrievedAt: hoursAgo(70) },
  { id: "s6", title: "crm.complaints (pilot feeders)", kind: "db-table", via: "Billing DB", excerpt: "3,412 complaints tagged smart_meter_pilot between Jun and Nov 2026.", accessOk: true, retrievedAt: hoursAgo(70) },
  { id: "s7", title: "Vendor MIS – installations.xlsx", kind: "sharepoint-doc", via: "SharePoint", excerpt: "Rework rate by vendor: V1 3.1%, V2 8.7%, V3 14.2%.", accessOk: true, retrievedAt: hoursAgo(70) },
  { id: "s8", title: "Tariff Order 2026-27.pdf · p. 88", kind: "pdf-project", via: "Project knowledge", excerpt: "“Meter reading shall be undertaken at intervals not exceeding thirty days.”", accessOk: true, retrievedAt: hoursAgo(50) },
  { id: "s9", title: "HR Circular C-17/2025 · p. 2", kind: "knowledge-article", via: "HR rules and circulars", excerpt: "“Women employees engaged through contractors shall be allowed maternity leave of 26 weeks with full wages for the first two children.”", accessOk: true, retrievedAt: hoursAgo(1) },
  { id: "s10", title: "HR Leave Rules 2024 · Cl. 11.2", kind: "knowledge-article", via: "HR rules and circulars", excerpt: "Earned leave: 30 days a year for regular staff, 15 days for contract staff; accumulation up to 300 days.", accessOk: true, retrievedAt: hoursAgo(1) },
  { id: "s11", title: "Safety Manual 2023 · §7.2", kind: "knowledge-article", via: "Safety manuals and SOPs", excerpt: "“No work shall commence on any HT line unless a Permit to Work has been issued and the line has been isolated, tested dead and earthed at both ends.”", accessOk: true, retrievedAt: hoursAgo(3) },
  { id: "s12", title: "Tariff Order 2026-27 · Table 3", kind: "pdf-project", via: "Tariff orders and supply code", excerpt: "LT-D fixed charge: up to 2 kW ₹30/kW/month; 2–5 kW ₹40/kW/month; above 5 kW ₹60/kW/month on the full sanctioned load.", accessOk: true, retrievedAt: hoursAgo(4) },
];

export const sources: Source[] = [...baseSources, ...refSources];

export const sourceById = (id: string): Source | undefined =>
  sources.find((s) => s.id === id);
