// Interactive controls. Settings controls PATCH their field on change; action buttons POST.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import Slider from "@mui/material/Slider";
import Switch from "@mui/material/Switch";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import TextField from "@mui/material/TextField";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Typography from "@mui/material/Typography";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link as RouterLink, useLocation } from "react-router";
import { apiFetch, buildPath } from "../api/client";
import type { EndpointMeta } from "../api/endpoint";
import type { ActionResult } from "../api/types/common";
import { canWrite } from "../config/capabilities";
import { StatusChip } from "./data";
import { Icon } from "./Icon";
import { useNotify } from "./notify";

type Variant = "primary" | "default" | "danger";
type Params = Record<string, string>;

function useSend<R>(ep: EndpointMeta, params?: Params) {
  const client = useQueryClient();
  const notify = useNotify();
  const section = ep.id.split(".")[0] ?? "";
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => apiFetch<R>(ep.method, buildPath(ep.path, params ?? {}), { body }),
    onSuccess: () => client.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith(`${section}.`) }),
    onError: (e) => { notify(e.message, "error"); },
  });
}

const muiVariant = (v: Variant) => (v === "primary" ? "contained" : "outlined");
const muiColor = (v: Variant) => (v === "danger" ? "error" : "primary");

/** Button that POSTs an action endpoint and shows the API's confirmation. Hidden while the backend
 *  does not serve the endpoint (`canWrite`). */
export function ActionButton(props: { ep: EndpointMeta; params?: Params; label: string; variant?: Variant; body?: Record<string, unknown>; icon?: string }) {
  return canWrite(props.ep) ? <SendButton {...props} /> : null;
}

function SendButton({ ep, params, label, variant = "default", body, icon }: { ep: EndpointMeta; params?: Params; label: string; variant?: Variant; body?: Record<string, unknown>; icon?: string }) {
  const notify = useNotify();
  const send = useSend<ActionResult>(ep, params);
  return (
    <Button
      variant={muiVariant(variant)}
      color={muiColor(variant)}
      loading={send.isPending}
      startIcon={icon ? <Icon name={icon} fontSize="small" /> : undefined}
      onClick={() => { send.mutate(body ?? {}, { onSuccess: (r) => { notify(r.message); } }); }}
    >
      {label}
    </Button>
  );
}

export function NavButton({ to, label, variant = "default", icon }: { to: string; label: string; variant?: Variant; icon?: string }) {
  return <Button component={RouterLink} to={to} variant={muiVariant(variant)} color={muiColor(variant)} startIcon={icon ? <Icon name={icon} fontSize="small" /> : undefined}>{label}</Button>;
}

export function NavLink({ to, children }: { to: string; children: ReactNode }) {
  return <Link component={RouterLink} to={to} underline="hover">{children}</Link>;
}

interface SettingProps<V> {
  /** PATCH endpoint that accepts `{ [field]: value }`. */
  ep: EndpointMeta;
  params?: Params;
  field: string;
  value: V | undefined;
  label: string;
}

/** A setting's value as text, for a setting whose endpoint the backend does not serve yet. */
function ReadOnly({ value }: { value: string }) {
  return <Typography variant="body2" sx={{ fontWeight: 700 }}>{value}</Typography>;
}

export function SettingSwitch({ ep, params, field, value, label }: SettingProps<boolean>) {
  const send = useSend(ep, params);
  if (!canWrite(ep)) return <ReadOnly value={value ? "On" : "Off"} />;
  return <Switch size="small" checked={value ?? false} disabled={send.isPending} onChange={(_, on) => { send.mutate({ [field]: on }); }} slotProps={{ input: { "aria-label": label } }} />;
}

export function SettingCheck({ ep, params, field, value, label }: SettingProps<boolean>) {
  const send = useSend(ep, params);
  if (!canWrite(ep)) return <ReadOnly value={value ? "Yes" : "No"} />;
  return <Checkbox size="small" checked={value ?? false} disabled={send.isPending} onChange={(_, on) => { send.mutate({ [field]: on }); }} slotProps={{ input: { "aria-label": label } }} />;
}

export function SettingSelect({ ep, params, field, value, label, options }: SettingProps<string> & { options: string[] }) {
  const send = useSend(ep, params);
  const all = value && !options.includes(value) ? [value, ...options] : options;
  if (!canWrite(ep)) return <ReadOnly value={value ?? "—"} />;
  return (
    <TextField select size="small" value={value ?? ""} onChange={(e) => { send.mutate({ [field]: e.target.value }); }} slotProps={{ htmlInput: { "aria-label": label } }} sx={{ minWidth: 150 }}>
      {all.map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}
    </TextField>
  );
}

/** Text setting: edited locally, saved on blur. */
export function SettingInput({ ep, params, field, value, label, placeholder, multiline = false }: SettingProps<string> & { placeholder?: string; multiline?: boolean }) {
  const send = useSend(ep, params);
  const [draft, setDraft] = useState<string | null>(null);
  if (!canWrite(ep)) return <ReadOnly value={value ?? "—"} />;
  return (
    <TextField
      size="small"
      fullWidth
      multiline={multiline}
      minRows={multiline ? 3 : undefined}
      value={draft ?? value ?? ""}
      placeholder={placeholder}
      onChange={(e) => { setDraft(e.target.value); }}
      onBlur={() => { if (draft !== null && draft !== value) send.mutate({ [field]: draft }); setDraft(null); }}
      slotProps={{ htmlInput: { "aria-label": label } }}
    />
  );
}

export function SettingSlider({ ep, params, field, value, label, min = 0, max = 100 }: SettingProps<number> & { min?: number; max?: number }) {
  const send = useSend(ep, params);
  if (!canWrite(ep)) return <ReadOnly value={String(value ?? min)} />;
  return <Slider size="small" value={value ?? min} min={min} max={max} valueLabelDisplay="auto" onChangeCommitted={(_, v) => { send.mutate({ [field]: v }); }} aria-label={label} sx={{ maxWidth: 360 }} />;
}

/** A labelled setting: title, optional note, and its control. */
export function SettingRow({ label, note, children }: { label: string; note?: string; children: ReactNode }) {
  return (
    <Box sx={{ display: "flex", gap: 2, alignItems: "center", flexWrap: "wrap", py: 1.25, borderBottom: 1, borderColor: "divider" }}>
      <Box sx={{ flex: "1 1 160px", minWidth: 0 }}>
        <Typography variant="body2" sx={{ fontWeight: 700 }}>{label}</Typography>
        {note ? <Typography variant="caption" color="text.secondary">{note}</Typography> : null}
      </Box>
      {children}
    </Box>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <Box>
      <Typography variant="body2" sx={{ fontWeight: 600, mb: 0.5 }}>{label}</Typography>
      {children}
      {hint ? <Typography variant="caption" color="text.secondary">{hint}</Typography> : null}
    </Box>
  );
}

/** A view filter that only changes what this page shows (no request). */
export function FilterSelect({ label, options }: { label: string; options: string[] }) {
  const [value, setValue] = useState(options[0] ?? "");
  return (
    <TextField select size="small" value={value} onChange={(e) => { setValue(e.target.value); }} slotProps={{ htmlInput: { "aria-label": label } }} sx={{ minWidth: 150 }}>
      {options.map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}
    </TextField>
  );
}

// As .seg: a grey track with the chosen option raised on white.
const segment = {
  bgcolor: "action.hover", borderRadius: "10px", p: 0.375, gap: 0.25,
  "& .MuiToggleButton-root": { border: 0, borderRadius: "8px !important", textTransform: "none", px: 1.5, py: 0.5, fontSize: 13, color: "text.secondary" },
  "& .MuiToggleButton-root.Mui-selected": { bgcolor: "background.paper", color: "text.primary", fontWeight: 500, boxShadow: 1 },
} as const;

/** Segmented choice (.seg). Pass value and onChange to control it; otherwise it keeps its own state. */
export function SegmentFilter({ options, label = "Filter", value: controlled, onChange }: { options: string[]; label?: string; value?: string; onChange?: (v: string) => void }) {
  const [own, setOwn] = useState(options[0] ?? "");
  const value = controlled ?? own;
  return (
    <ToggleButtonGroup size="small" exclusive value={value} aria-label={label} onChange={(_, v: string | null) => { if (v) { setOwn(v); onChange?.(v); } }} sx={segment}>
      {options.map((o) => <ToggleButton key={o} value={o}>{o}</ToggleButton>)}
    </ToggleButtonGroup>
  );
}

export function PageTabs({ tabs }: { tabs: { label: string; to: string; badge?: string }[] }) {
  const { pathname } = useLocation();
  const active = tabs.findIndex((t) => t.to === pathname);
  return (
    <Tabs value={active === -1 ? 0 : active} variant="scrollable" sx={{ borderBottom: 1, borderColor: "divider" }} aria-label="Views">
      {tabs.map((t) => (
        <Tab key={t.to} component={RouterLink} to={t.to} sx={{ textTransform: "none" }} label={<Box sx={{ display: "flex", gap: 1, alignItems: "center" }}>{t.label}{t.badge ? <StatusChip label={t.badge} tone="pri" /> : null}</Box>} />
      ))}
    </Tabs>
  );
}

/** Search box that filters this view only (no request). */
export function SearchBox({ placeholder }: { placeholder: string }) {
  const [value, setValue] = useState("");
  return <TextField size="small" value={value} placeholder={placeholder} onChange={(e) => { setValue(e.target.value); }} slotProps={{ htmlInput: { "aria-label": placeholder } }} sx={{ flex: "1 1 260px", "& .MuiOutlinedInput-root": { borderRadius: "20px", bgcolor: "action.selected" }, "& .MuiOutlinedInput-notchedOutline": { border: 0 } }} />;
}
