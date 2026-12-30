import { useState } from "react";
import { Icon } from "@iconify/react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import IconButton from "@mui/material/IconButton";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";
import AvatarBubble from "components/common/AvatarBubble";
import StatusChip from "components/common/StatusChip";
import IngestionStageChip, {
  type IngestionStage,
} from "components/sections/assistants/IngestionStageChip";
import { effectiveText, toLookAt } from "components/sections/knowledge/readQuality";
import { knowledgeActions } from "config";
import { knowledgeFileError } from "lib/knowledgeFiles";
import type { KnowledgeDocItem } from "services/api/knowledge";

export interface KnowledgeDocumentsProps {
  docs: KnowledgeDocItem[];
  /** May add files. The row menu and the samples need `canEdit`, which the real API lacks. */
  canAdd: boolean;
  uploading: boolean;
  canEdit: boolean;
  ownerName: string;
  mySuggestions: string[];
  onPickFiles: (files: File[]) => void;
  onUseSamples: () => void;
  onSuggest: () => void;
  onPreview: (doc: KnowledgeDocItem) => void;
  onReplace: (doc: KnowledgeDocItem) => void;
  onSupersede: (doc: KnowledgeDocItem) => void;
  onMask: (doc: KnowledgeDocItem) => void;
  onRemove: (doc: KnowledgeDocItem) => void;
}

const stages: readonly string[] = ["uploading", "reading", "checkingPii", "indexing"];

const StatusCell = ({ d, canEdit, onMask }: { d: KnowledgeDocItem; canEdit: boolean; onMask: () => void }): JSX.Element => {
  if (d.status === "processing") {
    const stage = stages.includes(d.stage ?? "") ? (d.stage as IngestionStage) : knowledgeActions ? "indexing" : "reading";
    return <IngestionStageChip stage={stage} />;
  }
  if (d.status === "held" && !knowledgeActions) {
    return (
      <Stack spacing={0.5} sx={{ alignItems: "flex-start" }}>
        <StatusChip tone="held" label="Waiting for a check" />
        <Typography variant="caption" sx={{ color: "text.secondary" }}>
          The numbers in a table are not certain. A knowledge owner accepts or rejects it in the admin console.
        </Typography>
      </Stack>
    );
  }
  if (d.status === "held") {
    return (
      <Stack spacing={0.5} sx={{ alignItems: "flex-start" }}>
        <StatusChip tone="held" label="Held - personal data" />
        {d.note !== undefined && <Typography variant="caption" sx={{ color: "text.secondary" }}>{d.note}</Typography>}
        {canEdit && <Button size="small" onClick={onMask}>Mask and add</Button>}
      </Stack>
    );
  }
  if (d.status === "review") return <StatusChip tone="warn" label="Waiting for review" />;
  if (d.status === "rejected") {
    return (
      <Stack spacing={0.5} sx={{ alignItems: "flex-start" }}>
        <StatusChip tone="rejected" label="Not added" />
        {!knowledgeActions && d.reason !== undefined && (
          <Typography variant="caption" sx={{ color: "text.secondary" }}>{knowledgeFileError(d.reason)}</Typography>
        )}
      </Stack>
    );
  }
  if (d.status === "superseded") return <StatusChip tone="superseded" label="Superseded" />;
  if (d.concerns === undefined ? (d.quality ?? 100) < 95 && d.reason !== undefined : toLookAt(d) !== undefined) return <StatusChip tone="warn" label="Live - some pages unclear" />;
  return <StatusChip tone="live" label="Live" />;
};

// No figure for a file that is still being read or was never measured; 0% is a real answer.
const QualityBar = ({ d: { quality: q, status } }: { d: KnowledgeDocItem }): JSX.Element =>
  q === undefined || status === "processing" ? (
    <Typography variant="caption" sx={{ color: "var(--color-text3)" }}>-</Typography>
  ) : (
    <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
      <Box sx={{ width: 70, height: 6, borderRadius: 3, bgcolor: "var(--color-line2)", overflow: "hidden" }}>
        <Box sx={{ width: `${String(q)}%`, height: "100%", bgcolor: q < 95 ? "var(--color-warn-t)" : "var(--color-primary)" }} />
      </Box>
      <Typography variant="caption">{q}%</Typography>
    </Stack>
  );

const KnowledgeDocuments = ({
  docs,
  canAdd,
  uploading,
  canEdit,
  ownerName,
  mySuggestions,
  onPickFiles,
  onUseSamples,
  onSuggest,
  onPreview,
  onReplace,
  onSupersede,
  onMask,
  onRemove,
}: KnowledgeDocumentsProps): JSX.Element => {
  const [menu, setMenu] = useState<{ el: HTMLElement; doc: KnowledgeDocItem } | null>(null);
  const [over, setOver] = useState(false);
  const close = (): void => { setMenu(null); };

  return (
    <Stack spacing={2.5}>
      {canAdd ? (
        <Paper
          component="label"
          htmlFor="knowledge-file-input"
          elevation={0}
          onDragOver={(e: React.DragEvent) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => { setOver(false); }}
          onDrop={(e: React.DragEvent) => {
            e.preventDefault();
            setOver(false);
            if (!uploading) onPickFiles(Array.from(e.dataTransfer.files));
          }}
          sx={{
            display: "flex",
            alignItems: "center",
            gap: 2,
            p: 2.25,
            borderRadius: 3,
            border: "1.5px dashed",
            borderColor: over ? "var(--color-primary)" : "var(--color-line2)",
            bgcolor: over ? "var(--color-primary-l)" : "var(--color-surface)",
            cursor: "pointer",
          }}
        >
          <Box sx={{ width: 40, height: 40, borderRadius: 1.5, display: "flex", alignItems: "center", justifyContent: "center", bgcolor: "var(--color-primary-l)", color: "var(--color-primary-t)" }}>
            <Icon icon="material-symbols:upload-rounded" width={22} />
          </Box>
          <Box sx={{ flex: 1 }}>
            <Typography variant="body2" sx={{ fontWeight: 700 }}>{uploading ? "Uploading..." : "Drop files here or choose files"}</Typography>
            <Typography variant="caption" sx={{ color: "text.secondary", display: "block" }}>
              {knowledgeActions
                ? "Lens reads each file, checks it for personal data and duplicates, and shows how cleanly it was read. They go live straight away."
                : "Each file is scanned for viruses, then Lens reads it. It goes live once it is read. A file with the same name replaces the one that is live."}
            </Typography>
          </Box>
          {canEdit && <Button size="small" type="button" onClick={(e) => { e.preventDefault(); onUseSamples(); }}>Use sample files</Button>}
        </Paper>
      ) : knowledgeActions && (
        <Paper elevation={0} sx={{ p: 2, borderRadius: 3, bgcolor: "var(--color-bg2)" }}>
          <Stack direction="row" spacing={2} sx={{ alignItems: "center" }}>
            <Icon icon="material-symbols:info-outline-rounded" width={20} />
            <Typography variant="body2" sx={{ flex: 1 }}>
              You can read this collection. Have a document that should be in it? Suggest it and {ownerName} will review it.
            </Typography>
            <Button variant="contained" size="small" onClick={onSuggest}>Suggest a document</Button>
          </Stack>
        </Paper>
      )}

      {mySuggestions.length > 0 && (
        <Paper elevation={0} sx={{ p: 2, borderRadius: 3, border: "1px solid var(--color-line)" }}>
          <Typography variant="body2" sx={{ fontWeight: 700, mb: 1 }}>Your suggestions</Typography>
          {mySuggestions.map((n) => (
            <Stack key={n} direction="row" spacing={1.5} sx={{ alignItems: "center", py: 0.5 }}>
              <Icon icon="material-symbols:schedule-outline-rounded" width={16} />
              <Typography variant="body2" sx={{ flex: 1 }}>{n}</Typography>
              <StatusChip tone="warn" label={`Waiting for ${ownerName.split(" ")[0] ?? ""}'s review`} />
            </Stack>
          ))}
        </Paper>
      )}

      <Paper elevation={0} sx={{ borderRadius: 3, border: "1px solid var(--color-line)", overflow: "hidden", bgcolor: "var(--color-surface)" }}>
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell sx={{ width: "34%" }}>Document</TableCell>
              {knowledgeActions && <TableCell>Added by</TableCell>}
              <TableCell>Effective</TableCell>
              <TableCell>Read quality</TableCell>
              <TableCell>Status</TableCell>
              {canEdit && <TableCell align="right"><span style={{ position: "absolute", left: -9999 }}>Actions</span></TableCell>}
            </TableRow>
          </TableHead>
          <TableBody>
            {docs.map((d) => (
              <TableRow key={d.id} hover sx={{ opacity: d.status === "superseded" || (knowledgeActions && d.status === "rejected") ? 0.6 : 1 }}>
                <TableCell>
                  <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
                    <Box sx={{ width: 30, height: 30, borderRadius: 1, display: "inline-flex", alignItems: "center", justifyContent: "center", fontSize: 9.5, fontWeight: 700, flexShrink: 0, bgcolor: d.type?.startsWith("XLS") === true ? "var(--color-ok-l)" : d.type?.startsWith("DOC") === true ? "var(--color-secondary-l)" : "var(--color-primary-l)", color: d.type?.startsWith("XLS") === true ? "var(--color-ok-t)" : d.type?.startsWith("DOC") === true ? "var(--color-secondary-t)" : "var(--color-primary-t)" }}>
                      {d.type ?? "FILE"}
                    </Box>
                    <Box sx={{ minWidth: 0 }}>
                      <Typography variant="body2">{d.name}</Typography>
                      {d.status === "live" && (d.reason ?? toLookAt(d)) !== undefined && (
                        <Typography variant="caption" sx={{ color: "text.secondary" }}>{d.reason ?? toLookAt(d)}</Typography>
                      )}
                    </Box>
                  </Stack>
                </TableCell>
                {knowledgeActions && <TableCell>
                  {d.by !== undefined && (
                    <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
                      <AvatarBubble name={d.by.name} size={22} bg={d.by.colorBg ?? "var(--color-primary-l)"} fg={d.by.colorFg ?? "var(--color-primary-t)"} />
                      <Typography variant="body2">{d.by.name.split(" ")[0]}</Typography>
                    </Stack>
                  )}
                </TableCell>}
                <TableCell>{effectiveText(d.effectiveAt)}</TableCell>
                <TableCell><QualityBar d={d} /></TableCell>
                <TableCell><StatusCell d={d} canEdit={canEdit} onMask={() => { onMask(d); }} /></TableCell>
                {canEdit && (
                  <TableCell align="right">
                    {d.status !== "processing" && (
                      <IconButton size="small" aria-label={`Actions for ${d.name}`} aria-haspopup="menu" onClick={(e) => { setMenu({ el: e.currentTarget, doc: d }); }}>
                        <Icon icon="material-symbols:more-horiz" width={20} />
                      </IconButton>
                    )}
                  </TableCell>
                )}
              </TableRow>
            ))}
            {docs.length === 0 && (
              <TableRow><TableCell colSpan={6} sx={{ color: "text.secondary" }}>No documents yet.</TableCell></TableRow>
            )}
          </TableBody>
        </Table>
      </Paper>

      <Menu anchorEl={menu?.el ?? null} open={menu !== null} onClose={close}>
        <MenuItem onClick={() => { if (menu) onPreview(menu.doc); close(); }}>Preview</MenuItem>
        <MenuItem onClick={() => { if (menu) onReplace(menu.doc); close(); }}>Upload a newer version</MenuItem>
        {menu?.doc.status !== "superseded" && (
          <MenuItem onClick={() => { if (menu) onSupersede(menu.doc); close(); }}>Mark as superseded</MenuItem>
        )}
        <MenuItem sx={{ color: "error.main" }} onClick={() => { if (menu) onRemove(menu.doc); close(); }}>Remove from collection</MenuItem>
      </Menu>
    </Stack>
  );
};

export default KnowledgeDocuments;
