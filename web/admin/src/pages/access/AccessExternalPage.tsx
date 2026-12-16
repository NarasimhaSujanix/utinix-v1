// Users & access › External activity (/access/external).
// Data: access.getExternalSummary, access.listFlagged, access.listVendorActivity, access.exportAction, access.viewFlagged, access.closeFlagged.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { FlaggedRow, VendorActivityRow } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  Breakdown,
  DataTable,
  Heading,
  Inline,
  KeyValues,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  Split,
  StatGrid,
  Text,
} from "../../components";

const colsFlagged: Column<FlaggedRow>[] = [
  { label: "Ref", width: "10%", render: (r) => <RichCell text={r.ref} code /> },
  { label: "Channel", width: "14%", render: (r) => <RichCell text={r.channel} /> },
  { label: "What happened", width: "34%", render: (r) => <RichCell text={r.happened} /> },
  { label: "What Utinix did", width: "24%", render: (r) => <RichCell text={r.utinixDid} /> },
  {
    label: "",
    width: "18%",
    align: "right",
    render: (r) => (
      <Inline>
        <ActionButton ep={api.viewFlagged} params={{ id: r.id }} label={"View"} />
        <ActionButton ep={api.closeFlagged} params={{ id: r.id }} label={"Close"} />
      </Inline>
    ),
  },
];

const colsVendorActivity: Column<VendorActivityRow>[] = [
  { label: "Organisation", width: "32%", render: (r) => <RichCell text={r.organisation} to={r.to} /> },
  { label: "People active", width: "14%", align: "right", render: (r) => <RichCell text={r.peopleActive} /> },
  { label: "Questions", width: "13%", align: "right", render: (r) => <RichCell text={r.questions} /> },
  { label: "Blocked", width: "12%", align: "right", render: (r) => <RichCell text={r.blocked} /> },
  { label: "Budget used", width: "29%", render: (r) => <RichCell note={r.budgetUsed} pct={r.budgetUsedPct} /> },
];

export default function AccessExternalPage() {
  const summary = useApiQuery(api.getExternalSummary);
  const qFlagged = useApiQuery(api.listFlagged);
  const qVendorActivity = useApiQuery(api.listVendorActivity);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"External activity"}
              subtitle={
                "What vendors and consumers are doing, and anything that looks wrong. Personal data is masked here."
              }
              actions={
                <>
                  <ActionButton ep={api.exportAction} label={"Export"} />
                </>
              }
            />
            <Heading>{"Today"}</Heading>
            <StatGrid stats={d.stats} />
            <Split>
              <Section dense>
                <Heading>{"Flagged"}</Heading>
                <DataTable query={qFlagged} columns={colsFlagged} />
                <Heading>{"Vendor activity"}</Heading>
                <DataTable query={qVendorActivity} columns={colsVendorActivity} />
              </Section>
              <Section dense>
                <Panel title={"What consumers ask about"}>
                  <Breakdown items={d.consumersAskAbout} />
                </Panel>
                <Panel title={"Consumer conversations"}>
                  <KeyValues items={d.consumerConversationsDetails} />
                </Panel>
                <Panel title={"Rules that raise a flag"}>
                  <Text>{"Asking for another account’s data"}</Text>
                  <Text>{"Hidden instructions in a message"}</Text>
                  <Text>{"Abuse or threats"}</Text>
                  <Text>{"Repeated wrong one-time codes"}</Text>
                  <Text>{"A vendor viewing far more than usual"}</Text>
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
