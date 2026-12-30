// Knowledge › New collection (/knowledge/new), the six steps of the 22 Dec design on the live API.
// Live: GET /admin/v1/collections/wizard and POST /admin/v1/collections (AD-KN-02), then, for files
// chosen here, POST /admin/v1/uploads and POST /admin/v1/ingestions per file (AD-KN-17). The server
// stores and enforces every setting; what is not built in this phase (the five connectors,
// mirrored and per-person access, owner uploads, refresh schedules) is shown disabled with its
// reason, never mocked (web/AGENTS.md). Who is asking comes from the session cookie only (I-2).
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { collectionKeys, createCollection, getCollectionWizard, type CollectionRow, type CollectionWizard, type NewCollection } from "../../api/live/collections";
import { getMe, meKeys } from "../../api/live/me";
import { Icon, Loadable, PageHeader, Panel, Section } from "../../components";
import { STEPS, createErrorText, firstStepWithErrors, perFileDates, runCreate, startDraft, toNewCollection, validateStep, willUpload, type ChosenFile, type CollectionDraft } from "./collectionForm";
import { UploadList, useCollectionUploads } from "./collectionParts";
import { AccessStep, BasicsStep, ChosenFiles, IncludeStep, ReadingStep, ReviewStep, SourcesStep, Stepper } from "./wizardSteps";

const LAST = STEPS.length - 1;

function Wizard({ w, meId }: { w: CollectionWizard; meId: string }) {
  const [d, setD] = useState<CollectionDraft>(() => startDraft(w, meId));
  const [files, setFiles] = useState<ChosenFile[]>([]);
  const [step, setStep] = useState(0);
  const [tried, setTried] = useState<Set<number>>(() => new Set());
  const [picking, setPicking] = useState(false);
  // One key per draft: resending the same draft is a no-op on the server, a changed one is new.
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [created, setCreated] = useState<CollectionRow | null>(null);
  const uploads = useCollectionUploads();
  const client = useQueryClient();
  const navigate = useNavigate();
  const create = useMutation({ mutationFn: (body: NewCollection) => createCollection(body, key) });
  const locked = created !== null || create.isPending;
  const errors = tried.has(step) ? validateStep(step, d, files, w.fileTypeOptions) : {};

  const edit = (change: Partial<CollectionDraft>) => { setD((prev) => ({ ...prev, ...change })); setKey(crypto.randomUUID()); };
  const go = (to: number) => { setStep(Math.max(0, Math.min(LAST, to))); };
  const next = () => {
    setTried((t) => new Set(t).add(step));
    if (!Object.keys(validateStep(step, d, files, w.fileTypeOptions)).length) go(step + 1);
  };
  const addChosen = (more: File[]) => { setFiles((all) => [...all, ...more.map((file) => ({ key: crypto.randomUUID(), file, date: "" }))]); };
  const removeChosen = (k: string) => { setFiles((all) => all.filter((f) => f.key !== k)); };
  const setDate = (k: string, date: string) => { setFiles((all) => all.map((f) => (f.key === k ? { ...f, date } : f))); };
  const open = (row: CollectionRow) => { void navigate(`/collection/${encodeURIComponent(row.id)}`); };

  const submit = () => {
    const bad = firstStepWithErrors(d, files, w.fileTypeOptions);
    if (bad !== null) {
      setTried((t) => new Set(t).add(bad));
      go(bad);
      return;
    }
    const going = willUpload(files, d, w.fileTypeOptions).map((f) => ({ file: f.file, ...(perFileDates(d) && f.date ? { effectiveFrom: f.date } : {}) }));
    void runCreate({
      create: () => create.mutateAsync(toNewCollection(d)),
      onCreated: async (row) => { setCreated(row); await client.invalidateQueries({ queryKey: collectionKeys.all }); },
      addFiles: (row) => (going.length ? uploads.run(row.id, going) : Promise.resolve(true)),
      open,
    }).catch(() => undefined); // the create error is shown from `create.error`
  };

  const sources = <SourcesStep w={w} d={d} files={files} picking={picking} onPick={setPicking} onFiles={addChosen} onRemove={removeChosen} onDate={setDate} disabled={locked} />;
  const dated = files.length ? <ChosenFiles files={files} d={d} w={w} onDate={setDate} disabled={locked} /> : undefined;
  const body = [
    <BasicsStep key="b" w={w} d={d} edit={edit} errors={errors} disabled={locked} meId={meId} />,
    sources,
    <IncludeStep key="i" w={w} d={d} edit={edit} errors={errors} disabled={locked} files={files} />,
    <AccessStep key="a" w={w} d={d} edit={edit} errors={errors} disabled={locked} />,
    <ReadingStep key="r" w={w} d={d} edit={edit} errors={errors} disabled={locked}>{dated}</ReadingStep>,
    <ReviewStep key="v" w={w} d={d} files={files} meId={meId} />,
  ][step];

  return (
    <>
      <Stepper step={step} onStep={(i) => { if (i < step) go(i); else next(); }} />
      <Panel outlined>
        <Box component="h2" sx={{ m: 0, fontSize: 16 }}>{`${String(step + 1)}. ${STEPS[step] ?? ""}`}</Box>
        {body}
      </Panel>
      <UploadList items={uploads.items} />
      {create.isError ? <Alert severity="error">{createErrorText(create.error)}</Alert> : null}
      {created && !uploads.busy && uploads.items.some((u) => u.state === "failed") ? (
        <Alert severity="warning" action={<Button color="inherit" size="small" onClick={() => { open(created); }}>Open the collection</Button>}>
          The collection was created, but some files were not added. You can add them again from the collection.
        </Alert>
      ) : null}
      <Box sx={{ display: "flex", alignItems: "center" }}>
        {step ? <Button startIcon={<Icon name="left" fontSize="small" />} disabled={locked} onClick={() => { go(step - 1); }}>Back</Button> : null}
        <Box sx={{ flex: 1 }} />
        {step < LAST ? (
          <Button variant="contained" onClick={next}>Next: {STEPS[step + 1]}</Button>
        ) : (
          <Button variant="contained" startIcon={<Icon name="play" fontSize="small" />} disabled={!w.groups.length || created !== null} loading={create.isPending || uploads.busy} onClick={submit}>
            {willUpload(files, d, w.fileTypeOptions).length ? "Create and add files" : "Create collection"}
          </Button>
        )}
      </Box>
    </>
  );
}

export default function KnowledgeNewPage() {
  const q = useQuery({ queryKey: collectionKeys.wizard, queryFn: getCollectionWizard });
  // Already in the cache from the session; only to default the knowledge owner to the creator.
  const me = useQuery({ queryKey: meKeys.me, queryFn: getMe, retry: false, staleTime: Infinity });
  const navigate = useNavigate();
  return (
    <Section>
      <PageHeader
        title="New collection"
        subtitle="Create a collection, choose what goes in it and who can find it. You can add files now or later."
        actions={<Button color="inherit" onClick={() => { void navigate("/knowledge/collections"); }}>Cancel</Button>}
      />
      <Loadable query={q}>{(w) => <Wizard w={w} meId={me.data?.user.id ?? ""} />}</Loadable>
    </Section>
  );
}
