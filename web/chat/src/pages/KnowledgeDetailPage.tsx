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
import { decided, openSuggestion } from "pages/knowledge/decide";
import { paths } from "routes/paths";
import {
  addDocs,
  addSampleDocs,
  formatDay,
  knowledgeEdits,
  patchDoc,
  removeDoc,
  requestAccess,
  review,
  suggestDoc,
  type KnowledgeDocItem,
  type KnowledgeItem,
} from "services/api/knowledge";
import type { ApiError } from "services/api/types";

const isTab = (v: string): v is KnowledgeTab => knowledgeTabs.some((t) => t === v);

const toPreview = (d: KnowledgeDocItem): PreviewFile => ({
  id: d.id,
  name: d.name,
  type: d.type ?? "PDF",
  size: `${String(d.pages ?? 0)} pages`,
  addedBy: d.by?.name ?? "",
  addedAt: formatDay(d.effectiveAt),
});

const KnowledgeDetailPage = (): JSX.Element => {
  const { id = "", "*": rest = "" } = useParams<{ id: string; "*": string }>();
  const segment = rest.split("/")[0] ?? "";
  const navigate = useNavigate();
  const { mutate } = useSWRConfig();
  const { enqueueSnackbar } = useSnackbar();
  const { user } = useAuth();
  const [suggestOpen, setSuggestOpen] = useState(false);
  // The badly read document a file is sent in for; null when it is simply a new document.
  const [scanFor, setScanFor] = useState<KnowledgeDocItem | null>(null);
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [accessOpen, setAccessOpen] = useState(false);
  const [toRemove, setToRemove] = useState<KnowledgeDocItem | null>(null);
  const [preview, setPreview] = useState<PreviewFile | null>(null);
  const [replaceTarget, setReplaceTarget] = useState<KnowledgeDocItem | null>(null);
  const replaceInput = useRef<HTMLInputElement | null>(null);

  const { data: k, error } = useSWR<KnowledgeItem, Error>(id === "" ? null : `/knowledge/${id}`, {
    // Poll while documents are still being read/checked.
    refreshInterval: (latest) => (latest?.docs?.some((d) => d.status === "processing") === true ? 1000 : 0),
  });

  if (segment === "" || !isTab(segment)) return <Navigate to={paths.knowledgeDetail(id)} replace />;
  const tab: KnowledgeTab = segment;
  if (tab === "review" && k !== undefined && !k.canReview && k.role !== "none") {
    return <Navigate to={paths.knowledgeDetail(id)} replace />;
  }
  const refresh = async (): Promise<void> => {
    await mutate((key) => typeof key === "string" && key.startsWith("/knowledge"));
  };
  const run = async (action: () => Promise<unknown>, success: string): Promise<void> => {
    try {
      await action();
      enqueueSnackbar(success, { variant: "success" });
    } catch (e) {
      const why = (e as Partial<ApiError>).detail;
      enqueueSnackbar(why ?? "Something went wrong. Try again.", { variant: "error" });
    }
    await refresh(); // after a refusal too: someone else may have decided meanwhile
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
  // Adding, replacing and removing documents exist only in the mock API (knowledgeEdits).
  const canEdit = knowledgeEdits && (k?.role === "owner" || k?.role === "editor");
  const ownerName = k?.owner?.name ?? "the owner";

  const suggest = (betterScanOf: KnowledgeDocItem | null): void => {
    setScanFor(betterScanOf);
    setSuggestOpen(true);
  };

  const upload = (files: File[], replaces?: string): void => {
    if (files.length === 0) return;
    void run(
      () => addDocs(id, files.map((f) => f.name), replaces),
      `${String(files.length)} file${files.length === 1 ? "" : "s"} uploading`,
    );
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
          {knowledgeEdits && (
            <Button variant="contained" onClick={() => { setAccessOpen(true); }}>Ask for access</Button>
          )}
        </Stack>
      );
    }
    switch (tab) {
      case "documents":
        return (
          <KnowledgeDocuments
            docs={docs}
            canEdit={canEdit}
            mySuggestions={k.mySuggestions}
            onPickFiles={(files) => { upload(files); }}
            onUseSamples={() => void run(() => addSampleDocs(id), "3 sample files uploading")}
            onSuggest={() => { suggest(null); }}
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
            onDecide={(did, decision) => run(() => review(id, did, { decision }), decided(decision))}
            onOpen={(d) => openSuggestion(id, d)}
          />
        );
      case "quality":
        return (
          <KnowledgeQuality
            pagesCleanPct={k.quality?.[0]}
            tablesPct={k.quality?.[1]}
            docs={docs}
            total={k.count}
            canEdit={canEdit}
            onReplace={(d) => { setReplaceTarget(d); replaceInput.current?.click(); }}
            // Served for everyone who can open the collection (ADR 0042). The mock build stays as it was.
            onSendScan={knowledgeEdits ? undefined : suggest}
          />
        );
      case "about":
        return (
          <KnowledgeAbout
            sensitivity={k.sensitivity ?? "internal"}
            sources={k.sources}
            owner={k.owner}
            editors={k.editors ?? []}
            currentUserId={user?.id ?? ""}
            usedBy={k.usedBy}
          />
        );
    }
  })();

  return (
    <KnowledgeLayout
      id={id}
      collection={k}
      docCount={docs.filter((d) => d.status !== "rejected").length}
      tab={tab}
      onAddDocuments={() => {
        if (tab !== "documents") void navigate(paths.knowledgeDetail(id));
        window.setTimeout(() => document.getElementById("knowledge-file-input")?.click(), tab === "documents" ? 0 : 120);
      }}
      onSuggest={() => { suggest(null); }}
      onAddToAssistant={() => { setAssistantOpen(true); }}
    >
      {body}
      {k !== undefined && (
        <AddToAssistantDialog open={assistantOpen} onClose={() => { setAssistantOpen(false); }} collection={k} />
      )}
      <input
        id="knowledge-file-input"
        type="file"
        multiple
        hidden
        aria-label="Add documents"
        onChange={(e) => {
          upload(Array.from(e.target.files ?? []));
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
          if (f !== undefined) upload([f], replaceTarget?.id);
          setReplaceTarget(null);
          e.target.value = "";
        }}
      />
      <SuggestDocDialog
        key={scanFor?.id ?? "new"}
        replaces={scanFor?.name}
        open={suggestOpen}
        onClose={() => { setSuggestOpen(false); }}
        onSuggest={async (file, reason) => {
          if (file !== null) await run(() => suggestDoc(id, file, reason), "Sent for review");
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
