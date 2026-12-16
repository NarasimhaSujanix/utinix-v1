// Guardrails › Assistant policies (/guardrails/policies).
// Data: guardrails.listPolicies.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery } from "../../api/hooks";
import type { PoliciesRow } from "../../api/types/guardrails";
import type { Column } from "../../components";
import { DataTable, PageHeader, RichCell, Section } from "../../components";

const colsPolicies: Column<PoliciesRow>[] = [
  { label: "Assistant", width: "28%", render: (r) => <RichCell text={r.assistant} bold /> },
  { label: "Policy version", width: "14%", render: (r) => <RichCell text={r.policyVersion} code /> },
  { label: "Reviewed by", width: "20%", render: (r) => <RichCell text={r.reviewed} person={r.reviewed} /> },
  { label: "Last change", width: "14%", render: (r) => <RichCell text={r.lastChange} /> },
  { label: "Red-team", width: "12%", render: (r) => <RichCell text={r.redTeam} /> },
  { label: "Status", width: "12%", render: (r) => <RichCell status={r.status} /> },
];

export default function GuardrailsPoliciesPage() {
  const qPolicies = useApiQuery(api.listPolicies);
  return (
    <Section>
      <PageHeader
        title={"Assistant policies"}
        subtitle={"One reviewed policy file per assistant. Changes need approval and pass the red-team suite first."}
      />
      <DataTable query={qPolicies} columns={colsPolicies} />
    </Section>
  );
}
