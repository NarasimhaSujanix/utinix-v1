// Users & access › Sessions & devices (/access/sessions).
// Data: access.getSessionsSummary, access.listSessions, access.endHighRiskSessions, access.endSession.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { SessionsRow } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  Callout,
  DataTable,
  Inline,
  ItemList,
  Loadable,
  NavButton,
  PageHeader,
  Panel,
  RichCell,
  Section,
  StatGrid,
  Text,
} from "../../components";

const colsSessions: Column<SessionsRow>[] = [
  { label: "Person", width: "19%", render: (r) => <RichCell text={r.person} note={r.personNote} person={r.person} /> },
  { label: "App", width: "13%", render: (r) => <RichCell text={r.app} /> },
  { label: "Device", width: "18%", render: (r) => <RichCell text={r.device} /> },
  { label: "Network", width: "14%", render: (r) => <RichCell text={r.network} /> },
  { label: "Place", width: "11%", render: (r) => <RichCell text={r.place} /> },
  { label: "For", width: "7%", render: (r) => <RichCell text={r.for} /> },
  { label: "Risk", width: "8%", render: (r) => <RichCell status={r.risk} /> },
  {
    label: "",
    width: "10%",
    align: "right",
    render: (r) => (
      <Inline>
        <ActionButton ep={api.endSession} params={{ id: r.id }} label={"End"} />
      </Inline>
    ),
  },
];

export default function AccessSessionsPage() {
  const summary = useApiQuery(api.getSessionsSummary);
  const qSessions = useApiQuery(api.listSessions);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Sessions & devices"}
              subtitle={
                "Everyone signed in right now, from where and on what. End any session; risky ones are flagged."
              }
              actions={
                <>
                  <ActionButton ep={api.endHighRiskSessions} label={"End high-risk sessions"} variant="danger" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qSessions} columns={colsSessions} />
            <Callout severity="error">
              <Text bold>{"Deepa Nayak"}</Text>{" "}
              <Text>
                {
                  "signed in from Singapore on a personal laptop. Sign-in policy allows India only for local accounts; this session was let through by a temporary exception that ends today."
                }
              </Text>
            </Callout>
            <Panel>
              <ItemList items={d.items} />
              <Inline>
                <Text bold>{"Idle sign-out"}</Text>
                <Text muted>{"Workspace 8 h · admin console 30 min · vendor portal 1 h"}</Text>
                <NavButton to={"/access/signin"} label={"Change"} />
              </Inline>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
