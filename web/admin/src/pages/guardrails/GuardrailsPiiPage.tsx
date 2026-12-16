// Guardrails › Personal data (/guardrails/pii).
// Data: guardrails.listPii, guardrails.testSampleText, guardrails.addCustomPattern.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery } from "../../api/hooks";
import type { PiiRow } from "../../api/types/guardrails";
import type { Column } from "../../components";
import { ActionButton, Callout, DataTable, PageHeader, RichCell, Section, Text } from "../../components";

const colsPii: Column<PiiRow>[] = [
  { label: "Identifier", width: "18%", render: (r) => <RichCell text={r.identifier} bold /> },
  { label: "How it is detected", width: "26%", render: (r) => <RichCell note={r.howDetected} /> },
  { label: "In prompts", width: "12%", render: (r) => <RichCell status={r.prompts} /> },
  { label: "In answers", width: "14%", render: (r) => <RichCell status={r.answers} /> },
  { label: "In logs", width: "10%", render: (r) => <RichCell status={r.logs} /> },
  { label: "Example after masking", width: "20%", render: (r) => <RichCell text={r.exampleAfterMasking} code /> },
];

export default function GuardrailsPiiPage() {
  const qPii = useApiQuery(api.listPii);
  return (
    <Section>
      <PageHeader
        title={"Personal data"}
        subtitle={
          "The India personal-data pack: Indian identifiers and utility formats, masked in prompts, answers and logs."
        }
        actions={
          <>
            <ActionButton ep={api.testSampleText} label={"Test with sample text"} />
            <ActionButton ep={api.addCustomPattern} label={"Add custom pattern"} variant="primary" />
          </>
        }
      />
      <DataTable query={qPii} columns={colsPii} />
      <Callout>
        <Text bold>{"Tokenise"}</Text>
        <Text>
          {
            "replaces a consumer number with a reversible token, so the billing connector can still look it up while the model never sees the real number."
          }
        </Text>
      </Callout>
    </Section>
  );
}
