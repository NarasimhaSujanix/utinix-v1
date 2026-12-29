// Deployment › Provenance register (/deployment/provenance): every component and model with licence,
// source and checksum. Data: deployment.listProvenance, deployment.exportProvenance.
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, Loadable, PageHeader, RowTable, Section } from "../../components";

export default function DeploymentProvenancePage() {
  const q = useApiQuery(api.listProvenance);
  return (
    <Section>
      <PageHeader title="Provenance register" subtitle="Every component and model with its licence, source and checksum – for your CEA and security review." actions={<ActionButton ep={api.exportProvenance} label="Export register" icon="dl" variant="primary" />} />
      <Loadable query={q}>
        {(d) => (
          <RowTable
            rows={d.items}
            columns={[
              { label: "Component", width: "28%", render: (p) => <b style={{ fontSize: 13 }}>{p.component}</b> },
              { label: "Version", width: "10%", render: (p) => <code style={{ fontSize: 13 }}>{p.version}</code> },
              { label: "Licence", width: "16%", render: (p) => p.licence },
              { label: "Source", width: "16%", render: (p) => p.source },
              { label: "Checksum", width: "16%", render: (p) => <code style={{ fontSize: 12 }}>{p.checksum}</code> },
              { label: "Scanned", width: "14%", render: (p) => p.scanned },
            ]}
          />
        )}
      </Loadable>
    </Section>
  );
}
