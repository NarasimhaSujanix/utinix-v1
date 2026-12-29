// Guardrails › Decision log (/guardrails/decisions): every decision with its reason, rule version
// and request ID; a row opens all the checks on that request.
// Data: guardrails.listDecisions, guardrails.getDecision, guardrails.exportDecisions.
import Box from "@mui/material/Box";
import { useState } from "react";
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, FilterField, Loadable, PageHeader, SegmentFilter, Section } from "../../components";
import { DecisionTable } from "./guardParts";

const FILTERS = ["All", "Pass", "Redact", "Retry", "Block"] as const;

export default function GuardrailsDecisionsPage() {
  const [f, setF] = useState("All");
  const [q, setQ] = useState("");
  const list = useApiQuery(api.listDecisions, undefined, { decision: f, q });
  return (
    <Section>
      <PageHeader
        title="Decision log"
        subtitle="Every guardrail decision with its reason, rule version and request ID. Kept 180 days in India."
        actions={<ActionButton ep={api.exportDecisions} label="Export" icon="dl" />}
      />
      <Box sx={{ display: "flex", gap: 1.5, flexWrap: "wrap", alignItems: "center" }}>
        <FilterField value={q} onChange={setQ} placeholder="Search request ID, assistant or reason" />
        <SegmentFilter label="Decision" options={[...FILTERS]} value={f} onChange={setF} />
      </Box>
      <Loadable query={list}>{(d) => <DecisionTable rows={d.items} />}</Loadable>
    </Section>
  );
}
