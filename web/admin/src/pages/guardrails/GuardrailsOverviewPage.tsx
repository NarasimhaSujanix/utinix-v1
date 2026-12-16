// Guardrails › Overview (/guardrails/overview).
// Data: guardrails.getOverviewSummary, guardrails.listLatestDecisions.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery } from "../../api/hooks";
import type { LatestDecisionsRow } from "../../api/types/guardrails";
import type { Column } from "../../components";
import {
  Breakdown,
  Columns,
  DataTable,
  Heading,
  ItemList,
  Loadable,
  NavButton,
  NavLink,
  PageHeader,
  Panel,
  RichCell,
  Section,
  Split,
  StatGrid,
  StatusChip,
  Text,
} from "../../components";

const colsLatestDecisions: Column<LatestDecisionsRow>[] = [
  { label: "Time", width: "9%", render: (r) => <RichCell text={r.time} /> },
  { label: "Request", width: "11%", render: (r) => <RichCell text={r.request} code /> },
  { label: "Assistant", width: "18%", render: (r) => <RichCell text={r.assistant} /> },
  { label: "Asked from", width: "15%", render: (r) => <RichCell note={r.asked} /> },
  { label: "Check", width: "17%", render: (r) => <RichCell text={r.check} /> },
  { label: "Decision", width: "9%", render: (r) => <RichCell status={r.decision} /> },
  { label: "Reason", width: "21%", render: (r) => <RichCell text={r.reason} /> },
];

export default function GuardrailsOverviewPage() {
  const summary = useApiQuery(api.getOverviewSummary);
  const qLatestDecisions = useApiQuery(api.listLatestDecisions);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Guardrails"}
              subtitle={
                "Executable controls around the model: every question and every answer, checked, logged and tested."
              }
              actions={
                <>
                  <NavButton to={"/guardrails/redteam"} label={"Run red-team suite"} />
                  <NavButton to={"/guardrails/checks"} label={"Configure checks"} variant="primary" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <Columns cols={4}>
              <Panel
                title={"Input checks"}
                aside={
                  <>
                    <StatusChip label={d.inputChecksBadge} />
                  </>
                }
              >
                <Text muted>{"On the question"}</Text>
                <ItemList items={d.inputChecksItems} />
              </Panel>
              <Panel
                title={"Passage scan"}
                aside={
                  <>
                    <StatusChip label={d.passageScanBadge} />
                  </>
                }
              >
                <Text muted>{"On retrieved documents"}</Text>
                <ItemList items={d.passageScanItems} />
              </Panel>
              <Panel
                title={"Dialog rails"}
                aside={
                  <>
                    <StatusChip label={d.dialogRailsBadge} />
                  </>
                }
              >
                <Text muted>{"Across the conversation"}</Text>
                <ItemList items={d.dialogRailsItems} />
              </Panel>
              <Panel
                title={"Tool checks"}
                aside={
                  <>
                    <StatusChip label={d.toolChecksBadge} />
                  </>
                }
              >
                <Text muted>{"On every tool call"}</Text>
                <ItemList items={d.toolChecksItems} />
              </Panel>
              <Panel
                title={"Output checks"}
                aside={
                  <>
                    <StatusChip label={d.outputChecksBadge} />
                  </>
                }
              >
                <Text muted>{"On the answer"}</Text>
                <ItemList items={d.outputChecksItems} />
              </Panel>
            </Columns>
            <Split>
              <Section dense>
                <Heading
                  aside={
                    <>
                      <NavLink to={"/guardrails/decisions"}>{"Decision log"}</NavLink>
                    </>
                  }
                >
                  {"Latest decisions"}
                </Heading>
                <DataTable query={qLatestDecisions} columns={colsLatestDecisions} />
              </Section>
              <Section dense>
                <Panel title={"Decisions today"}>
                  <Breakdown items={d.decisionsToday} />
                  <Text muted>{"Every decision is logged with the rule, version, reason and request ID."}</Text>
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
