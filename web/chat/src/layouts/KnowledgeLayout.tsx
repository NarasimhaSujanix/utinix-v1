import type { ReactNode } from "react";
import { NavLink } from "react-router";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import StatusChip from "components/common/StatusChip";
import { RoleChip } from "components/sections/knowledge/KnowledgeCard";
import { paths } from "routes/paths";
import { knowledgeEdits, type KnowledgeItem } from "services/api/knowledge";

export type KnowledgeTab = "documents" | "review" | "quality" | "about";

export const knowledgeTabs: readonly KnowledgeTab[] = ["documents", "review", "quality", "about"];

/** Review is for those who may decide. Reading quality has no server yet: hidden on the real backend. */
export const tabShown = (t: KnowledgeTab, canReview: boolean): boolean => {
  if (t === "review") return canReview;
  if (t === "quality") return knowledgeEdits;
  return true;
};

export interface KnowledgeLayoutProps {
  id: string;
  collection: KnowledgeItem | undefined;
  docCount: number;
  tab: KnowledgeTab;
  onAddDocuments: () => void;
  onSuggest: () => void;
  onAddToAssistant: () => void;
  children: ReactNode;
}

const KnowledgeLayout = ({
  id,
  collection: c,
  docCount,
  tab,
  onAddDocuments,
  onSuggest,
  onAddToAssistant,
  children,
}: KnowledgeLayoutProps): JSX.Element => {
  // Everyone sends a file for review on the real backend, owners too: another owner approves it.
  const canEdit = knowledgeEdits && (c?.role === "owner" || c?.role === "editor");
  const tabs = knowledgeTabs.filter((t) => tabShown(t, c?.canReview === true));
  const label = (t: KnowledgeTab): JSX.Element => {
    if (t === "documents") return <>Documents <StatusChip tone="neutral" label={String(docCount)} /></>;
    if (t === "review") return <>Review {(c?.reviewCount ?? 0) > 0 && <StatusChip tone="warn" label={String(c?.reviewCount ?? 0)} />}</>;
    return <>{t === "quality" ? "Reading quality" : "About"}</>;
  };

  return (
    <Box sx={{ px: { xs: 2.5, md: 5 }, py: { xs: 3, md: 4 }, maxWidth: 1280, mx: "auto", width: "100%" }}>
      <Button
        component={NavLink}
        to={paths.knowledge()}
        size="small"
        startIcon={<Icon icon="material-symbols:arrow-back-rounded" width={16} />}
        sx={{ color: "text.secondary", mb: 1 }}
      >
        Knowledge
      </Button>
      <Stack direction={{ xs: "column", md: "row" }} spacing={2} sx={{ justifyContent: "space-between", alignItems: { md: "flex-start" }, mb: 3 }}>
        <Stack direction="row" spacing={2} sx={{ alignItems: "flex-start", minWidth: 0 }}>
          <Box sx={{ width: 52, height: 52, borderRadius: 3.5, flexShrink: 0, display: "flex", alignItems: "center", justifyContent: "center", bgcolor: "var(--color-secondary-l)", color: "var(--color-secondary-t)" }}>
            <Icon icon="material-symbols:menu-book-outline-rounded" width={26} />
          </Box>
          <Box sx={{ minWidth: 0 }}>
            <Stack direction="row" spacing={1} sx={{ mb: 0.5 }}>
              {c !== undefined && <RoleChip role={c.role} />}
              {c?.dept !== undefined && <StatusChip tone="neutral" label={c.dept} />}
            </Stack>
            <Typography variant="h3" sx={{ fontSize: 30, fontWeight: 700, lineHeight: 1.2 }}>
              {c?.name ?? "Collection"}
            </Typography>
            {c !== undefined && (
              <Typography sx={{ mt: 0.5, color: "text.secondary" }}>
                {(c.count ?? 0).toLocaleString("en-IN")} documents
                {c.owner !== undefined && ` - owner ${c.owner.name}`}
              </Typography>
            )}
          </Box>
        </Stack>
        {c !== undefined && c.role !== "none" && (
          <Stack direction="row" spacing={1}>
            {knowledgeEdits && (
              <Button variant="outlined" color="inherit" onClick={onAddToAssistant} startIcon={<Icon icon="material-symbols:auto-awesome-outline-rounded" width={18} />}>
                Add to my assistant
              </Button>
            )}
            {canEdit ? (
              <Button variant="contained" onClick={onAddDocuments} startIcon={<Icon icon="material-symbols:upload-rounded" width={18} />}>
                Add documents
              </Button>
            ) : (
              <Button variant="contained" onClick={onSuggest} startIcon={<Icon icon="material-symbols:upload-rounded" width={18} />}>
                Suggest a document
              </Button>
            )}
          </Stack>
        )}
      </Stack>

      {c?.role !== "none" && (
        <Stack component="nav" aria-label="Collection sections" direction="row" spacing={3} sx={{ borderBottom: "1px solid var(--color-line)", overflowX: "auto", mb: 3 }}>
          {tabs.map((t) => (
            <Box
              key={t}
              component={NavLink}
              to={paths.knowledgeDetail(id, t)}
              sx={{
                pb: 1.5, fontSize: 15, color: "text.secondary", borderBottom: "2px solid transparent", textDecoration: "none",
                whiteSpace: "nowrap", display: "inline-flex", alignItems: "center", gap: 0.75,
                "&.active": { color: "primary.main", fontWeight: 600, borderBottomColor: "primary.main" },
              }}
              aria-current={t === tab ? "page" : undefined}
            >
              {label(t)}
            </Box>
          ))}
        </Stack>
      )}

      {children}
    </Box>
  );
};

export default KnowledgeLayout;
