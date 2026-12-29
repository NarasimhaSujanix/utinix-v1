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
import { documentsText } from "components/sections/knowledge/KnowledgeCard";
import { toLookAt } from "components/sections/knowledge/readQuality";
import type { KnowledgeDocItem } from "services/api/knowledge";

export interface KnowledgeQualityProps {
  /** Undefined when no document has a reading, or none has a table. */
  pagesCleanPct: number | undefined;
  tablesPct: number | undefined;
  docs: KnowledgeDocItem[];
  canEdit: boolean;
  onReplace: (doc: KnowledgeDocItem) => void;
}

const percent = (value: number | undefined): string => (value === undefined ? "Not known" : `${String(value)}%`);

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

const KnowledgeQuality = ({ pagesCleanPct, tablesPct, docs, canEdit, onReplace }: KnowledgeQualityProps): JSX.Element => {
  const low = docs.flatMap((d) => {
    const problem = toLookAt(d);
    return problem === undefined ? [] : [{ d, problem }];
  });
  const unmeasured = docs.filter((d) => d.status === "live" && d.quality === undefined).length;
  return (
    <Stack spacing={3}>
      <Typography sx={{ color: "text.secondary" }}>
        Every document is read as it&apos;s added. This shows how sure the reader was, not a measured accuracy. Before you rely on a page listed here, compare it with the original.
      </Typography>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: "repeat(3, 1fr)" } }}>
        <Kpi tone="ok" icon="material-symbols:check-rounded" value={percent(pagesCleanPct)} label="Pages read cleanly" />
        <Kpi tone="secondary" icon="material-symbols:check-rounded" value={percent(tablesPct)} label="Tables read cleanly" />
        <Kpi tone={low.length > 0 ? "warn" : "ok"} icon={low.length > 0 ? "material-symbols:error-outline-rounded" : "material-symbols:check-rounded"} value={String(low.length)} label="Documents to look at" />
      </Box>
      {unmeasured > 0 && (
        <Typography variant="body2" sx={{ color: "text.secondary" }}>
          {documentsText(unmeasured)} added before this was measured {unmeasured === 1 ? "has" : "have"} no figure and {unmeasured === 1 ? "is" : "are"} not counted here.
        </Typography>
      )}
      {low.length > 0 && (
        <Paper elevation={0} sx={{ borderRadius: 3, border: "1px solid var(--color-line)", overflow: "hidden", bgcolor: "var(--color-surface)" }}>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell sx={{ width: "40%" }}>Document</TableCell>
                <TableCell>Problem</TableCell>
                {canEdit && <TableCell align="right"><span style={{ position: "absolute", left: -9999 }}>Actions</span></TableCell>}
              </TableRow>
            </TableHead>
            <TableBody>
              {low.map(({ d, problem }) => (
                <TableRow key={d.id}>
                  <TableCell>{d.name}</TableCell>
                  <TableCell>{problem}</TableCell>
                  {canEdit && (
                    <TableCell align="right">
                      <Button size="small" onClick={() => { onReplace(d); }} startIcon={<Icon icon="material-symbols:upload-rounded" width={16} />}>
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
