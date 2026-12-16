// Deployment › Updates (/deployment/updates).
// Data: deployment.listUpdates, deployment.uploadOfflineBundle, deployment.promoteUpdate.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import type { UpdatesRow } from "../../api/types/deployment";
import type { Column } from "../../components";
import { ActionButton, DataTable, Inline, PageHeader, RichCell, Section } from "../../components";

const colsUpdates: Column<UpdatesRow>[] = [
  { label: "Bundle", width: "12%", render: (r) => <RichCell text={r.bundle} code /> },
  { label: "Released", width: "10%", render: (r) => <RichCell text={r.released} /> },
  { label: "Signature", width: "12%", render: (r) => <RichCell status={r.signature} /> },
  { label: "Contents", width: "46%", render: (r) => <RichCell text={r.contents} /> },
  {
    label: "Status",
    width: "20%",
    render: (r) => (
      <Inline>
        <RichCell status={r.status} />
        <ActionButton ep={api.promoteUpdate} params={{ id: r.id }} label={"Promote"} variant="primary" />
      </Inline>
    ),
  },
];

export default function DeploymentUpdatesPage() {
  const qUpdates = useApiQuery(api.listUpdates);
  return (
    <Section>
      <PageHeader
        title={"Updates"}
        subtitle={"Signed update bundles, applied in staging first and promoted after Proof passes."}
        actions={
          <>
            <ActionButton ep={api.uploadOfflineBundle} label={"Upload offline bundle"} />
          </>
        }
      />
      <DataTable query={qUpdates} columns={colsUpdates} />
    </Section>
  );
}
