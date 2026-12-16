// Users & access › Users (/access/users).
// Data: access.getUsersSummary, access.updateUsersSettings, access.listUsers, access.importCsv, access.inviteDirectory, access.createUser.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { UsersRow } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  DataTable,
  Loadable,
  PageHeader,
  RichCell,
  Section,
  SettingInput,
  SettingRow,
  SettingSelect,
  StatGrid,
  Text,
} from "../../components";

const colsUsers: Column<UsersRow>[] = [
  {
    label: "Name",
    width: "25%",
    render: (r) => <RichCell text={r.name} note={r.nameNote} person={r.name} to={r.to} />,
  },
  { label: "Department", width: "12%", render: (r) => <RichCell text={r.department} /> },
  { label: "Office", width: "13%", render: (r) => <RichCell text={r.office} note={r.officeNote} /> },
  { label: "Source", width: "12%", render: (r) => <RichCell note={r.sourceNote} status={r.source} /> },
  { label: "Role", width: "12%", render: (r) => <RichCell text={r.role} /> },
  { label: "Last active", width: "10%", render: (r) => <RichCell text={r.lastActive} /> },
  { label: "Status", width: "9%", render: (r) => <RichCell status={r.status} /> },
  { label: "MFA", width: "7%", render: (r) => <RichCell trend={r.mfaTrend} /> },
];

export default function AccessUsersPage() {
  const summary = useApiQuery(api.getUsersSummary);
  const qUsers = useApiQuery(api.listUsers);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Users"}
              subtitle={
                "Staff from your directory, plus local accounts for people who have no office account. Vendors and consumers are under External users."
              }
              actions={
                <>
                  <ActionButton ep={api.importCsv} label={"Import CSV"} />
                  <ActionButton ep={api.inviteDirectory} label={"Invite from directory"} />
                  <ActionButton ep={api.createUser} label={"Create user"} variant="primary" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <SettingRow label={"All Active Invited Suspended"}>
              <SettingInput
                ep={api.updateUsersSettings}
                field="activeInvitedSuspended"
                value={d.settings.activeInvitedSuspended}
                label={"All Active Invited Suspended"}
                placeholder={"Search name, email, office or group"}
              />
              <SettingSelect
                ep={api.updateUsersSettings}
                field="activeInvitedSuspended2"
                value={d.settings.activeInvitedSuspended2}
                label={"All Active Invited Suspended 2"}
                options={["All sources", "Directory", "Local accounts"]}
              />
            </SettingRow>
            <DataTable query={qUsers} columns={colsUsers} />
            <Text muted>
              {
                "Showing 15 sample users. Directory fields come from Entra ID and Active Directory; local accounts are managed here."
              }
            </Text>
          </>
        )}
      </Loadable>
    </Section>
  );
}
