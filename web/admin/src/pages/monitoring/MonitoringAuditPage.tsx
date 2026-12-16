// Monitoring & audit › Audit log (/monitoring/audit).
// Data: monitoring.listAudit, monitoring.siemStatus, monitoring.exportAction.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import type { AuditRow } from "../../api/types/monitoring";
import type { Column } from "../../components";
import {
  ActionButton,
  DataTable,
  FilterSelect,
  Inline,
  PageHeader,
  RichCell,
  SearchBox,
  Section,
} from "../../components";

const colsAudit: Column<AuditRow>[] = [
  { label: "Time", width: "13%", render: (r) => <RichCell text={r.time} /> },
  { label: "Actor", width: "20%", render: (r) => <RichCell text={r.actor} person={r.actor} /> },
  { label: "Event", width: "20%", render: (r) => <RichCell text={r.event} code /> },
  { label: "Target", width: "35%", render: (r) => <RichCell text={r.target} /> },
  { label: "IP", width: "12%", render: (r) => <RichCell note={r.ip} /> },
];

export default function MonitoringAuditPage() {
  const qAudit = useApiQuery(api.listAudit);
  return (
    <Section>
      <PageHeader
        title={"Audit log"}
        subtitle={
          "Every sign-in, admin change, tool call and decision. Kept 180 days in India, clocks synced to NIC time, sent to your security monitoring."
        }
        actions={
          <>
            <ActionButton ep={api.siemStatus} label={"SIEM status"} />
            <ActionButton ep={api.exportAction} label={"Export"} variant="primary" />
          </>
        }
      />
      <Inline>
        <SearchBox placeholder={"Search actor, event or target"} />
        <FilterSelect label={"Range"} options={["Last 7 days", "Last 30 days", "Last 180 days"]} />
      </Inline>
      <DataTable query={qAudit} columns={colsAudit} />
    </Section>
  );
}
