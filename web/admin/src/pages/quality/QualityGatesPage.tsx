// Testing & release › Release gates (/quality/gates).
// Data: quality.getGatesSummary, quality.listGates, quality.editGate.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/quality";
import { useApiQuery } from "../../api/hooks";
import type { GatesRow } from "../../api/types/quality";
import type { Column } from "../../components";
import { ActionButton, DataTable, ItemList, Loadable, PageHeader, Panel, RichCell, Section } from "../../components";

const colsGates: Column<GatesRow>[] = [
  { label: "Assistant", width: "20%", render: (r) => <RichCell text={r.assistant} bold /> },
  { label: "Version", width: "8%", render: (r) => <RichCell text={r.version} code /> },
  { label: "Hit", width: "8%", align: "right", render: (r) => <RichCell text={r.hit} /> },
  { label: "Faithful", width: "9%", align: "right", render: (r) => <RichCell text={r.faithful} /> },
  { label: "Correct", width: "9%", align: "right", render: (r) => <RichCell text={r.correct} /> },
  { label: "Refusals", width: "9%", align: "right", render: (r) => <RichCell text={r.refusals} /> },
  { label: "Leaks", width: "7%", align: "right", render: (r) => <RichCell text={r.leaks} /> },
  { label: "Safety", width: "8%", align: "right", render: (r) => <RichCell text={r.safety} /> },
  { label: "p95", width: "8%", align: "right", render: (r) => <RichCell text={r.p95} /> },
  { label: "Gate", width: "14%", render: (r) => <RichCell status={r.gate} /> },
];

export default function QualityGatesPage() {
  const summary = useApiQuery(api.getGatesSummary);
  const qGates = useApiQuery(api.listGates);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Release gates"}
              subtitle={"Nothing goes live until it passes your own test, on questions your experts approved."}
              actions={
                <>
                  <ActionButton ep={api.editGate} label={"Edit gate"} />
                </>
              }
            />
            <Panel title={"Current gate (all assistants)"}>
              <ItemList items={d.currentGateAssistantsItems} />
            </Panel>
            <DataTable query={qGates} columns={colsGates} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
