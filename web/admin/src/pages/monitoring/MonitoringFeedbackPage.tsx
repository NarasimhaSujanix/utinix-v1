// Monitoring & audit › Staff feedback (/monitoring/feedback): thumbs-down with a reason, for the
// assistant owner to close or turn into a test question.
// Data: monitoring.getFeedback, monitoring.feedbackAction.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { Loadable, NavButton, PageHeader, PersonAvatar, RowTable, Section, StatGrid, StatusChip, Text } from "../../components";

export default function MonitoringFeedbackPage() {
  const q = useApiQuery(api.getFeedback);
  const send = useApiSend(api.feedbackAction);
  return (
    <Section>
      <PageHeader title="Staff feedback" subtitle="Every answer can be rated. Thumbs-down with a reason comes here for the assistant owner." />
      <Loadable query={q}>
        {(d) => (
          <>
            <StatGrid stats={d.stats} />
            <RowTable
              rows={d.items}
              columns={[
                { label: "Assistant", width: "18%", render: (f) => <b style={{ fontSize: 13 }}>{f.assistant}</b> },
                { label: "Comment", width: "30%", render: (f) => <Text>{f.comment}</Text> },
                { label: "Reason", width: "12%", render: (f) => <StatusChip label={f.reason} tone="mut" /> },
                { label: "From", width: "12%", render: (f) => <Box sx={{ display: "flex", gap: 1, alignItems: "center", fontSize: 13 }}><PersonAvatar name={f.from} size={24} />{f.from.split(" ")[0]}</Box> },
                { label: "When", width: "8%", render: (f) => <Text>{f.when}</Text> },
                {
                  label: "", width: "20%", align: "right",
                  render: (f) => (f.status === "Open" ? (
                    <Box sx={{ display: "flex", gap: 0.5, justifyContent: "flex-end" }}>
                      <Button size="small" onClick={() => { send.send({ action: "close" }, { params: { feedbackId: f.id }, done: (r) => r.message }); }}>Close</Button>
                      <NavButton to="/quality/testsets" label="Add to tests" />
                    </Box>
                  ) : <StatusChip label={f.status} tone="ok" />),
                },
              ]}
            />
          </>
        )}
      </Loadable>
    </Section>
  );
}
