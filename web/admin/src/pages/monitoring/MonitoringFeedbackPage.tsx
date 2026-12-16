// Monitoring & audit › Staff feedback (/monitoring/feedback).
// Data: monitoring.getFeedbackSummary, monitoring.listFeedback.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import type { FeedbackRow } from "../../api/types/monitoring";
import type { Column } from "../../components";
import { DataTable, Loadable, PageHeader, RichCell, Section, StatGrid } from "../../components";

const colsFeedback: Column<FeedbackRow>[] = [
  { label: "Assistant", width: "22%", render: (r) => <RichCell text={r.assistant} bold /> },
  { label: "Comment", width: "38%", render: (r) => <RichCell text={r.comment} /> },
  { label: "Reason", width: "14%", render: (r) => <RichCell status={r.reason} /> },
  { label: "From", width: "14%", render: (r) => <RichCell text={r.from} person={r.fromPerson} /> },
  { label: "When", width: "12%", render: (r) => <RichCell text={r.when} /> },
];

export default function MonitoringFeedbackPage() {
  const summary = useApiQuery(api.getFeedbackSummary);
  const qFeedback = useApiQuery(api.listFeedback);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Staff feedback"}
              subtitle={"Every answer can be rated. Thumbs-down with a reason comes here for the assistant owner."}
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qFeedback} columns={colsFeedback} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
