import type { ReactNode } from "react";
import { NavLink } from "react-router";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import { paths } from "routes/paths";
import { btnNeutralSx } from "components/sections/projects/refStyles";
import AvatarBubble from "components/common/AvatarBubble";
import { colorToFg, colorToTone } from "components/sections/projects/ProjectCard";
import type { Project, UserRef } from "services/api/types";

export type ProjectTab = "overview" | "knowledge" | "instructions" | "members" | "settings";

export const projectTabs: readonly ProjectTab[] = [
  "overview",
  "knowledge",
  "instructions",
  "members",
  "settings",
];

export interface ProjectLayoutProps {
  projectId: string;
  project: Project | undefined;
  memberCount: number;
  onToggleStar: () => void;
  onShare: () => void;
  onNewChat: () => void;
  children: ReactNode;
}

const labelFor = (tab: ProjectTab, fileCount: number, memberCount: number): string =>
  tab === "overview" ? "Overview"
    : tab === "knowledge" ? `Knowledge (${String(fileCount)})`
      : tab === "instructions" ? "Instructions"
        : tab === "members" ? `Members (${String(memberCount)})`
          : "Settings";

const AvatarStack = ({ members }: { members: UserRef[] }): JSX.Element => (
  <Stack direction="row" sx={{ alignItems: "center", display: { xs: "none", md: "flex" } }}>
    {members.slice(0, 4).map((m, i) => (
      <Box key={m.id} sx={{ ml: i === 0 ? 0 : -1.25, border: "2px solid var(--color-bg)", borderRadius: "50%", display: "inline-flex" }}>
        <AvatarBubble name={m.name} size={32} bg={m.colorBg ?? "var(--color-primary-l)"} fg={m.colorFg ?? "var(--color-primary-t)"} />
      </Box>
    ))}
    {members.length > 4 && (
      <Box
        sx={{
          ml: -1.25, width: 36, height: 36, borderRadius: "50%", display: "flex", alignItems: "center", justifyContent: "center",
          bgcolor: "var(--color-bg3)", color: "var(--color-text2)", fontSize: 12, fontWeight: 700, border: "2px solid var(--color-bg)",
        }}
      >
        +{members.length - 4}
      </Box>
    )}
  </Stack>
);

const ProjectLayout = ({
  projectId,
  project,
  memberCount,
  onToggleStar,
  onShare,
  onNewChat,
  children,
}: ProjectLayoutProps): JSX.Element => (
  <Box sx={{ px: { xs: 2.5, md: 5 }, py: { xs: 3, md: 4 }, maxWidth: 1280, mx: "auto", width: "100%" }}>
    <Box sx={{ display: "flex", flexWrap: "wrap", gap: 2, alignItems: "flex-end", justifyContent: "space-between", mb: 3 }}>
      <Stack direction="row" spacing={1.75} sx={{ alignItems: "flex-start", minWidth: 0 }}>
        <Box
          sx={{
            width: 52, height: 52, borderRadius: 3.5, flexShrink: 0, display: "flex", alignItems: "center", justifyContent: "center",
            bgcolor: project ? colorToTone[project.color] : "var(--color-bg2)",
            color: project ? colorToFg[project.color] : "var(--color-text2)",
          }}
        >
          <Icon icon="material-symbols:folder-outline-rounded" width={26} />
        </Box>
        <Box sx={{ minWidth: 0 }}>
          <Typography variant="h1" sx={{ fontSize: 30, fontWeight: 700, lineHeight: 1.2 }}>
            {project?.name ?? "Project"}
          </Typography>
          {project?.desc !== undefined && (
            <Typography sx={{ mt: 0.75, color: "var(--color-text2)" }}>{project.desc}</Typography>
          )}
        </Box>
      </Stack>
      <Stack direction="row" spacing={1.25} sx={{ alignItems: "center", flexShrink: 0 }}>
        <AvatarStack members={project?.members ?? []} />
        <IconButton
          aria-label={project?.starred === true ? "Unstar project" : "Star project"}
          aria-pressed={project?.starred === true}
          onClick={onToggleStar}
          sx={{ width: 34, height: 34, borderRadius: "8px", color: project?.starred === true ? "var(--color-primary)" : "var(--color-text2)" }}
        >
          <Icon icon="material-symbols:star-outline-rounded" width={18} />
        </IconButton>
        <Button variant="outlined" sx={btnNeutralSx} onClick={onShare} startIcon={<Icon icon="material-symbols:ios-share-rounded" width={18} />}>
          Share
        </Button>
        <Button variant="contained" onClick={onNewChat} startIcon={<Icon icon="material-symbols:add-rounded" width={18} />}>
          New chat
        </Button>
      </Stack>
    </Box>

    <Stack
      component="nav"
      aria-label="Project sections"
      direction="row"
      spacing={3}
      sx={{ borderBottom: "1px solid var(--color-line)", overflowX: "auto", mb: 3 }}
    >
      {projectTabs.map((t) => (
        <Box
          key={t}
          component={NavLink}
          to={paths.project(projectId, t)}
          sx={{
            pb: 1.5,
            fontSize: 15,
            color: "text.secondary",
            borderBottom: "2px solid transparent",
            textDecoration: "none",
            whiteSpace: "nowrap",
            "&.active": { color: "primary.main", fontWeight: 600, borderBottomColor: "primary.main" },
          }}
        >
          {labelFor(t, project?.filesCount ?? 0, memberCount)}
        </Box>
      ))}
    </Stack>

    {children}
  </Box>
);

export default ProjectLayout;
