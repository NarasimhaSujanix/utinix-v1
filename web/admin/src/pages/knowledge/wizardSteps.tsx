// The six steps of Knowledge › New collection (22 Dec design), each a plain component over the
// draft, so a test can render one step on its own. What is not built in this phase is shown
// disabled with its reason, never mocked (web/AGENTS.md): the five connectors, mirrored and
// per-person access, and owner uploads from the workspace.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import FormControl from "@mui/material/FormControl";
import FormControlLabel from "@mui/material/FormControlLabel";
import FormGroup from "@mui/material/FormGroup";
import FormHelperText from "@mui/material/FormHelperText";
import FormLabel from "@mui/material/FormLabel";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import type { ReactNode } from "react";
import type { CollectionWizard } from "../../api/live/collections";
import { Callout, Columns, Icon, KeyValues, Panel, SettingRow, StatGrid, StatusChip, Text } from "../../components";
import { FilePickButton, SourceIcon } from "./collectionParts";
import { STEPS, formatSize, patterns, perFileDates, precheck, sizeChoices, willUpload, type ChosenFile, type CollectionDraft, type DraftErrors } from "./collectionForm";

export interface StepProps {
  w: CollectionWizard;
  d: CollectionDraft;
  edit: (change: Partial<CollectionDraft>) => void;
  errors: DraftErrors;
  disabled?: boolean | undefined;
}

const members = (n: number) => `${n.toLocaleString("en-IN")} member${n === 1 ? "" : "s"}`;
const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

function Select({ label, value, options, onChange, helperText, disabled }: { label: string; value: string; options: [string, string][]; onChange: (v: string) => void; helperText?: string | undefined; disabled?: boolean | undefined }) {
  return (
    // displayEmpty: an option whose value is "" (None, You) is shown when chosen, not a blank.
    <TextField select label={label} value={value} helperText={helperText} disabled={disabled} onChange={(e) => { onChange(e.target.value); }} slotProps={{ select: { displayEmpty: true }, inputLabel: { shrink: true } }}>
      {options.map(([v, l]) => <MenuItem key={v} value={v}>{l}</MenuItem>)}
    </TextField>
  );
}

const same = (options: string[]): [string, string][] => options.map((o) => [o, o]);

/** The step list: each step a button; one may jump back, or forward to the next step only. */
export function Stepper({ step, onStep }: { step: number; onStep: (i: number) => void }) {
  return (
    <Box component="nav" aria-label="Steps of the new collection">
      <Box component="ol" sx={{ display: "flex", gap: 0.75, flexWrap: "wrap", listStyle: "none", m: 0, p: 0 }}>
        {STEPS.map((s, i) => (
          <li key={s}>
            <Button
              size="small"
              disabled={i > step + 1}
              color={i === step ? "primary" : "inherit"}
              variant={i === step ? "contained" : "outlined"}
              aria-current={i === step ? "step" : undefined}
              aria-label={`Step ${String(i + 1)} of ${String(STEPS.length)}: ${s}${i < step ? ", done" : ""}`}
              startIcon={i < step ? <Icon name="check" sx={{ fontSize: 14 }} /> : undefined}
              sx={{ borderRadius: 4 }}
              onClick={() => { if (i <= step + 1) onStep(i); }}
            >
              {i < step ? s : `${String(i + 1)} ${s}`}
            </Button>
          </li>
        ))}
      </Box>
    </Box>
  );
}

// ---- 1 Basics ----------------------------------------------------------------------------------

export function BasicsStep({ w, d, edit, errors, disabled, meId = "" }: StepProps & { meId?: string }) {
  const meIsOwner = w.owners.some((o) => o.id === meId);
  const owner = d.ownerId || (meIsOwner ? meId : "");
  const owners: [string, string][] = [
    ...(meIsOwner ? [] : [["", "You (the creator)"] as [string, string]]),
    ...w.owners.map((o): [string, string] => [o.id, `${o.name}${o.id === meId ? " (you)" : ""}${o.department ? ` · ${o.department}` : ""}`]),
  ];
  return (
    <>
      <TextField
        label="Name"
        required
        placeholder="e.g. Commercial circulars 2020–2026"
        value={d.name}
        disabled={disabled}
        error={errors.name !== undefined}
        helperText={errors.name}
        onChange={(e) => { edit({ name: e.target.value }); }}
      />
      <TextField label="What is in it, and who is it for?" placeholder="Shown to assistant owners when they choose collections" multiline minRows={3} value={d.description} disabled={disabled} onChange={(e) => { edit({ description: e.target.value }); }} />
      <Columns cols={2}>
        <Select label="Department" value={d.department} disabled={disabled} options={[["", "None"], ...w.departmentOptions.map((o): [string, string] => [o.id, o.name])]} onChange={(v) => { edit({ department: v }); }} helperText="From the directory." />
        <Select
          label="Knowledge owner"
          value={owner}
          disabled={disabled}
          options={owners}
          onChange={(v) => { edit({ ownerId: v === meId ? "" : v }); }}
          helperText="Keeps it current. Must be a knowledge owner or platform admin; the server checks the role."
        />
      </Columns>
    </>
  );
}

// ---- 2 Sources ---------------------------------------------------------------------------------

/** The chosen files: why one will be left out, its date when the collection asks for one, remove. */
export function ChosenFiles({ files, d, w, onRemove, onDate, disabled }: { files: ChosenFile[]; d: CollectionDraft; w: CollectionWizard; onRemove?: (key: string) => void; onDate?: (key: string, date: string) => void; disabled?: boolean | undefined }) {
  if (!files.length) return null;
  const dated = perFileDates(d);
  return (
    <Box component="ul" aria-label="Chosen files" sx={{ listStyle: "none", m: 0, p: 0, display: "flex", flexDirection: "column", gap: 0.75 }}>
      {files.map((f) => {
        const out = precheck(f.file, d, w.fileTypeOptions);
        return (
          <Box component="li" key={f.key} sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap", fontSize: 13 }}>
            <Icon name="file" fontSize="small" />
            <Box component="span" sx={{ flex: 1, minWidth: 160, overflowWrap: "anywhere" }}>{f.file.name}</Box>
            <Text muted>{formatSize(f.file.size)}</Text>
            {out ? <StatusChip label="Left out" tone="warn" /> : null}
            {dated && !out && onDate ? (
              <TextField
                type="date"
                size="small"
                label="Effective from"
                required
                value={f.date}
                disabled={disabled}
                onChange={(e) => { onDate(f.key, e.target.value); }}
                slotProps={{ inputLabel: { shrink: true }, htmlInput: { "aria-label": `Effective from, ${f.file.name}` } }}
              />
            ) : null}
            {onRemove ? <IconButton size="small" aria-label={`Remove ${f.file.name}`} disabled={disabled} onClick={() => { onRemove(f.key); }}><Icon name="x" fontSize="small" /></IconButton> : null}
            {out ? <Box sx={{ flexBasis: "100%", pl: 3.5 }}><Text muted>{out}</Text></Box> : null}
          </Box>
        );
      })}
    </Box>
  );
}

export function SourcesStep({ w, d, files, picking, onPick, onFiles, onRemove, onDate, disabled }: Omit<StepProps, "edit" | "errors"> & {
  files: ChosenFile[];
  picking: boolean;
  onPick: (open: boolean) => void;
  onFiles: (files: File[]) => void;
  onRemove: (key: string) => void;
  onDate: (key: string, date: string) => void;
}) {
  const total = files.reduce((n, f) => n + f.file.size, 0);
  return (
    <>
      <Text muted>Where do the documents come from? Uploads are added by hand, now or later. Synced sources need a connector, and none is connected in this phase.</Text>
      <Columns cols={3}>
        {w.sourceTypes.map((t) => {
          const added = t.kind === "upload" && files.length > 0;
          const on = t.available && picking && t.kind === "upload";
          return (
            <ButtonBase
              key={t.kind}
              disabled={!t.available || disabled}
              aria-disabled={!t.available || undefined}
              aria-pressed={t.available ? on : undefined}
              aria-label={`${t.label}${t.available ? "" : `, ${t.connector || "not available"}`}`}
              onClick={() => { if (t.available && t.kind === "upload") onPick(!picking); }}
              sx={{ display: "flex", flexDirection: "column", alignItems: "stretch", gap: 0.75, p: 1.75, textAlign: "left", border: on ? "2px solid" : "1px solid", borderColor: on ? "primary.main" : "divider", borderRadius: 3, opacity: t.available ? 1 : 0.6 }}
            >
              <Box sx={{ display: "flex", alignItems: "center" }}>
                <SourceIcon kind={t.kind} />
                <Box sx={{ flex: 1 }} />
                {added ? <StatusChip label="Added" tone="ok" /> : t.connector ? <StatusChip label={t.connector} tone="warn" /> : null}
              </Box>
              <b style={{ fontSize: 13 }}>{t.label}</b>
              <Box sx={{ fontSize: 12, color: "text.secondary" }}>{t.description}</Box>
            </ButtonBase>
          );
        })}
      </Columns>
      {picking ? (
        <Box sx={{ p: 2, border: "1.5px solid", borderColor: "primary.main", borderRadius: 3, display: "flex", flexDirection: "column", gap: 1.5 }}>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1.25 }}><SourceIcon kind="upload" /><b>Upload files</b></Box>
          <Box><FilePickButton label="Choose files" variant="outlined" disabled={disabled ?? false} onFiles={onFiles} /></Box>
          <Text muted>Files upload after the collection is created. The owner and editors can upload more later from the collection.</Text>
          <Box><Button variant="contained" onClick={() => { onPick(false); }}>Done</Button></Box>
        </Box>
      ) : null}
      {files.length ? (
        <Panel title="Sources in this collection" outlined>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
            <SourceIcon kind="upload" size={26} />
            <Box sx={{ flex: 1 }}><b>Upload files</b></Box>
            <Text muted>{`${String(files.length)} file${files.length === 1 ? "" : "s"} · ${formatSize(total)}`}</Text>
          </Box>
          <ChosenFiles files={files} d={d} w={w} onRemove={onRemove} onDate={onDate} disabled={disabled} />
        </Panel>
      ) : null}
    </>
  );
}

// ---- 3 What to include -------------------------------------------------------------------------

export function IncludeStep({ w, d, edit, errors, disabled, files = [] }: StepProps & { files?: ChosenFile[] }) {
  const left = files.length - willUpload(files, d, w.fileTypeOptions).length;
  return (
    <>
      <FormControl component="fieldset" required error={errors.fileTypes !== undefined} disabled={disabled}>
        <FormLabel component="legend">File types</FormLabel>
        <FormGroup row sx={{ gap: 1 }}>
          {w.fileTypeOptions.map((t) => (
            <FormControlLabel
              key={t.label}
              sx={{ border: "1px solid", borderColor: "divider", borderRadius: 2, pr: 1.5, m: 0 }}
              control={<Checkbox size="small" checked={d.fileTypes.includes(t.label)} onChange={() => { edit({ fileTypes: toggle(d.fileTypes, t.label) }); }} />}
              label={t.label}
            />
          ))}
        </FormGroup>
        <FormHelperText>{errors.fileTypes ?? "The server refuses a file of any other type."}</FormHelperText>
      </FormControl>
      <TextField label="Leave out files matching" helperText="Comma-separated patterns on the file name, checked by the server. Drafts, archives and temporary files are left out by default." value={d.exclude} disabled={disabled} onChange={(e) => { edit({ exclude: e.target.value }); }} />
      <Columns cols={3}>
        <TextField
          type="date"
          label="Only files changed after"
          helperText="Uses each file’s last-modified time in this browser, so it filters only the files chosen here."
          value={d.after}
          disabled={disabled}
          onChange={(e) => { edit({ after: e.target.value }); }}
          slotProps={{ inputLabel: { shrink: true } }}
        />
        <Select label="Largest file" value={String(d.maxFileMb)} disabled={disabled} options={sizeChoices(w.maxFileMb).map((mb): [string, string] => [String(mb), `${String(mb)} MB`])} onChange={(v) => { edit({ maxFileMb: Number(v) }); }} helperText="Checked by the server." />
        <Select label="Duplicates" value={d.duplicates} disabled={disabled} options={same(["Keep one copy", "Keep all"])} onChange={(v) => { edit({ duplicates: v === "Keep all" ? "Keep all" : "Keep one copy" }); }} helperText="Keep one copy: a file already in the collection is refused." />
      </Columns>
      {left ? <Text muted>{`${String(left)} of the chosen files will be left out; the Sources step says why.`}</Text> : null}
      <Callout>Scanned pages and photos are read only when OCR is switched on for this deployment (UTINIX_LENS_OCR). It is off unless an operator turns it on; then a page with no text layer is refused as needing OCR.</Callout>
    </>
  );
}

// ---- 4 Access ----------------------------------------------------------------------------------

const ACCESS: [string, string, string, boolean][] = [
  ["groups", "Everyone in chosen groups", "People in any chosen group can find these documents in answers. Nobody else can.", true],
  ["mirror", "Mirror the source’s permissions", "Needs a connector; none is connected in this phase.", false],
  ["people", "Only named people", "Search filters by group, not by person, so this is not available yet.", false],
];

export function AccessStep({ w, d, edit, errors, disabled }: StepProps) {
  return (
    <>
      <FormControl component="fieldset" disabled={disabled}>
        <FormLabel component="legend">Who can find these documents in answers?</FormLabel>
        <RadioGroup value="groups" sx={{ gap: 1 }}>
          {ACCESS.map(([k, label, note, real]) => (
            <FormControlLabel
              key={k}
              value={k}
              disabled={!real}
              sx={{ alignItems: "flex-start", m: 0, p: 1.25, border: "1px solid", borderColor: "divider", borderRadius: 2 }}
              control={<Radio size="small" />}
              label={<Box><b style={{ fontSize: 13 }}>{label}</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>{note}</Box></Box>}
            />
          ))}
        </RadioGroup>
      </FormControl>
      <FormControl component="fieldset" required error={errors.groups !== undefined} disabled={disabled}>
        <FormLabel component="legend">Groups</FormLabel>
        {w.groups.length ? (
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75, mt: 0.75 }}>
            {w.groups.map((g) => {
              const on = d.groups.includes(g.name);
              return <Chip key={g.name} component="button" type="button" disabled={disabled} clickable aria-pressed={on} color={on ? "primary" : "default"} variant={on ? "filled" : "outlined"} label={`${g.name} · ${members(g.members)}`} onClick={() => { edit({ groups: toggle(d.groups, g.name) }); }} />;
            })}
          </Box>
        ) : <Callout severity="error">There are no groups to choose from yet. Ask a platform admin to set up groups, then create the collection.</Callout>}
        <FormHelperText>{errors.groups ?? "At least one. Only these groups can find its documents."}</FormHelperText>
      </FormControl>
      <Columns cols={2}>
        <Select label="Sensitivity" value={d.sensitivity} disabled={disabled} options={same(w.sensitivities)} onChange={(v) => { edit({ sensitivity: v }); }} helperText="Shown with every passage from this collection." />
        <Select
          label="Personal data in documents"
          value={d.pii}
          disabled={disabled}
          options={same(w.piiRules)}
          onChange={(v) => { edit({ pii: v }); }}
          helperText="Aadhaar, phone and consumer numbers are always masked, with no way to unmask. Hold keeps a document in which anything was masked out of search until another knowledge owner accepts it."
        />
      </Columns>
      <SettingRow label="Assistant owners can add documents from the workspace" note="Comes in a later phase">
        <Switch size="small" checked={false} disabled slotProps={{ input: { "aria-label": "Assistant owners can add documents from the workspace (comes in a later phase)" } }} />
      </SettingRow>
    </>
  );
}

// ---- 5 Reading & refresh -----------------------------------------------------------------------

export const VERSIONS_TEXT = "A file with the same name is a newer version of the same document. The version with the later effective date is in force; the older one stops being in force and is kept. A version whose date is not after the current one’s is refused.";

export function ReadingStep({ w, d, edit, errors, disabled, children }: StepProps & { children?: ReactNode }) {
  return (
    <>
      <Columns cols={2}>
        <Select label="Reading profile" value={d.profile} disabled={disabled} options={same(w.profiles)} onChange={(v) => { edit({ profile: v }); }} helperText="How Lens reads the documents: quality first, tables cross-checked." />
        <Select label="Effective date comes from" value={d.effectiveFrom} disabled={disabled} options={same(w.effectiveFrom)} onChange={(v) => { edit({ effectiveFrom: v }); }} helperText="When the upload has no date of its own." />
      </Columns>
      {perFileDates(d) ? (
        <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
          <Text>Set each file’s effective date</Text>
          {children ?? <Text muted>No files chosen yet. Files added later from the collection ask for a date.</Text>}
          {errors.dates ? <FormHelperText error>{errors.dates}</FormHelperText> : null}
        </Box>
      ) : null}
      <KeyValues items={[{ label: "When a newer version arrives", value: VERSIONS_TEXT }]} />
      <Callout>Uploads don’t need a refresh. Refresh schedules and what happens to files deleted at the source apply to connectors, and none is connected in this phase.</Callout>
    </>
  );
}

// ---- 6 Review ----------------------------------------------------------------------------------

export function ReviewStep({ w, d, files, meId = "" }: { w: CollectionWizard; d: CollectionDraft; files: ChosenFile[]; meId?: string }) {
  const going = willUpload(files, d, w.fileTypeOptions);
  const left = files.length - going.length;
  const owner = w.owners.find((o) => o.id === (d.ownerId || meId))?.name ?? "You";
  const department = w.departmentOptions.find((o) => o.id === d.department)?.name ?? "None";
  const exclude = patterns(d.exclude);
  return (
    <>
      <Panel title={d.name.trim() || "New collection"} outlined>
        <KeyValues items={[
          { label: "Department", value: department },
          { label: "Knowledge owner", value: owner },
          { label: "Sources", value: going.length ? `Upload files · ${String(going.length)} file${going.length === 1 ? "" : "s"}` : "Upload files · none yet (add them later)" },
          { label: "Includes", value: `${d.fileTypes.join(", ") || "No types"} · up to ${String(d.maxFileMb)} MB · ${d.duplicates}${exclude.length ? ` · leaves out ${exclude.join(", ")}` : ""}${d.after ? ` · changed after ${d.after}` : ""}` },
          { label: "Access", value: `Groups: ${d.groups.join(", ") || "none"} · ${d.sensitivity}` },
          { label: "Personal data", value: d.pii },
          { label: "Reading", value: d.profile },
          { label: "Effective date", value: d.effectiveFrom },
          { label: "Refresh", value: "Uploads don’t need a refresh" },
        ]} />
      </Panel>
      <StatGrid stats={[
        { label: "Files chosen", value: String(going.length), tone: "pri", icon: "file", ...(left ? { note: `${String(left)} left out` } : {}) },
        { label: "Total size", value: formatSize(going.reduce((n, f) => n + f.file.size, 0)), tone: "sec", icon: "server" },
      ]} />
      <Callout>Files are copied into your Utinix store, checked, scanned for viruses and read before anyone can find them.</Callout>
    </>
  );
}
