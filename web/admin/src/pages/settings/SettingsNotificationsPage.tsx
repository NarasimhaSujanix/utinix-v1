// Settings › Notifications (/settings/notifications).
// Data: settings.listNotifications, settings.updateNotification, settings.save2.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/settings";
import { useApiQuery } from "../../api/hooks";
import type { NotificationsRow } from "../../api/types/settings";
import type { Column } from "../../components";
import { ActionButton, DataTable, PageHeader, RichCell, Section, SettingCheck } from "../../components";

const colsNotifications: Column<NotificationsRow>[] = [
  { label: "Event", width: "52%", render: (r) => <RichCell text={r.event} /> },
  {
    label: "Email",
    width: "16%",
    align: "right",
    render: (r) => (
      <SettingCheck ep={api.updateNotification} params={{ id: r.id }} field="email" value={r.email} label={"Email"} />
    ),
  },
  {
    label: "Teams",
    width: "16%",
    align: "right",
    render: (r) => (
      <SettingCheck ep={api.updateNotification} params={{ id: r.id }} field="teams" value={r.teams} label={"Teams"} />
    ),
  },
  {
    label: "SMS",
    width: "16%",
    align: "right",
    render: (r) => (
      <SettingCheck ep={api.updateNotification} params={{ id: r.id }} field="sms" value={r.sms} label={"SMS"} />
    ),
  },
];

export default function SettingsNotificationsPage() {
  const qNotifications = useApiQuery(api.listNotifications);
  return (
    <Section>
      <PageHeader title={"Notifications"} subtitle={"Where admin alerts go."} />
      <DataTable query={qNotifications} columns={colsNotifications} />
      <ActionButton ep={api.save2} label={"Save"} variant="primary" />
    </Section>
  );
}
