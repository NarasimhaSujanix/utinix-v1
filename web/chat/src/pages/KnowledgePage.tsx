import { useState } from "react";
import { useMatch, useNavigate } from "react-router";
import useSWR, { useSWRConfig } from "swr";
import { useSnackbar } from "notistack";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Skeleton from "@mui/material/Skeleton";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import PageHeader from "components/common/PageHeader";
import Tabs from "components/common/Tabs";
import EmptyState from "components/common/EmptyState";
import KnowledgeCard from "components/sections/knowledge/KnowledgeCard";
import NewCollectionDialog from "components/sections/knowledge/NewCollectionDialog";
import ReviewCard from "components/sections/knowledge/ReviewCard";
import { knowledgeActions } from "config";
import { paths } from "routes/paths";
import { createKnowledge, review, type KnowledgeDocItem, type KnowledgeItem } from "services/api/knowledge";
import type { Page } from "services/api/types";

const steps = [
  { icon: "material-symbols:upload-rounded", tone: "primary", title: "1 - Add", text: "Upload files, or suggest them if you're not an editor." },
  { icon: "material-symbols:description-outline-rounded", tone: "secondary", title: "2 - Lens reads", text: "Text, scans, handwriting, clauses and tables." },
  { icon: "material-symbols:shield-outline-rounded", tone: "warn", title: "3 - Checked", text: "Malware, personal data, duplicates, reading quality." },
  { icon: "material-symbols:search-rounded", tone: "ok", title: "4 - Searchable", text: "By people allowed to see the collection." },
] as const;

const Group = ({ title, items }: { title: string; items: KnowledgeItem[] }): JSX.Element | null =>
  items.length === 0 ? null : (
    <Stack component="section" spacing={1.5}>
      <Typography variant="h5" sx={{ fontSize: 18, fontWeight: 700 }}>{title}</Typography>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "repeat(2, 1fr)", md: "repeat(3, 1fr)" } }}>
        {items.map((k) => <KnowledgeCard key={k.id} k={k} />)}
      </Box>
    </Stack>
  );

// One collection's pending suggestions (owner only).
const CollectionReview = ({ k }: { k: KnowledgeItem }): JSX.Element => {
  const { data } = useSWR<Page<KnowledgeDocItem>>(`/knowledge/${k.id}/review`);
  const { mutate } = useSWRConfig();
  const { enqueueSnackbar } = useSnackbar();
  const decide = async (d: KnowledgeDocItem, decision: "approve" | "reject"): Promise<void> => {
    await review(k.id, d.id, { decision });
    await mutate((key) => typeof key === "string" && key.startsWith("/knowledge"));
    enqueueSnackbar(decision === "approve" ? `Added to ${k.name}` : "Not added", { variant: "success" });
  };
  return (
    <>
      {(data?.items ?? []).map((d) => (
        <ReviewCard key={d.id} doc={d} collectionName={k.name} onDecide={(dec) => decide(d, dec)} />
      ))}
    </>
  );
};

const KnowledgePage = (): JSX.Element => {
  const onReview = useMatch("/knowledge/review") !== null;
  const navigate = useNavigate();
  const { mutate } = useSWRConfig();
  const { enqueueSnackbar } = useSnackbar();
  const [dialogOpen, setDialogOpen] = useState(false);
  const { data, error, isLoading } = useSWR<KnowledgeItem[], Error>("/knowledge");
  const all = data ?? [];
  const mine = all.filter((k) => k.role === "owner" || k.role === "editor");
  const toReview = all.filter((k) => k.role === "owner" && (k.reviewCount ?? 0) > 0);
  const totalReview = toReview.reduce((n, k) => n + (k.reviewCount ?? 0), 0);

  return (
    <Box sx={{ px: { xs: 2.5, md: 5 }, py: { xs: 3, md: 4 }, maxWidth: 1280, mx: "auto" }}>
      <PageHeader
        title={onReview ? "Waiting for my review" : "Knowledge"}
        description={
          onReview
            ? "Documents other people suggested for collections you own. Lens has already read and checked them."
            : knowledgeActions
              ? "The collections assistants answer from. Add documents to the ones you look after, suggest documents for others, and give collections to assistants you own."
              : "The collections your answers come from, and how clearly each document could be read."
        }
        actions={
          knowledgeActions && (
            <Button variant="contained" startIcon={<Icon icon="material-symbols:add-rounded" width={18} />} onClick={() => { setDialogOpen(true); }}>
              New collection
            </Button>
          )
        }
      />
      {knowledgeActions && <Tabs
        value={onReview ? "review" : "all"}
        onChange={(v) => void navigate(v === "review" ? "/knowledge/review" : paths.knowledge())}
        items={[
          { value: "all", label: `All collections (${String(all.filter((k) => !k.noAccess).length)})` },
          { value: "review", label: totalReview > 0 ? `Waiting for my review (${String(totalReview)})` : "Waiting for my review" },
        ]}
      />}

      {!onReview && (
        <Stack spacing={3} sx={{ mt: 3 }}>
          {knowledgeActions && <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "repeat(2, 1fr)", md: "repeat(4, 1fr)" } }}>
            {steps.map((s) => (
              <Stack key={s.title} spacing={0.75} sx={{ p: 2, borderRadius: 3, border: "1px solid var(--color-line)", bgcolor: "var(--color-surface)" }}>
                <Box sx={{ width: 40, height: 40, borderRadius: 1.5, display: "flex", alignItems: "center", justifyContent: "center", bgcolor: `var(--color-${s.tone}-l)`, color: `var(--color-${s.tone}-t)` }}>
                  <Icon icon={s.icon} width={20} />
                </Box>
                <Typography variant="body2" sx={{ fontWeight: 700 }}>{s.title}</Typography>
                <Typography variant="caption" sx={{ color: "text.secondary" }}>{s.text}</Typography>
              </Stack>
            ))}
          </Box>}
          {error !== undefined && data === undefined && (
            <EmptyState title="Collections can't be loaded right now" subtitle="Try again in a few minutes." icon="material-symbols:error-outline-rounded" />
          )}
          {data?.length === 0 && (
            <EmptyState title="No collections yet" subtitle="You'll see a collection here once it is shared with one of your groups." icon="material-symbols:menu-book-outline-rounded" />
          )}
          {isLoading && (
            <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: "repeat(3, 1fr)" } }}>
              {Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} variant="rounded" height={170} />)}
            </Box>
          )}
          <Group title="Collections I look after" items={mine} />
          <Group title="Other collections I can read" items={all.filter((k) => k.role === "reader")} />
          <Group title="Restricted" items={all.filter((k) => k.role === "none")} />
        </Stack>
      )}

      {onReview && (
        <Stack spacing={1.5} sx={{ mt: 3 }}>
          {toReview.length === 0 && !isLoading && (
            <EmptyState title="Nothing to review." icon="material-symbols:check-circle-outline-rounded" />
          )}
          {toReview.map((k) => <CollectionReview key={k.id} k={k} />)}
        </Stack>
      )}

      <NewCollectionDialog
        open={dialogOpen}
        onClose={() => { setDialogOpen(false); }}
        onCreate={async (values) => {
          const created = await createKnowledge(values);
          await mutate((key) => typeof key === "string" && key.startsWith("/knowledge"));
          enqueueSnackbar("Collection created", { variant: "success" });
          void navigate(paths.knowledgeDetail(created.id));
        }}
      />
    </Box>
  );
};

export default KnowledgePage;
