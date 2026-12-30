import { useRef, useState } from "react";
import { Navigate, useNavigate, useParams } from "react-router";
import useSWR, { useSWRConfig } from "swr";
import { useSnackbar } from "notistack";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import EmptyState from "components/common/EmptyState";
import KnowledgeLayout, { knowledgeTabs, type KnowledgeTab } from "layouts/KnowledgeLayout";
import KnowledgeDocuments from "pages/knowledge/KnowledgeDocuments";
import KnowledgeReview from "pages/knowledge/KnowledgeReview";
import KnowledgeQuality from "pages/knowledge/KnowledgeQuality";
import KnowledgeAbout from "pages/knowledge/KnowledgeAbout";
import AddToAssistantDialog from "components/sections/knowledge/AddToAssistantDialog";
import RequestAccessDialog from "components/sections/knowledge/RequestAccessDialog";
import SuggestDocDialog from "components/sections/knowledge/SuggestDocDialog";
import ConfirmDialog from "components/sections/projects/ConfirmDialog";
import FilePreviewDrawer, { type PreviewFile } from "components/sections/projects/FilePreviewDrawer";
import { useAuth } from "providers/AuthProvider";
import { knowledgeActions } from "config";
import { paths } from "routes/paths";
import { addEach, KNOWLEDGE_FILE_TYPES } from "lib/knowledgeFiles";
import {
  addDoc,
  addSampleDocs,
  patchDoc,
  removeDoc,
  replaceDoc,
  requestAccess,
  review,
  suggestDoc,
  type KnowledgeDocItem,
  type KnowledgeItem,
} from "services/api/knowledge";

// The mock API moves a file one step a second; the real one reads for seconds to minutes.
const POLL_MS = knowledgeActions ? 1000 : 3000;

const isTab = (v: string): v is KnowledgeTab => knowledgeTabs.some((t) => t === v);

const toPreview = (d: KnowledgeDocItem): PreviewFile => ({
  id: d.id,
  name: d.name,
  type: d.type ?? "PDF",
  size: `${String(d.pages ?? 0)} pages`,
  addedBy: d.by?.name ?? "",
  addedAt: d.effectiveAt ?? "",
});

const KnowledgeDetailPage = (): JSX.Element => {
  const { id = "", "*": rest = "" } = useParams<{ id: string; "*": string }>();
  const segment = rest.split("/")[0] ?? "";
  const navigate = useNavigate();
  const { mutate } = useSWRConfig();
  const { enqueueSnackbar } = useSnackbar();
  const { user } = useAuth();
  const [suggestOpen, setSuggestOpen] = useState(false);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [accessOpen, setAccessOpen] = useState(false);
  const [toRemove, setToRemove] = useState<KnowledgeDocItem | null>(null);
  const [preview, setPreview] = useState<PreviewFile | null>(null);
  const [replaceTarget, setReplaceTarget] = useState<KnowledgeDocItem | null>(null);
  const [uploading, setUploading] = useState(false);
  const replaceInput = useRef<HTMLInputElement | null>(null);

  const { data: k, error } = useSWR<KnowledgeItem, Error>(id === "" ? null : `/knowledge/${id}`, {
    // Poll while documents are still being read/checked.
    refreshInterval: (latest) => (latest?.docs?.some((d) => d.status === "processing") === true ? POLL_MS : 0),
  });

  if (segment === "" || !isTab(segment)) return <Navigate to={paths.knowledgeDetail(id)} replace />;
  const tab: KnowledgeTab = segment;
  if (tab === "review" && k !== undefined && k.role !== "owner" && k.role !== "none") {
    return <Navigate to={paths.knowledgeDetail(id)} replace />;
  }

  const refresh = async (): Promise<void> => {
    await mutate((key) => typeof key === "string" && key.startsWith("/knowledge"));
  };
  const run = async (action: () => Promise<unknown>, success: string): Promise<void> => {
    try {
      await action();
      await refresh();
      enqueueSnackbar(success, { variant: "success" });
    } catch {
      enqueueSnackbar("Something went wrong. Try again.", { variant: "error" });
    }
  };

  if (error !== undefined && k === undefined) {
    return (
      <Box sx={{ px: 5, py: 6 }}>
        <EmptyState
          title="Collection not found"
          icon="material-symbols:menu-book-outline-rounded"
          action={{ label: "Back to knowledge", onClick: () => void navigate(paths.knowledge()) }}
        />
      </Box>
    );
  }

  const docs = k?.docs ?? [];
  const live = docs.filter((d) => d.status === "live").length;
  const canAdd = k?.role === "owner" || k?.role === "editor";
  const canEdit = knowledgeActions && canAdd;
  const ownerName = k?.owner?.name ?? "the owner";

  const upload = async (files: File[]): Promise<void> => {
    if (files.length === 0) return;
    setUploading(true);
    try {
      const { added, refused } = await addEach(files, async (f) => {
        await addDoc(id, f);
        await refresh();
      });
      if (added > 0) enqueueSnackbar(`${String(added)} file${added === 1 ? "" : "s"} added. Lens is reading.`, { variant: "success" });
      for (const why of refused) enqueueSnackbar(why, { variant: "error" });
    } finally {
      setUploading(false);
    }
  };

  const body = ((): JSX.Element => {
    if (k === undefined) return <Box sx={{ color: "text.secondary" }}>Loading...</Box>;
    if (k.role === "none") {
      return (
        <Stack spacing={1.5} sx={{ alignItems: "center", textAlign: "center", p: 6, borderRadius: 3, border: "1px solid var(--color-line)", bgcolor: "var(--color-surface)" }}>
          <Icon icon="material-symbols:lock-outline" width={36} />
          <Typography variant="h5" sx={{ fontWeight: 700 }}>{k.name} is restricted</Typography>
          <Typography sx={{ color: "text.secondary" }}>
            Only named people in {k.dept} can open it. {ownerName} is the owner.
          </Typography>
          <Button variant="contained" onClick={() => { setAccessOpen(true); }}>Ask for access</Button>
        </Stack>
      );
    }
    switch (tab) {
      case "documents":
        return (
          <KnowledgeDocuments
            docs={docs}
            canAdd={canAdd}
            uploading={uploading}
            canEdit={canEdit}
            ownerName={ownerName}
            mySuggestions={k.mySuggestions ?? []}
            onPickFiles={(files) => void upload(files)}
            onUseSamples={() => void run(() => addSampleDocs(id), "3 sample files uploading")}
            onSuggest={() => { setSuggestOpen(true); }}
            onPreview={(d) => { setPreview(toPreview(d)); }}
            onReplace={(d) => { setReplaceTarget(d); replaceInput.current?.click(); }}
            onSupersede={(d) => void run(() => patchDoc(id, d.id, { status: "superseded" }), "Marked as superseded - answers use newer documents")}
            onMask={(d) => void run(() => patchDoc(id, d.id, { status: "live" }), "Masked and added")}
            onRemove={setToRemove}
          />
        );
      case "review":
        return (
          <KnowledgeReview
            items={k.review ?? []}
            onDecide={(did, decision) =>
              run(() => review(id, did, { decision }), decision === "approve" ? "Added to the collection" : "Not added")
            }
          />
        );
      case "quality":
        return (
          <KnowledgeQuality
            pagesCleanPct={k.quality?.[0]}
            tablesPct={k.quality?.[1]}
            docs={docs}
            canEdit={canEdit}
            onReplace={(d) => { setReplaceTarget(d); replaceInput.current?.click(); }}
          />
        );
      case "about":
        return (
          <KnowledgeAbout
            sensitivity={k.sensitivity ?? "internal"}
            sources={k.sources ?? []}
            owner={k.owner}
            editors={k.editors ?? []}
            currentUserId={user?.id ?? ""}
            usedBy={k.usedBy ?? []}
          />
        );
    }
  })();

  return (
    <KnowledgeLayout
      id={id}
      collection={k}
      docCount={docs.length}
      tab={tab}
      onAddDocuments={() => {
        if (tab !== "documents") void navigate(paths.knowledgeDetail(id));
        window.setTimeout(() => document.getElementById("knowledge-file-input")?.click(), tab === "documents" ? 0 : 120);
      }}
      onSuggest={() => { setSuggestOpen(true); }}
      onAddToAssistant={() => { setAssistantOpen(true); }}
    >
      {body}
      {!knowledgeActions && live < (k?.count ?? 0) && (
        <Typography variant="body2" sx={{ mt: 2, color: "text.secondary" }}>
          Showing the first {live.toLocaleString("en-IN")} of {(k?.count ?? 0).toLocaleString("en-IN")} documents, by name.
        </Typography>
      )}
      {knowledgeActions && k !== undefined && (
        <AddToAssistantDialog open={assistantOpen} onClose={() => { setAssistantOpen(false); }} collection={k} />
      )}
      <input
        id="knowledge-file-input"
        type="file"
        multiple
        hidden
        disabled={!canAdd || uploading}
        accept={KNOWLEDGE_FILE_TYPES}
        aria-label="Add documents"
        onChange={(e) => {
          void upload(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
      <input
        ref={replaceInput}
        type="file"
        hidden
        aria-label="Upload a newer version"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f !== undefined && replaceTarget !== null) {
            void run(() => replaceDoc(id, f.name, replaceTarget.id), "1 file uploading");
          }
          setReplaceTarget(null);
          e.target.value = "";
        }}
      />
      <SuggestDocDialog
        open={suggestOpen}
        onClose={() => { setSuggestOpen(false); }}
        onSuggest={async (file, reason) => {
          await run(() => suggestDoc(id, file?.name ?? "", reason), `Sent to ${ownerName} for review`);
        }}
      />
      <RequestAccessDialog
        open={accessOpen}
        onClose={() => { setAccessOpen(false); }}
        onRequest={async (reason) => {
          await run(() => requestAccess(id, reason), `Access request sent to ${ownerName}`);
        }}
      />
      <ConfirmDialog
        open={toRemove !== null}
        title="Remove this document?"
        body="Assistants stop using it straight away. If it came from a synced source, it is also left out of future syncs."
        confirmLabel="Remove"
        onClose={() => { setToRemove(null); }}
        onConfirm={() => (toRemove === null ? undefined : run(() => removeDoc(id, toRemove.id), "Removed"))}
      />
      <FilePreviewDrawer file={preview} onClose={() => { setPreview(null); }} />
    </KnowledgeLayout>
  );
};

export default KnowledgeDetailPage;
