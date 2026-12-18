// Models & GPUs › Customisation (/models/adapters).
// Data: models.listAdapters, models.createTrainingJob.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/models";
import { useApiQuery } from "../../api/hooks";
import type { AdaptersRow } from "../../api/types/models";
import type { Column } from "../../components";
import { ActionButton, Callout, DataTable, PageHeader, RichCell, Section, Text } from "../../components";

const colsAdapters: Column<AdaptersRow>[] = [
  { label: "Adapter", width: "22%", render: (r) => <RichCell text={r.adapter} bold /> },
  { label: "Base model", width: "13%", render: (r) => <RichCell text={r.baseModel} /> },
  { label: "Training data", width: "20%", render: (r) => <RichCell text={r.trainingData} /> },
  { label: "Test result", width: "22%", render: (r) => <RichCell text={r.testResult} /> },
  { label: "Status", width: "10%", render: (r) => <RichCell status={r.status} /> },
  { label: "Trained", width: "7%", render: (r) => <RichCell text={r.trained} /> },
  { label: "Owner", width: "6%", render: (r) => <RichCell person={r.ownerPerson} /> },
];

export default function ModelsAdaptersPage() {
  const qAdapters = useApiQuery(api.listAdapters);
  return (
    <Section>
      <PageHeader
        title={"Customisation"}
        subtitle={
          "Small adapters trained on your examples – only where tests show a gap. Policy and knowledge questions stay with search so answers keep their citations."
        }
        actions={
          <>
            <ActionButton ep={api.createTrainingJob} label={"New training job"} variant="primary" />
          </>
        }
      />
      <DataTable query={qAdapters} columns={colsAdapters} />
      <Callout>
        <Text bold>{"When not to train:"}</Text>
        <Text>
          {
            "if the answer lives in a document, add the document to a collection instead. Training is for style, formats and recognition tasks such as meter photos."
          }
        </Text>
      </Callout>
    </Section>
  );
}
