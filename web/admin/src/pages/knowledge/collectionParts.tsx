// Pieces the Knowledge pages share: source-type looks, document status chips, and the upload
// and Google Drive dialogs.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import FormControlLabel from "@mui/material/FormControlLabel";
import Radio from "@mui/material/Radio";
import TextField from "@mui/material/TextField";
import { useTheme } from "@mui/material/styles";
import { useState } from "react";
import * as api from "../../api/endpoints/knowledge";
import { useApiSend } from "../../api/hooks";
import type { SourceKind } from "../../api/types/knowledge";
import { Callout, Icon, Modal, StatusChip, Text } from "../../components";
import { toneColors, type Tone } from "../../theme";

export const SRC: Record<SourceKind, [string, Tone]> = {
  upload: ["upload", "pri"], sharepoint: ["cloud", "sec"], gdrive: ["cloud", "ok"], share: ["server", "warn"], eoffice: ["file", "pri"], web: ["globe", "sec"], dms: ["folder", "sec"], snow: ["book", "ok"], other: ["plug", "pri"],
};

export function SourceIcon({ kind, size = 36 }: { kind: SourceKind; size?: number }) {
  const theme = useTheme();
  const [bg, fg] = toneColors(theme.palette.mode, SRC[kind][1]);
  return <Box sx={{ width: size, height: size, borderRadius: "10px", bgcolor: bg, color: fg, display: "grid", placeItems: "center", flex: "none" }}><Icon name={SRC[kind][0]} fontSize="small" /></Box>;
}

export const docStatus = (s: string) => <StatusChip label={s} tone={s === "Indexed" ? "ok" : s === "Needs review" || s === "Held" ? "warn" : s === "Failed" ? "err" : "mut"} />;

export function FileTag({ t }: { t: string }) {
  return <Box component="span" sx={{ fontSize: 10, fontWeight: 700, px: 0.6, py: 0.1, borderRadius: 1, bgcolor: t === "XLS" ? "success.main" : t === "DOC" ? "info.main" : "error.main", color: "#fff", flex: "none" }}>{t}</Box>;
}

/** A dashed drop area that also opens the file picker. */
export function DropFiles({ onFiles, note }: { onFiles: (names: string[]) => void; note: string }) {
  return (
    <Box component="label" sx={{ display: "flex", alignItems: "center", gap: 1.75, p: 2, border: "1.5px dashed", borderColor: "divider", borderRadius: 3.5, cursor: "pointer" }}>
      <input type="file" multiple hidden onChange={(e) => { onFiles([...(e.target.files ?? [])].map((f) => f.name)); }} />
      <Icon name="upload" />
      <Box><b style={{ display: "block", fontSize: 13 }}>Choose files or drop them here</b><Text muted>{note}</Text></Box>
    </Box>
  );
}

export function UploadFiles({ collectionId, onClose }: { collectionId: string; onClose: () => void }) {
  const [files, setFiles] = useState<string[]>([]);
  const [effective, setEff] = useState("");
  const send = useApiSend(api.uploadDocuments);
  return (
    <Modal
      open
      onClose={onClose}
      title="Upload files"
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button onClick={() => { setFiles([...files, "Circular COM-2026-121.pdf", "Spot billing exception codes 2027.xlsx"]); }}>Use sample files</Button>
        <Button variant="contained" disabled={!files.length} loading={send.pending} onClick={() => { send.send(effective ? { files, effective } : { files }, { params: { collectionId }, done: (r) => r.message, then: onClose }); }}>Upload</Button>
      </>}
    >
      <DropFiles onFiles={(n) => { setFiles([...files, ...n]); }} note="Each file is read, checked and indexed. You’re the owner, so they go live without review." />
      {files.map((n) => <Box key={n} sx={{ display: "flex", gap: 1, fontSize: 13 }}><Icon name="file" fontSize="small" />{n}</Box>)}
      <TextField type="date" label="Effective from (optional)" value={effective} onChange={(e) => { setEff(e.target.value); }} slotProps={{ inputLabel: { shrink: true } }} />
    </Modal>
  );
}

const SCOPES = [["drive.readonly", "read files and folders"], ["drive.metadata.readonly", "read sharing, to keep permissions"], ["admin.directory.group.readonly", "map Google groups to your users"]];

export function ConnectDrive({ onClose }: { onClose: () => void }) {
  const [method, setMethod] = useState<"service-account" | "admin-consent">("service-account");
  const [domain, setDomain] = useState("utility.example");
  const [adminEmail, setEmail] = useState("drive-reader@utility.example");
  const send = useApiSend(api.connectGoogleDrive);
  return (
    <Modal open wide onClose={onClose} title="Connect Google Drive" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" startIcon={<Icon name="check" fontSize="small" />} loading={send.pending} onClick={() => { send.send({ method, domain, adminEmail }, { done: (r) => r.message, then: onClose }); }}>Test and connect</Button></>}>
      <Text muted>Done once by an admin. Utinix gets read-only access; files are copied into your data centre and nothing is written back.</Text>
      <Text>1 · How Utinix signs in</Text>
      {([["service-account", "Service account with domain-wide delegation", "Recommended. Your Workspace admin authorises a Utinix service account for read-only scopes."], ["admin-consent", "Admin consent (OAuth)", "A Workspace admin signs in once and approves read-only access."]] as const).map(([k, l, d]) => (
        <FormControlLabel key={k} sx={{ alignItems: "flex-start", m: 0 }} control={<Radio size="small" checked={method === k} onChange={() => { setMethod(k); }} />} label={<Box><b style={{ fontSize: 13 }}>{l}</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>{d}</Box></Box>} />
      ))}
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: "1fr 1fr" }}>
        <TextField label="2 · Workspace domain" value={domain} onChange={(e) => { setDomain(e.target.value); }} />
        <TextField label="Admin email to act as" value={adminEmail} onChange={(e) => { setEmail(e.target.value); }} />
      </Box>
      <Callout>3 · The service account key is uploaded in the secret vault by the admin, encrypted, and never shown again.</Callout>
      <Text>4 · Scopes to authorise in Google Admin console</Text>
      {SCOPES.map(([s, d]) => <Box key={s} sx={{ fontSize: 12 }}><code>https://www.googleapis.com/auth/{s}</code> <Box component="span" sx={{ color: "text.secondary" }}>{d}</Box></Box>)}
    </Modal>
  );
}
