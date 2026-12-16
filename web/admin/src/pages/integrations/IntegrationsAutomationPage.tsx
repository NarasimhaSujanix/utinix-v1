// Integrations › Portal automation (/integrations/automation).
// Data: integrations.getAutomationSummary, integrations.listAutomation, integrations.recordProcedure.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/integrations";
import { useApiQuery } from "../../api/hooks";
import type { AutomationRow } from "../../api/types/integrations";
import type { Column } from "../../components";
import {
  ActionButton,
  Columns,
  DataTable,
  ItemList,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  Text,
} from "../../components";

const colsAutomation: Column<AutomationRow>[] = [
  { label: "Portal", width: "22%", render: (r) => <RichCell text={r.portal} bold /> },
  { label: "Flow", width: "26%", render: (r) => <RichCell text={r.flow} /> },
  { label: "Ladder", width: "16%", render: (r) => <RichCell level={r.ladderLevel} /> },
  { label: "Runs", width: "8%", align: "right", render: (r) => <RichCell text={r.runs} /> },
  { label: "Success", width: "9%", align: "right", render: (r) => <RichCell text={r.success} /> },
  { label: "Approver", width: "9%", render: (r) => <RichCell person={r.approverPerson} /> },
  { label: "Status", width: "10%", render: (r) => <RichCell status={r.status} /> },
];

export default function IntegrationsAutomationPage() {
  const summary = useApiQuery(api.getAutomationSummary);
  const qAutomation = useApiQuery(api.listAutomation);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Portal automation"}
              subtitle={
                "Systems with no API, automated through approved procedures. Each flow climbs a five-step ladder – a trained agent only as a last resort."
              }
              actions={
                <>
                  <ActionButton ep={api.recordProcedure} label={"Record a procedure"} variant="primary" />
                </>
              }
            />
            <Panel title={"The ladder"}>
              <Columns cols={4}>
                <ItemList items={d.ladderItems} />
                <ItemList items={d.ladderItems2} />
                <ItemList items={d.ladderItems3} />
                <ItemList items={d.ladderItems4} />
                <ItemList items={d.ladderItems5} />
              </Columns>
            </Panel>
            <DataTable query={qAutomation} columns={colsAutomation} />
            <Text muted>
              {
                "Each flow uses one low-privilege account per application, on an isolated machine. Every submit, update, payment or delete waits for a person."
              }
            </Text>
          </>
        )}
      </Loadable>
    </Section>
  );
}
