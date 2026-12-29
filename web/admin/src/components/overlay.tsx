// Side panels and dialogs, styled as the design's .drawer (480 px, from the right) and .modal
// (540 px, or 760 px when wide). Pages keep which one is open in their own state.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import Dialog from "@mui/material/Dialog";
import MuiDrawer from "@mui/material/Drawer";
import IconButton from "@mui/material/IconButton";
import Typography from "@mui/material/Typography";
import { useId, type ChangeEvent, type ReactNode } from "react";
import { useTheme } from "@mui/material/styles";
import { toneColors, type Tone } from "../theme";
import { Icon } from "./Icon";

/** The tinted square icon at the top of a side panel (.ico-box). */
export function IconBox({ icon, tone = "pri" }: { icon: string; tone?: Tone }) {
  const [bg, fg] = toneColors(useTheme().palette.mode, tone);
  return (
    <Box sx={{ width: 40, height: 40, borderRadius: "10px", display: "flex", alignItems: "center", justifyContent: "center", flex: "none", bgcolor: bg, color: fg }}>
      <Icon name={icon} />
    </Box>
  );
}

function CloseButton({ onClose }: { onClose: () => void }) {
  return (
    <IconButton aria-label="Close" onClick={onClose} sx={{ width: 34, height: 34, borderRadius: "8px" }}>
      <Icon name="x" fontSize="small" />
    </IconButton>
  );
}

export interface SidePanelProps {
  open: boolean;
  onClose: () => void;
  title: string;
  sub?: ReactNode;
  icon?: ReactNode;
  footer?: ReactNode;
  children: ReactNode;
}

/** A panel that slides in from the right with a header, a scrolling body and a footer of buttons. */
export function SidePanel({ open, onClose, title, sub, icon, footer, children }: SidePanelProps) {
  const id = useId();
  return (
    <MuiDrawer
      anchor="right"
      open={open}
      onClose={onClose}
      slotProps={{ paper: { role: "dialog", "aria-modal": true, "aria-labelledby": id, sx: { width: 480, maxWidth: "100vw", display: "flex", flexDirection: "column" } } }}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, px: 2.5, py: 2.25, borderBottom: 1, borderColor: "divider" }}>
        {icon}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography id={id} component="h2" sx={{ fontSize: 18, fontWeight: 600 }}>{title}</Typography>
          {sub ? <Typography sx={{ fontSize: 13, color: "text.secondary" }}>{sub}</Typography> : null}
        </Box>
        <CloseButton onClose={onClose} />
      </Box>
      <Box sx={{ p: 2.5, overflowY: "auto", display: "flex", flexDirection: "column", gap: 2.25, flex: 1, "& > *": { flexShrink: 0 } }}>{children}</Box>
      {footer ? <Box sx={{ display: "flex", justifyContent: "flex-end", gap: 1, px: 2.5, py: 1.75, borderTop: 1, borderColor: "divider" }}>{footer}</Box> : null}
    </MuiDrawer>
  );
}

export interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  wide?: boolean;
  footer?: ReactNode;
  children: ReactNode;
}

/** A centred dialog: title, body and a right-aligned row of buttons. */
export function Modal({ open, onClose, title, wide = false, footer, children }: ModalProps) {
  const id = useId();
  return (
    <Dialog
      open={open}
      onClose={onClose}
      aria-labelledby={id}
      scroll="body"
      slotProps={{ paper: { sx: { width: wide ? 760 : 540, maxWidth: "calc(100% - 32px)", borderRadius: "18px", m: 2, mt: "9vh", verticalAlign: "top" } } }}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.25, px: 2.75, pt: 2.5, pb: 0.75 }}>
        <Typography id={id} component="h2" sx={{ fontSize: 19, fontWeight: 700, flex: 1 }}>{title}</Typography>
        <CloseButton onClose={onClose} />
      </Box>
      <Box sx={{ px: 2.75, pt: 1.5, pb: 1, display: "flex", flexDirection: "column", gap: 2 }}>{children}</Box>
      {footer ? <Box sx={{ display: "flex", justifyContent: "flex-end", gap: 1, px: 2.75, pt: 1.75, pb: 2.5 }}>{footer}</Box> : null}
    </Dialog>
  );
}

/** A small bold label above a group of fields (.lbl). */
export function Label({ children, htmlFor }: { children: ReactNode; htmlFor?: string }) {
  return (
    <Typography component={htmlFor ? "label" : "span"} {...(htmlFor ? { htmlFor } : {})} sx={{ fontSize: 13, fontWeight: 600, display: "block" }}>
      {children}
    </Typography>
  );
}

/** Small muted help text (.hint / .xs.mut). */
export function Hint({ children }: { children: ReactNode }) {
  return <Typography component="span" sx={{ fontSize: 12.5, color: "text.secondary", display: "block" }}>{children}</Typography>;
}

/** A pill that toggles on and off (.chip / .chip.on). */
export function ToggleChip({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return (
    <Box
      component="button"
      type="button"
      aria-pressed={on}
      onClick={onClick}
      sx={{
        display: "inline-flex", alignItems: "center", gap: 0.75, height: 30, px: 1.5, borderRadius: "15px", fontSize: 13, cursor: "pointer",
        border: 1, borderColor: on ? "text.primary" : "divider", bgcolor: on ? "text.primary" : "background.paper", color: on ? "background.paper" : "text.primary",
        fontFamily: "inherit", whiteSpace: "nowrap",
        "&:hover": on ? {} : { bgcolor: "action.hover" },
      }}
    >
      {children}
    </Box>
  );
}

/** A text-styled button that opens something on the same page (.lnk). */
export function LinkButton({ onClick, children }: { onClick: () => void; children: ReactNode }) {
  return (
    <Box
      component="button"
      type="button"
      onClick={onClick}
      sx={{ background: "none", border: 0, p: 0, color: "primary.main", cursor: "pointer", font: "inherit", textDecoration: "underline", textUnderlineOffset: "2px" }}
    >
      {children}
    </Box>
  );
}

/** "Are you sure?" with the consequence spelled out; a danger action gets a red button. */
export function ConfirmDialog({ open, title, text, confirm, danger = true, pending = false, onConfirm, onClose }: {
  open: boolean;
  title: string;
  text: ReactNode;
  confirm: string;
  danger?: boolean;
  pending?: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="contained" color={danger ? "error" : "primary"} loading={pending} onClick={onConfirm}>{confirm}</Button>
        </>
      }
    >
      <Typography sx={{ color: "text.secondary", m: 0 }}>{text}</Typography>
    </Modal>
  );
}

/** A row with a checkbox, a label and something on the right, as in the design's pickers. */
export function CheckRow({ checked, disabled = false, onChange, children, aside }: { checked: boolean; disabled?: boolean; onChange: (on: boolean) => void; children: ReactNode; aside?: ReactNode }) {
  return (
    <Box component="label" sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13, py: 0.6, borderBottom: 1, borderColor: "divider", cursor: disabled ? "default" : "pointer", opacity: disabled ? 0.7 : 1 }}>
      <Checkbox size="small" checked={checked} disabled={disabled} onChange={(e) => { onChange(e.target.checked); }} sx={{ p: 0.25 }} />
      <Box sx={{ flex: 1, minWidth: 0 }}>{children}</Box>
      {aside}
    </Box>
  );
}

/** A grey pill search field that filters a list on the page (.srch). */
export function FilterField({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <Box component="label" sx={{ display: "flex", alignItems: "center", gap: 1, height: 40, px: 1.75, borderRadius: "20px", bgcolor: "action.hover", color: "text.secondary", minWidth: 240 }}>
      <Icon name="search" fontSize="small" />
      <Box component="input" value={value} placeholder={placeholder} aria-label={placeholder} onChange={(e: ChangeEvent<HTMLInputElement>) => { onChange(e.target.value); }}
        sx={{ border: 0, bgcolor: "transparent", outline: "none", width: "100%", fontSize: 14, color: "text.primary", fontFamily: "inherit" }} />
    </Box>
  );
}
