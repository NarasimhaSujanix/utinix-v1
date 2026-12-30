// Knowledge › New collection (/knowledge/new). Live: GET /admin/v1/collections/wizard and
// POST /admin/v1/collections (AD-KN-02), then, for files chosen here, POST /admin/v1/uploads and
// POST /admin/v1/ingestions per file (AD-KN-17). Name, description, sensitivity and the groups who
// can find its documents; connectors, schedules, reading profiles and personal-data choices are
// not built yet, so they are hidden, not mocked (web/AGENTS.md). Identity comes from the session
// cookie only (I-2): the form never says who is asking or who owns the collection.
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControl from "@mui/material/FormControl";
import FormControlLabel from "@mui/material/FormControlLabel";
import FormGroup from "@mui/material/FormGroup";
import FormHelperText from "@mui/material/FormHelperText";
import FormLabel from "@mui/material/FormLabel";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type SyntheticEvent } from "react";
import { useNavigate } from "react-router";
import { collectionKeys, createCollection, getCollectionWizard, type CollectionRow, type CollectionWizard, type NewCollection } from "../../api/live/collections";
import { Icon, Loadable, PageHeader, Panel, Section, Text } from "../../components";
import { createErrorText, startDraft, toNewCollection, validateDraft, type CollectionDraft } from "./collectionForm";
import { FilePickButton, UploadList, useCollectionUploads } from "./collectionParts";

const members = (n: number) => `${n.toLocaleString("en-IN")} member${n === 1 ? "" : "s"}`;

function NewCollectionForm({ w }: { w: CollectionWizard }) {
  const [d, setD] = useState<CollectionDraft>(() => startDraft(w));
  const [files, setFiles] = useState<File[]>([]);
  const [tried, setTried] = useState(false);
  // One key per draft: resending the same draft is a no-op on the server, a changed one is new.
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [created, setCreated] = useState<CollectionRow | null>(null);
  const uploads = useCollectionUploads();
  const client = useQueryClient();
  const navigate = useNavigate();
  const create = useMutation({ mutationFn: (body: NewCollection) => createCollection(body, key) });
  const errors = validateDraft(d);
  const locked = created !== null || create.isPending;

  const edit = (change: Partial<CollectionDraft>) => { setD((prev) => ({ ...prev, ...change })); setKey(crypto.randomUUID()); };
  const toggle = (group: string) => { edit({ groups: d.groups.includes(group) ? d.groups.filter((g) => g !== group) : [...d.groups, group] }); };
  const open = (row: CollectionRow) => { void navigate(`/collection/${encodeURIComponent(row.id)}`); };

  const submit = (e: SyntheticEvent) => {
    e.preventDefault();
    setTried(true);
    if (Object.keys(errors).length) return;
    const afterCreate = async (row: CollectionRow) => {
      setCreated(row);
      await client.invalidateQueries({ queryKey: collectionKeys.all });
      const allAdded = files.length ? await uploads.run(row.id, files) : true;
      if (allAdded) open(row);
    };
    create.mutate(toNewCollection(d), { onSuccess: (row) => { void afterCreate(row); } });
  };

  return (
    <Box component="form" noValidate onSubmit={submit} sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
      <Panel outlined>
        <TextField
          label="Name"
          required
          placeholder="e.g. Commercial circulars 2020–2026"
          value={d.name}
          disabled={locked}
          error={tried && errors.name !== undefined}
          helperText={tried ? errors.name : undefined}
          onChange={(e) => { edit({ name: e.target.value }); }}
        />
        <TextField label="What is in it, and who is it for?" multiline minRows={3} value={d.description} disabled={locked} onChange={(e) => { edit({ description: e.target.value }); }} />
        <TextField select label="Sensitivity" helperText="Shown with every passage from this collection." value={d.sensitivity} disabled={locked} onChange={(e) => { edit({ sensitivity: e.target.value }); }}>
          {w.sensitivities.map((s) => <MenuItem key={s} value={s}>{s}</MenuItem>)}
        </TextField>
      </Panel>
      <Panel outlined>
        {w.groups.length ? (
          <FormControl component="fieldset" required error={tried && errors.groups !== undefined} disabled={locked}>
            <FormLabel component="legend">Who can find its documents</FormLabel>
            <FormGroup>
              {w.groups.map((g) => (
                <FormControlLabel key={g.name} control={<Checkbox size="small" checked={d.groups.includes(g.name)} onChange={() => { toggle(g.name); }} />} label={`${g.name} · ${members(g.members)}`} />
              ))}
            </FormGroup>
            <FormHelperText>{tried && errors.groups ? errors.groups : "People in any chosen group can find these documents in answers. Nobody else can."}</FormHelperText>
          </FormControl>
        ) : (
          <Alert severity="warning">There are no groups to choose from yet. Ask a platform admin to set up groups, then create the collection.</Alert>
        )}
      </Panel>
      <Panel title="Files (optional)" outlined>
        <Text muted>Add files now or later from the collection. Each one is checked, scanned for viruses and read before anyone can find it.</Text>
        {created ? null : (
          <Box><FilePickButton label="Choose files" variant="outlined" disabled={locked} onFiles={(more) => { setFiles((all) => [...all, ...more]); }} /></Box>
        )}
        {files.length && !created ? (
          <Box component="ul" aria-label="Chosen files" sx={{ listStyle: "none", m: 0, p: 0, display: "flex", flexDirection: "column", gap: 0.5 }}>
            {files.map((f, i) => (
              <Box component="li" key={`${String(i)}-${f.name}`} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
                <Icon name="file" fontSize="small" /><Box component="span" sx={{ flex: 1, overflowWrap: "anywhere" }}>{f.name}</Box>
                <IconButton size="small" aria-label={`Remove ${f.name}`} disabled={locked} onClick={() => { setFiles((all) => all.filter((_, j) => j !== i)); }}><Icon name="x" fontSize="small" /></IconButton>
              </Box>
            ))}
          </Box>
        ) : null}
        <UploadList items={uploads.items} />
      </Panel>
      {create.isError ? <Alert severity="error">{createErrorText(create.error)}</Alert> : null}
      {created && !uploads.busy && uploads.items.some((u) => u.state === "failed") ? (
        <Alert severity="warning" action={<Button color="inherit" size="small" onClick={() => { open(created); }}>Open the collection</Button>}>
          The collection was created, but some files were not added. You can add them again from the collection.
        </Alert>
      ) : null}
      <Box sx={{ display: "flex", justifyContent: "flex-end" }}>
        <Button type="submit" variant="contained" disabled={!w.groups.length || created !== null} loading={create.isPending || uploads.busy}>
          {files.length ? "Create and add files" : "Create collection"}
        </Button>
      </Box>
    </Box>
  );
}

export default function KnowledgeNewPage() {
  const q = useQuery({ queryKey: collectionKeys.wizard, queryFn: getCollectionWizard });
  const navigate = useNavigate();
  return (
    <Section>
      <PageHeader
        title="New collection"
        subtitle="Name the collection and choose who can find its documents. You can add files now or later."
        actions={<Button color="inherit" onClick={() => { void navigate("/knowledge/collections"); }}>Cancel</Button>}
      />
      <Loadable query={q}>{(w) => <NewCollectionForm w={w} />}</Loadable>
    </Section>
  );
}
