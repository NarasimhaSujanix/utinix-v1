// Deployment › Provenance register (/deployment/provenance).
// Data: deployment.listProvenance, deployment.exportRegister.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import type { ProvenanceRow } from "../../api/types/deployment";
import type { Column } from "../../components";
import { ActionButton, DataTable, PageHeader, RichCell, Section } from "../../components";

const colsProvenance: Column<ProvenanceRow>[] = [
  { label: "Component", width: "28%", render: (r) => <RichCell text={r.component} bold /> },
  { label: "Version", width: "10%", render: (r) => <RichCell text={r.version} code /> },
  { label: "Licence", width: "16%", render: (r) => <RichCell text={r.licence} /> },
  { label: "Source", width: "16%", render: (r) => <RichCell text={r.source} /> },
  { label: "Checksum", width: "16%", render: (r) => <RichCell text={r.checksum} code /> },
  { label: "Scanned", width: "14%", render: (r) => <RichCell text={r.scanned} /> },
];

export default function DeploymentProvenancePage() {
  const qProvenance = useApiQuery(api.listProvenance);
  return (
    <Section>
      <PageHeader
        title={"Provenance register"}
        subtitle={"Every component and model with its licence, source and checksum – for your CEA and security review."}
        actions={
          <>
            <ActionButton ep={api.exportRegister} label={"Export register"} variant="primary" />
          </>
        }
      />
      <DataTable query={qProvenance} columns={colsProvenance} />
    </Section>
  );
}
