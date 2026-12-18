// Models & GPUs › Model register (/models/catalog).
// Data: models.listCatalog, models.exportRegister, models.addModelReview.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/models";
import { useApiQuery } from "../../api/hooks";
import type { CatalogRow } from "../../api/types/models";
import type { Column } from "../../components";
import { ActionButton, DataTable, PageHeader, RichCell, Section } from "../../components";

const colsCatalog: Column<CatalogRow>[] = [
  { label: "Tier", width: "10%", render: (r) => <RichCell text={r.tier} bold /> },
  { label: "Used for", width: "24%", render: (r) => <RichCell text={r.used} /> },
  { label: "Size", width: "13%", render: (r) => <RichCell text={r.size} /> },
  { label: "Version", width: "9%", render: (r) => <RichCell text={r.version} code /> },
  { label: "Licence", width: "16%", render: (r) => <RichCell text={r.licence} /> },
  { label: "Checksum", width: "10%", render: (r) => <RichCell text={r.checksum} code /> },
  { label: "Approved", width: "8%", render: (r) => <RichCell text={r.approved} /> },
  { label: "Status", width: "10%", render: (r) => <RichCell status={r.status} /> },
];

export default function ModelsCatalogPage() {
  const qCatalog = useApiQuery(api.listCatalog);
  return (
    <Section>
      <PageHeader
        title={"Model register"}
        subtitle={
          "Every approved model, with its licence, version, checksum and approval. Signed packages from your internal mirror."
        }
        actions={
          <>
            <ActionButton ep={api.exportRegister} label={"Export register"} />
            <ActionButton ep={api.addModelReview} label={"Add model for review"} variant="primary" />
          </>
        }
      />
      <DataTable query={qCatalog} columns={colsCatalog} />
    </Section>
  );
}
