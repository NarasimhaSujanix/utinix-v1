import { useRef, useState } from "react";
import { Icon } from "@iconify/react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import IconButton from "@mui/material/IconButton";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import MenuList from "@mui/material/MenuList";
import ListItemIcon from "@mui/material/ListItemIcon";
import MenuItemText from "@mui/material/ListItemText";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import Dialog from "components/common/Dialog";
import CapacityBar from "components/common/CapacityBar";
import ConfirmDialog from "components/sections/projects/ConfirmDialog";
import type { ProjectFile } from "services/api/types";

export interface ProjectKnowledgeProps {
  files: ProjectFile[];
  capacityPct: number;
  onUploadFiles: (files: File[]) => Promise<void> | void;
  onAddText: (title: string, content: string) => Promise<void> | void;
  onLinkSharePoint: (folder: string) => Promise<void> | void;
  onSync: () => void;
  onDelete: (file: ProjectFile) => Promise<void> | void;
  onOpenFile: (file: ProjectFile) => void;
}

const FileBox = ({ type }: { type: string }): JSX.Element => (
  <Box
    component="span"
    sx={{
      width: 30,
      height: 30,
      borderRadius: 1,
      display: "inline-flex",
      alignItems: "center",
      justifyContent: "center",
      fontSize: 9.5,
      fontWeight: 700,
      flexShrink: 0,
      bgcolor: type === "XLS" || type === "CSV" ? "var(--color-ok-l)" : type === "DOC" ? "var(--color-secondary-l)" : "var(--color-primary-l)",
      color: type === "XLS" || type === "CSV" ? "var(--color-ok-t)" : type === "DOC" ? "var(--color-secondary-t)" : "var(--color-primary-t)",
    }}
  >
    {type}
  </Box>
);

const SP_FOLDERS = [
  "Billing Operations / Monthly MIS",
  "Commercial / Circulars",
  "Smart Meter PMO / Weekly reports",
];

type Modal = "text" | "sharepoint" | null;

interface RowKey {
  key: string;
  target: EventTarget;
  currentTarget: EventTarget;
}

/** Enter or Space on the row itself opens the file. Keys from a control inside the row
 *  (the Remove button) bubble up here too; those belong to the control, so they are ignored. */
export const rowKeyOpensFile = (e: RowKey): boolean =>
  e.target === e.currentTarget && (e.key === "Enter" || e.key === " ");

const ProjectKnowledge = ({
  files,
  capacityPct,
  onUploadFiles,
  onAddText,
  onLinkSharePoint,
  onSync,
  onDelete,
  onOpenFile,
}: ProjectKnowledgeProps): JSX.Element => {
  const [menuEl, setMenuEl] = useState<HTMLElement | null>(null);
  const [modal, setModal] = useState<Modal>(null);
  const [toDelete, setToDelete] = useState<ProjectFile | null>(null);
  const [textTitle, setTextTitle] = useState("");
  const [textBody, setTextBody] = useState("");
  const [folder, setFolder] = useState(SP_FOLDERS[0] ?? "");
  const fileInput = useRef<HTMLInputElement | null>(null);

  const onPickFiles = (e: React.ChangeEvent<HTMLInputElement>): void => {
    const picked = Array.from(e.target.files ?? []);
    if (picked.length > 0) void onUploadFiles(picked);
    e.target.value = "";
  };

  const closeModal = (): void => { setModal(null); };

  return (
    <Stack spacing={3}>
      <Stack direction="row" spacing={2} sx={{ alignItems: "center", flexWrap: "wrap", rowGap: 1.5 }}>
        <Box sx={{ flex: "1 1 300px", maxWidth: 520 }}>
          <CapacityBar usedPct={capacityPct} detailText={`${String(capacityPct)}% of project capacity used - files are searched automatically in every chat in this project`} />
        </Box>
        <Button startIcon={<Icon icon="material-symbols:sync-rounded" width={18} />} onClick={onSync}>
          Sync SharePoint
        </Button>
        <Button
          variant="contained"
          aria-haspopup="menu"
          onClick={(e) => { setMenuEl(e.currentTarget); }}
          startIcon={<Icon icon="material-symbols:add-rounded" width={18} />}
        >
          Add content
        </Button>
        <input ref={fileInput} type="file" multiple hidden onChange={onPickFiles} aria-label="Upload files" />
      </Stack>
      <Menu anchorEl={menuEl} open={menuEl !== null} onClose={() => { setMenuEl(null); }}>
        <MenuList sx={{ minWidth: 230 }}>
          <MenuItem onClick={() => { setMenuEl(null); fileInput.current?.click(); }}>
            <ListItemIcon><Icon icon="material-symbols:upload-rounded" width={18} /></ListItemIcon>
            <MenuItemText>Upload files</MenuItemText>
          </MenuItem>
          <MenuItem onClick={() => { setMenuEl(null); setModal("sharepoint"); }}>
            <ListItemIcon><Icon icon="material-symbols:folder-open-outline-rounded" width={18} /></ListItemIcon>
            <MenuItemText>Link a SharePoint folder</MenuItemText>
          </MenuItem>
          <MenuItem onClick={() => { setMenuEl(null); setModal("text"); }}>
            <ListItemIcon><Icon icon="material-symbols:text-fields-rounded" width={18} /></ListItemIcon>
            <MenuItemText>Add text content</MenuItemText>
          </MenuItem>
        </MenuList>
      </Menu>

      <Paper elevation={0} sx={{ borderRadius: 3, border: "1px solid var(--color-line)", overflow: "hidden", bgcolor: "var(--color-surface)" }}>
        <TableContainer>
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell sx={{ width: "46%" }}>Name</TableCell>
                <TableCell>Size</TableCell>
                <TableCell>Added by</TableCell>
                <TableCell>Date</TableCell>
                <TableCell align="right"><span style={{ position: "absolute", left: -9999 }}>Actions</span></TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {files.map((f) => (
                <TableRow key={f.id} hover onClick={() => { onOpenFile(f); }} tabIndex={0} role="link" onKeyDown={(e) => { if (rowKeyOpensFile(e)) { e.preventDefault(); onOpenFile(f); } }} sx={{ cursor: "pointer" }}>
                  <TableCell>
                    <Stack direction="row" spacing={1.5} sx={{ alignItems: "center" }}>
                      <FileBox type={f.type} />
                      <span>{f.name}</span>
                    </Stack>
                  </TableCell>
                  <TableCell>{f.size}</TableCell>
                  <TableCell>{f.addedBy}</TableCell>
                  <TableCell sx={{ color: "text.secondary" }}>{f.addedAt}</TableCell>
                  <TableCell align="right" onClick={(e) => { e.stopPropagation(); }}>
                    <IconButton size="small" aria-label={`Remove ${f.name}`} onClick={() => { setToDelete(f); }}>
                      <Icon icon="material-symbols:delete-outline-rounded" width={18} />
                    </IconButton>
                  </TableCell>
                </TableRow>
              ))}
              {files.length === 0 && (
                <TableRow>
                  <TableCell colSpan={5} sx={{ color: "text.secondary" }}>No files yet.</TableCell>
                </TableRow>
              )}
            </TableBody>
          </Table>
        </TableContainer>
      </Paper>

      <Dialog
        open={modal === "text"}
        onClose={closeModal}
        title="Add text content"
        actions={
          <>
            <Button onClick={closeModal}>Cancel</Button>
            <Button
              variant="contained"
              onClick={() => {
                void Promise.resolve(onAddText(textTitle, textBody)).then(() => {
                  setTextTitle("");
                  setTextBody("");
                  closeModal();
                });
              }}
            >
              Add
            </Button>
          </>
        }
      >
        <Stack spacing={2} sx={{ pt: 1 }}>
          <TextField label="Title" placeholder="e.g. Glossary of billing terms" value={textTitle} onChange={(e) => { setTextTitle(e.target.value); }} />
          <TextField label="Content" multiline minRows={6} value={textBody} onChange={(e) => { setTextBody(e.target.value); }} />
        </Stack>
      </Dialog>

      <Dialog
        open={modal === "sharepoint"}
        onClose={closeModal}
        title="Link a SharePoint folder"
        actions={
          <>
            <Button onClick={closeModal}>Cancel</Button>
            <Button
              variant="contained"
              onClick={() => {
                void Promise.resolve(onLinkSharePoint(folder)).then(closeModal);
              }}
            >
              Link folder
            </Button>
          </>
        }
      >
        <TextField select fullWidth label="Folder" value={folder} onChange={(e) => { setFolder(e.target.value); }} sx={{ mt: 1 }}>
          {SP_FOLDERS.map((f) => (
            <MenuItem key={f} value={f}>{f}</MenuItem>
          ))}
        </TextField>
        <Typography variant="caption" sx={{ display: "block", mt: 1.5, color: "text.secondary" }}>
          Kept in sync - checks every hour.
        </Typography>
      </Dialog>

      <ConfirmDialog
        open={toDelete !== null}
        title="Remove file?"
        body={toDelete === null ? "" : `"${toDelete.name}" will no longer be used in this project's chats.`}
        confirmLabel="Remove"
        onClose={() => { setToDelete(null); }}
        onConfirm={() => (toDelete === null ? undefined : onDelete(toDelete))}
      />
    </Stack>
  );
};

export default ProjectKnowledge;
