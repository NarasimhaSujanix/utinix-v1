// Guardrails › Decision log (/guardrails/decisions).
// Data: guardrails.getDecisionsSummary, guardrails.updateDecisionsSettings, guardrails.listDecisions, guardrails.exportAction.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery } from "../../api/hooks";
import type { DecisionsRow } from "../../api/types/guardrails";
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
} from "../../components";

const colsDecisions: Column<DecisionsRow>[] = [
  { label: "Time", width: "9%", render: (r) => <RichCell text={r.time} /> },
  { label: "Request", width: "11%", render: (r) => <RichCell text={r.request} code /> },
  { label: "Assistant", width: "18%", render: (r) => <RichCell text={r.assistant} /> },
  { label: "Asked from", width: "15%", render: (r) => <RichCell note={r.asked} /> },
  { label: "Check", width: "17%", render: (r) => <RichCell text={r.check} /> },
  { label: "Decision", width: "9%", render: (r) => <RichCell status={r.decision} /> },
  { label: "Reason", width: "21%", render: (r) => <RichCell text={r.reason} /> },
];

export default function GuardrailsDecisionsPage() {
  const summary = useApiQuery(api.getDecisionsSummary);
  const qDecisions = useApiQuery(api.listDecisions);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Decision log"}
              subtitle={
                "Every guardrail decision with its reason, rule version and request ID. Kept 180 days in India."
              }
              actions={
                <>
                  <ActionButton ep={api.exportAction} label={"Export"} />
                </>
              }
            />
            <SettingRow label={"All Pass Redact Retry Block"}>
              <SettingInput
                ep={api.updateDecisionsSettings}
                field="passRedactRetryBlock"
                value={d.settings.passRedactRetryBlock}
                label={"All Pass Redact Retry Block"}
                placeholder={"Search request ID, assistant or reason"}
              />
            </SettingRow>
            <DataTable query={qDecisions} columns={colsDecisions} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
