// Settings › Notifications (/settings/notifications): where each kind of admin alert goes.
// Each tick saves at once. Data: settings.listNotifications, settings.updateNotification.
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import * as api from "../../api/endpoints/settings";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { NotificationRow } from "../../api/types/settings";
import { Loadable, PageHeader, RowTable, Section, Text } from "../../components";

const CHANNELS = [["email", "Email"], ["teams", "Teams"], ["sms", "SMS"]] as const;

function Tick({ row, channel, label }: { row: NotificationRow; channel: (typeof CHANNELS)[number][0]; label: string }) {
  const send = useApiSend(api.updateNotification);
  return <Checkbox size="small" checked={row[channel]} disabled={send.pending} onChange={(_, v) => { send.send({ [channel]: v }, { params: { notificationId: row.id }, done: () => "Saved" }); }} slotProps={{ input: { "aria-label": `${row.event} ${label}` } }} />;
}

export default function SettingsNotificationsPage() {
  const q = useApiQuery(api.listNotifications);
  return (
    <Section>
      <PageHeader title="Notifications" subtitle="Where admin alerts go." />
      <Loadable query={q}>
        {(d) => (
          <Box sx={{ maxWidth: 860 }}>
            <RowTable
              rows={d.items}
              columns={[
                { label: "Event", width: "52%", render: (r) => <b style={{ fontSize: 13 }}>{r.event}</b> },
                ...CHANNELS.map(([key, label]) => ({ label, width: "16%", align: "right" as const, render: (r: NotificationRow) => <Tick row={r} channel={key} label={label} /> })),
              ]}
            />
            <Text muted>Each change saves at once. Critical platform alerts must keep at least one channel.</Text>
          </Box>
        )}
      </Loadable>
    </Section>
  );
}
