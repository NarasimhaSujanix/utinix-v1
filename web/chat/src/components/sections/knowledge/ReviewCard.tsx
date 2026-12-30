import { useState } from "react";
import { Icon } from "@iconify/react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useSnackbar } from "notistack";
import { formatDay, knowledgeEdits, type KnowledgeDocItem } from "services/api/knowledge";
import type { ApiError } from "services/api/types";

export interface ReviewCardProps {
  doc: KnowledgeDocItem;
  collectionName?: string;
  onDecide: (decision: "approve" | "reject") => Promise<void> | void;
  /** Save the file, to read it before deciding. */
  onOpen: () => Promise<void>;
}

const sentBy = (doc: KnowledgeDocItem): string => {
  if (doc.note !== undefined) return doc.note;
  const day = doc.updatedAt === undefined ? "" : ` on ${formatDay(doc.updatedAt)}`;
  const reason = doc.reason === undefined ? "" : ` - ${doc.reason}`;
  return `Suggested by ${doc.by?.name ?? "a colleague"}${day}${reason}`;
};

const Fact = ({ icon, text }: { icon: string; text: string }): JSX.Element => (
  <Stack direction="row" spacing={0.5} sx={{ alignItems: "center", color: "text.secondary" }}>
    <Icon icon={icon} width={14} />
    <Typography variant="caption">{text}</Typography>
  </Stack>
);

const ReviewCard = ({ doc, collectionName, onDecide, onOpen }: ReviewCardProps): JSX.Element => {
  const [busy, setBusy] = useState(false);
  const { enqueueSnackbar } = useSnackbar();
  const open = async (): Promise<void> => {
    try {
      await onOpen();
    } catch (e) {
      // 409 while the virus scan runs, 403 when it blocked the file.
      const status = (e as Partial<ApiError>).status;
      const why = status === 409 ? "Still checking this file for viruses. Try again shortly."
        : status === 403 ? "The virus scanner blocked this file."
        : "The file cannot be opened now. Try again later.";
      enqueueSnackbar(why, { variant: "error" });
    }
  };
  const decide = async (d: "approve" | "reject"): Promise<void> => {
    setBusy(true);
    try {
      await onDecide(d);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Paper elevation={0} sx={{ p: 2.25, borderRadius: 3, border: "1px solid var(--color-line)", bgcolor: "var(--color-surface)" }}>
      <Stack direction="row" spacing={2} useFlexGap sx={{ alignItems: "flex-start", flexWrap: "wrap" }}>
        <Box sx={{ width: 40, height: 40, borderRadius: 1.5, display: "flex", alignItems: "center", justifyContent: "center", fontSize: 11, fontWeight: 700, bgcolor: "var(--color-primary-l)", color: "var(--color-primary-t)" }}>
          {doc.type ?? "DOC"}
        </Box>
        <Box sx={{ flex: 1, minWidth: 240 }}>
          <Typography sx={{ fontWeight: 600 }}>{doc.name}</Typography>
          <Typography variant="caption" sx={{ color: "text.secondary" }}>
            {sentBy(doc)}
            {collectionName !== undefined ? ` - for ${collectionName}` : ""}
          </Typography>
          <Stack direction="row" spacing={2} useFlexGap sx={{ mt: 0.75, flexWrap: "wrap" }}>
            {doc.pages !== undefined && <Fact icon="material-symbols:description-outline-rounded" text={`${String(doc.pages)} pages`} />}
            {doc.quality !== undefined && <Fact icon="material-symbols:check-rounded" text={`read cleanly ${String(doc.quality)}%`} />}
            {/* The server has read nothing before an approval, so nothing about the content is claimed. */}
            {knowledgeEdits && <Fact icon="material-symbols:shield-outline-rounded" text="no personal data" />}
            {!knowledgeEdits && <Fact icon="material-symbols:info-outline-rounded" text="not read yet: open it before you decide" />}
            {doc.effectiveAt !== undefined && <Fact icon="material-symbols:schedule-outline-rounded" text={`effective ${doc.effectiveAt}`} />}
            {doc.replaces === true && <Fact icon="material-symbols:warning-outline-rounded" text="same name as another file: the last one approved is the one people find" />}
          </Stack>
        </Box>
        <Stack direction="row" spacing={1}>
          <Button size="small" onClick={() => void open()}>Download</Button>
          <Button size="small" disabled={busy} onClick={() => void decide("reject")}>Don&apos;t add</Button>
          <Button size="small" variant="contained" disabled={busy} onClick={() => void decide("approve")}>Add to collection</Button>
        </Stack>
      </Stack>
    </Paper>
  );
};

export default ReviewCard;
