import { Link as RouterLink } from "react-router";
import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import StatusChip from "components/common/StatusChip";
import { paths } from "routes/paths";
import type { KnowledgeItem, KnowledgeRole } from "services/api/knowledge";

export const RoleChip = ({ role }: { role: KnowledgeRole }): JSX.Element | null =>
  role === "none" ? (
    <StatusChip tone="err" label="Restricted" />
  ) : (
    <StatusChip
      tone={role === "owner" ? "review" : "neutral"}
      label={role === "owner" ? "Owner" : role === "editor" ? "Editor" : "Reader"}
    />
  );

export const documentsText = (count = 0): string => `${count.toLocaleString("en-IN")} document${count === 1 ? "" : "s"}`;

const KnowledgeCard = ({ k }: { k: KnowledgeItem }): JSX.Element => (
  <Paper
    component={RouterLink}
    to={paths.knowledgeDetail(k.id)}
    elevation={0}
    sx={{
      p: 2.25,
      borderRadius: 3,
      border: "1px solid var(--color-line)",
      bgcolor: "var(--color-surface)",
      textDecoration: "none",
      color: "var(--color-text)",
      display: "flex",
      flexDirection: "column",
      gap: 1,
      opacity: k.noAccess === true ? 0.65 : 1,
      "&:hover": { borderColor: "var(--color-line2)", boxShadow: "var(--shadow-1)" },
    }}
  >
    <Stack direction="row" sx={{ alignItems: "center" }}>
      <Box
        sx={{
          width: 40,
          height: 40,
          borderRadius: 1.5,
          bgcolor: "var(--color-secondary-l)",
          color: "var(--color-secondary-t)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <Icon icon="material-symbols:menu-book-outline-rounded" width={22} />
      </Box>
      <Box sx={{ flex: 1 }} />
      <RoleChip role={k.role} />
    </Stack>
    <Typography sx={{ fontWeight: 600, fontSize: 15.5 }}>{k.name}</Typography>
    <Typography variant="caption" sx={{ color: "text.secondary" }}>
      {[k.dept, documentsText(k.count), k.owner && `owner ${k.owner.name}`].filter(Boolean).join(" - ")}
    </Typography>
    <Stack direction="row" spacing={0.75} useFlexGap sx={{ flexWrap: "wrap", alignItems: "center", color: "text.secondary", fontSize: 12 }}>
      {k.quality?.[0] !== undefined && <span>Read quality {k.quality[0]}%</span>}
      {k.sources?.map((s, i) => (
        <Stack key={s.name} direction="row" spacing={0.5} sx={{ alignItems: "center" }}>
          {(i > 0 || k.quality?.[0] !== undefined) && <span>-</span>}
          <Icon icon={s.icon} width={14} />
          <span>{s.name}</span>
        </Stack>
      ))}
    </Stack>
    {k.role === "owner" && (k.reviewCount ?? 0) > 0 && (
      <Box sx={{ alignSelf: "flex-start" }}>
        <StatusChip tone="warn" label={`${String(k.reviewCount)} waiting for review`} />
      </Box>
    )}
  </Paper>
);

export default KnowledgeCard;
