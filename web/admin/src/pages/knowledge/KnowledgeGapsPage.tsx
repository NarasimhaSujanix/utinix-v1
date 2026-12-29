// Knowledge › Content gaps (/knowledge/gaps).
// Data: knowledge.listGaps, knowledge.exportAction, knowledge.assignGap.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import Button from "@mui/material/Button";
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { GapsRow } from "../../api/types/knowledge";
import type { Column } from "../../components";
import { ActionButton, DataTable, Icon, Inline, PageHeader, RichCell, Section, downloadText } from "../../components";

const colsGaps: Column<GapsRow>[] = [
  { label: "Question theme", width: "32%", render: (r) => <RichCell text={r.questionTheme} bold /> },
  { label: "Assistant", width: "18%", render: (r) => <RichCell text={r.assistant} /> },
  { label: "Asked", width: "8%", align: "right", render: (r) => <RichCell text={r.asked} /> },
  { label: "Likely cause", width: "24%", render: (r) => <RichCell note={r.likelyCause} /> },
  {
    label: "Owner",
    width: "18%",
    render: (r) => (
      <Inline>
        <RichCell text={r.owner} person={r.owner} />
        <ActionButton ep={api.assignGap} params={{ id: r.id }} label={"Assign"} />
      </Inline>
    ),
  },
];

export default function KnowledgeGapsPage() {
  const qGaps = useApiQuery(api.listGaps);
  const exp = useApiSend(api.exportAction);
  const csv = () => {
    const cell = (v: string) => `"${v.replace(/"/g, '""')}"`;
    const rows = (qGaps.data?.items ?? []).map((r) => [r.questionTheme, r.assistant, r.asked, r.likelyCause, r.owner].map(cell).join(","));
    downloadText("content-gaps.csv", ["Question theme,Assistant,Asked,Likely cause,Owner", ...rows].join("\n"));
  };
  return (
    <Section>
      <PageHeader
        title={"Content gaps"}
        subtitle={
          "Questions no document could answer. Each one is a document to add or update – the fastest way to raise answer quality."
        }
        actions={
          <>
            <Button startIcon={<Icon name="dl" fontSize="small" />} disabled={!qGaps.data} loading={exp.pending} onClick={() => { exp.send({}, { done: (r) => r.message, then: csv }); }}>Export</Button>
          </>
        }
      />
      <DataTable query={qGaps} columns={colsGaps} />
    </Section>
  );
}
