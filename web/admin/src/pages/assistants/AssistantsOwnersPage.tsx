// Assistants › Owner changes (/assistants/owners).
// Data: assistants.getOwnersSummary, assistants.listWaiting, assistants.listPublishedOwners, assistants.listOwnersCanChange, assistants.updateOwnersCanChange, assistants.declineWaiting, assistants.approveWaiting.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/assistants";
import { useApiQuery } from "../../api/hooks";
import type { OwnersCanChangeRow, PublishedOwnersRow, WaitingRow } from "../../api/types/assistants";
import type { Column } from "../../components";
import {
  ActionButton,
  DataTable,
  Heading,
  Inline,
  Loadable,
  PageHeader,
  PageTabs,
  RichCell,
  Section,
  SettingSwitch,
  StatGrid,
  Text,
} from "../../components";

const colsWaiting: Column<WaitingRow>[] = [
  { label: "Assistant", width: "20%", render: (r) => <RichCell text={r.assistant} to={r.assistantLink} /> },
  { label: "Owner", width: "16%", render: (r) => <RichCell text={r.owner} person={r.owner} to={r.ownerLink} /> },
  { label: "Change", width: "34%", render: (r) => <RichCell text={r.change} note={r.changeNote} /> },
  { label: "Kind", width: "14%", render: (r) => <RichCell status={r.kind} /> },
  {
    label: "",
    width: "16%",
    align: "right",
    render: (r) => (
      <Inline>
        <ActionButton ep={api.declineWaiting} params={{ id: r.id }} label={"Decline"} />
        <ActionButton ep={api.approveWaiting} params={{ id: r.id }} label={"Approve"} variant="primary" />
      </Inline>
    ),
  },
];

const colsPublishedOwners: Column<PublishedOwnersRow>[] = [
  { label: "Assistant", width: "20%", render: (r) => <RichCell text={r.assistant} to={r.assistantLink} /> },
  { label: "Owner", width: "16%", render: (r) => <RichCell text={r.owner} person={r.owner} to={r.ownerLink} /> },
  { label: "Change", width: "38%", render: (r) => <RichCell text={r.change} note={r.changeNote} /> },
  { label: "Release check", width: "14%", render: (r) => <RichCell text={r.releaseCheck} /> },
  { label: "When", width: "12%", render: (r) => <RichCell note={r.when} /> },
];

const colsOwnersCanChange: Column<OwnersCanChangeRow>[] = [
  { label: "Change", width: "52%", render: (r) => <RichCell text={r.change} /> },
  {
    label: "Owner can make it",
    width: "24%",
    render: (r) => (
      <SettingSwitch
        ep={api.updateOwnersCanChange}
        params={{ id: r.id }}
        field="ownerCanMake"
        value={r.ownerCanMake}
        label={"Owner can make it"}
      />
    ),
  },
  {
    label: "Goes live without IT",
    width: "24%",
    render: (r) => (
      <SettingSwitch
        ep={api.updateOwnersCanChange}
        params={{ id: r.id }}
        field="goesLiveWithout"
        value={r.goesLiveWithout}
        label={"Goes live without IT"}
      />
    ),
  },
];

export default function AssistantsOwnersPage() {
  const summary = useApiQuery(api.getOwnersSummary);
  const qWaiting = useApiQuery(api.listWaiting);
  const qPublishedOwners = useApiQuery(api.listPublishedOwners);
  const qOwnersCanChange = useApiQuery(api.listOwnersCanChange);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Assistants"}
              subtitle={
                "Each ready-made assistant has an owner who changes it from the workspace. Here is what they changed, and what waits for IT."
              }
            />
            <PageTabs
              tabs={[
                { label: "Library", to: "/assistants" },
                { label: "Staff-built", to: "/assistants/staff", badge: "6" },
                { label: "Owner changes", to: "/assistants/owners", badge: "3" },
              ]}
            />
            <StatGrid stats={d.stats} />
            <Heading>{"Waiting for IT"}</Heading>
            <DataTable query={qWaiting} columns={colsWaiting} />
            <Heading>{"Published by owners"}</Heading>
            <DataTable query={qPublishedOwners} columns={colsPublishedOwners} />
            <Heading>{"What owners can change"}</Heading>
            <DataTable query={qOwnersCanChange} columns={colsOwnersCanChange} />
            <Text muted>
              {
                "Every owner change still passes the release gate in Proof. Guardrails, citations and model limits can never be changed by owners."
              }
            </Text>
          </>
        )}
      </Loadable>
    </Section>
  );
}
