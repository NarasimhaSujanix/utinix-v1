// Monitoring & audit › Traces (/monitoring/traces).
// Data: monitoring.getTracesSummary, monitoring.find.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Inline,
  Loadable,
  PageHeader,
  Panel,
  SearchBox,
  Section,
  StatusChip,
  Text,
  TraceWaterfall,
} from "../../components";

export default function MonitoringTracesPage() {
  const summary = useApiQuery(api.getTracesSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Traces"}
              subtitle={"Exactly why an answer came out the way it did – every step, source and check."}
            />
            <Inline>
              <SearchBox placeholder={"Paste a request ID, e.g. req_8f21c0"} />
              <ActionButton ep={api.find} label={"Find"} />
            </Inline>
            <Panel
              title={"req_8f21c0 · Bill Explainer"}
              aside={
                <>
                  <StatusChip label={d.req8f21c0BillExplainer} />
                  <Text muted>{"Dec 11, 14:31:08 · 2.38 s · Commercial · Section Office 4"}</Text>
                </>
              }
            >
              <Panel>
                <Text>{"Q: Why is the October bill for consumer CN-⟨tok_7f3a⟩ so high?"}</Text>
              </Panel>
              <TraceWaterfall spans={d.traceSpans} />
              <Panel>
                <Text bold>{"Answer:"}</Text>
                <Text>
                  {
                    "August and September were billed on an estimate of 96 units each. October’s actual reading added 220 units, billed at current slab rates…"
                  }
                </Text>
              </Panel>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
