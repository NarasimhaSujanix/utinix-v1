// Users & access › Admin roles (/access/roles).
// Data: access.listRoles, access.assignRole.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { RolesRow } from "../../api/types/access";
import type { Column } from "../../components";
import { ActionButton, Callout, DataTable, PageHeader, RichCell, Section, Text } from "../../components";

const colsRoles: Column<RolesRow>[] = [
  { label: "Role", width: "22%", render: (r) => <RichCell text={r.role} note={r.roleNote} bold /> },
  { label: "People", width: "8%", align: "right", render: (r) => <RichCell text={r.people} /> },
  { label: "Manage platform", width: "10%", align: "right", render: (r) => <RichCell note={r.managePlatform} /> },
  { label: "Manage users", width: "10%", align: "right", render: (r) => <RichCell note={r.manageUsers} /> },
  { label: "Edit guardrails", width: "10%", align: "right", render: (r) => <RichCell note={r.editGuardrails} /> },
  { label: "Edit assistants", width: "10%", align: "right", render: (r) => <RichCell note={r.editAssistants} /> },
  { label: "Edit knowledge", width: "10%", align: "right", render: (r) => <RichCell note={r.editKnowledge} /> },
  { label: "View dashboards", width: "10%", align: "right", render: (r) => <RichCell note={r.viewDashboards} /> },
  { label: "View audit log", width: "10%", align: "right", render: (r) => <RichCell note={r.viewAuditLog} /> },
];

export default function AccessRolesPage() {
  const qRoles = useApiQuery(api.listRoles);
  return (
    <Section>
      <PageHeader
        title={"Admin roles"}
        subtitle={
          "Separate roles for platform admins, assistant owners and auditors. Nobody needs full admin to do their job."
        }
        actions={
          <>
            <ActionButton ep={api.assignRole} label={"Assign a role"} variant="primary" />
          </>
        }
      />
      <DataTable query={qRoles} columns={colsRoles} />
      <Callout>
        <Text>
          {
            "Auditors can read every log and trace but cannot change settings. Admin actions themselves are recorded in the audit log."
          }
        </Text>
      </Callout>
    </Section>
  );
}
