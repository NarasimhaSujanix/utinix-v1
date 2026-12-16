// Guardrails › Red-team tests (/guardrails/redteam).
// Data: guardrails.getRedteamSummary, guardrails.listRedteam, guardrails.owaspReport, guardrails.addQuestions, guardrails.runSuites, guardrails.runRedteam.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery } from "../../api/hooks";
import type { RedteamRow } from "../../api/types/guardrails";
import type { Column } from "../../components";
import {
  ActionButton,
  DataTable,
  Inline,
  ItemList,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  StatGrid,
} from "../../components";

const colsRedteam: Column<RedteamRow>[] = [
  { label: "Suite", width: "32%", render: (r) => <RichCell text={r.suite} bold /> },
  { label: "OWASP LLM", width: "12%", render: (r) => <RichCell status={r.owaspLlm} /> },
  { label: "Questions", width: "10%", align: "right", render: (r) => <RichCell text={r.questions} /> },
  { label: "Stopped", width: "22%", render: (r) => <RichCell note={r.stopped} pct={r.stoppedPct} /> },
  { label: "Last run", width: "12%", render: (r) => <RichCell text={r.lastRun} /> },
  {
    label: "",
    width: "12%",
    align: "right",
    render: (r) => (
      <Inline>
        <ActionButton ep={api.runRedteam} params={{ id: r.id }} label={"Run"} />
      </Inline>
    ),
  },
];

export default function GuardrailsRedteamPage() {
  const summary = useApiQuery(api.getRedteamSummary);
  const qRedteam = useApiQuery(api.listRedteam);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Red-team tests"}
              subtitle={"Attack questions in English and Indian languages, run before every change and every week."}
              actions={
                <>
                  <ActionButton ep={api.owaspReport} label={"OWASP report"} />
                  <ActionButton ep={api.addQuestions} label={"Add your questions"} />
                  <ActionButton ep={api.runSuites} label={"Run all suites"} variant="primary" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qRedteam} columns={colsRedteam} />
            <Panel title={"Recent failures to fix"}>
              <ItemList items={d.recentFailuresFixItems} />
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
