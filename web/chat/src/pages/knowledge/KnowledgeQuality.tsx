import { Icon } from "@iconify/react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";
import { knowledgeEdits, type KnowledgeDocItem } from "services/api/knowledge";

export interface KnowledgeQualityProps {
  /** Undefined when no document has a reading. */
  pagesCleanPct: number | undefined;
  /** Undefined when the documents have no table. */
  tablesPct: number | undefined;
  docs: KnowledgeDocItem[];
  /** Documents in the collection; more than `docs` when the list was cut short. */
  total?: number | undefined;
  canEdit: boolean;
  onReplace: (doc: KnowledgeDocItem) => void;
  /** Opens sending a file in for the owners to review (ADR 0042). Left out where that is not offered. */
  onSendScan?: ((doc: KnowledgeDocItem) => void) | undefined;
}

const Kpi = ({ tone, icon, value, label }: { tone: "ok" | "secondary" | "warn"; icon: string; value: string; label: string }): JSX.Element => (
  <Paper elevation={0} sx={{ p: 2.25, borderRadius: 3, border: "1px solid var(--color-line)", bgcolor: "var(--color-surface)" }}>
    <Stack direction="row" spacing={1.75} sx={{ alignItems: "center" }}>
      <Box sx={{ width: 40, height: 40, borderRadius: "50%", display: "flex", alignItems: "center", justifyContent: "center", bgcolor: `var(--color-${tone}-l)`, color: `var(--color-${tone}-t)` }}>
        <Icon icon={icon} width={20} />
      </Box>
      <Box>
        <Typography sx={{ fontSize: 22, fontWeight: 700, lineHeight: 1.2 }}>{value}</Typography>
        <Typography variant="caption" sx={{ color: "text.secondary" }}>{label}</Typography>
      </Box>
    </Stack>
  </Paper>
);

const share = (pct: number | undefined): string => (pct === undefined ? "-" : `${String(pct)}%`);

const places = (n: number): string => (n === 1 ? "1 place was hard to read" : `${String(n)} places were hard to read`);

/** The server counts the places no owner has accepted yet. The mock API has no such count: there
 *  a low score, or a note about pages, says a document needs a look. */
const needsALook = (d: KnowledgeDocItem): boolean =>
  (d.toCheck ?? 0) > 0 ||
  (knowledgeEdits && ((d.quality ?? 100) < 95 || (d.status === "live" && d.reason !== undefined && d.reason.startsWith("p"))));

const KnowledgeQuality = ({ pagesCleanPct, tablesPct, docs, total, canEdit, onReplace, onSendScan }: KnowledgeQualityProps): JSX.Element => {
  // An editor of the mock API replaces the document straight away. Anyone else sends the owners a file.
  const act = canEdit ? onReplace : onSendScan;
  const low = docs.filter((d) => d.status !== "processing" && needsALook(d));
  const live = docs.filter((d) => d.status === "live").length;
  // Nothing was measured: a count of zero would read as "all fine".
  const unknown = pagesCleanPct === undefined;
  return (
    <Stack spacing={3}>
      <Typography sx={{ color: "text.secondary" }}>
        Lens reads every document as it&apos;s added. This shows how cleanly it could read them{canEdit ? ", so you can replace poor scans." : act !== undefined && low.length > 0 ? ", so you can send the owners a better scan." : "."}
        {unknown && " No reading is known for these documents yet."}
        {total !== undefined && total > live && ` These figures cover the newest ${String(live)} of ${String(total)} documents.`}
      </Typography>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: "repeat(3, 1fr)" } }}>
        <Kpi tone="ok" icon="material-symbols:check-rounded" value={share(pagesCleanPct)} label="Pages read cleanly" />
        <Kpi tone="secondary" icon="material-symbols:check-rounded" value={share(tablesPct)} label="Tables recovered" />
        <Kpi tone={low.length > 0 ? "warn" : unknown ? "secondary" : "ok"} icon={low.length > 0 ? "material-symbols:error-outline-rounded" : "material-symbols:check-rounded"} value={unknown && low.length === 0 ? "-" : String(low.length)} label="Documents to look at" />
      </Box>
      {low.length > 0 && (
        <Paper elevation={0} sx={{ borderRadius: 3, border: "1px solid var(--color-line)", overflow: "hidden", bgcolor: "var(--color-surface)" }}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell sx={{ width: "40%" }}>Document</TableCell>
                <TableCell>Problem</TableCell>
                {act !== undefined && <TableCell align="right"><span style={{ position: "absolute", left: -9999 }}>Actions</span></TableCell>}
              </TableRow>
            </TableHead>
            <TableBody>
              {low.map((d) => (
                <TableRow key={d.id}>
                  <TableCell>{d.name}</TableCell>
                  <TableCell>{d.reason ?? (d.toCheck === undefined ? "Some pages hard to read" : places(d.toCheck))}</TableCell>
                  {act !== undefined && (
                    <TableCell align="right">
                      <Button size="small" onClick={() => { act(d); }} aria-label={canEdit ? undefined : `Upload a better scan of ${d.name}`} startIcon={<Icon icon="material-symbols:upload-rounded" width={16} />}>
                        Upload a better scan
                      </Button>
                    </TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Paper>
      )}
    </Stack>
  );
};

export default KnowledgeQuality;
