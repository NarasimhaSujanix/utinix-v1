// Guardrails › Checks (/guardrails/checks).
// Data: guardrails.listChecks, guardrails.changeHistory.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery } from "../../api/hooks";
import type { ChecksRow } from "../../api/types/guardrails";
import type { Column } from "../../components";
import { ActionButton, DataTable, PageHeader, RichCell, Section } from "../../components";

const colsChecks: Column<ChecksRow>[] = [
  { label: "Check", width: "22%", render: (r) => <RichCell text={r.check} bold /> },
  { label: "Where", width: "10%", render: (r) => <RichCell status={r.where} /> },
  { label: "What it catches", width: "30%", render: (r) => <RichCell text={r.catches} /> },
  { label: "On failure", width: "14%", render: (r) => <RichCell text={r.failure} /> },
  { label: "Mode", width: "10%", render: (r) => <RichCell status={r.mode} /> },
  { label: "24 h", width: "7%", align: "right", render: (r) => <RichCell text={r.n24H} /> },
  { label: "Rule", width: "7%", render: (r) => <RichCell text={r.rule} code /> },
];

export default function GuardrailsChecksPage() {
  const qChecks = useApiQuery(api.listChecks);
  return (
    <Section>
      <PageHeader
        title={"Checks"}
        subtitle={
          "Eleven guardrails on the path of every request. Each rule has tests that Proof re-runs before any change goes live."
        }
        actions={
          <>
            <ActionButton ep={api.changeHistory} label={"Change history"} />
          </>
        }
      />
      <DataTable query={qChecks} columns={colsChecks} />
    </Section>
  );
}
