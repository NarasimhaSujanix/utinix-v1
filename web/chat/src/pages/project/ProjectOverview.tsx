import { useState } from "react";
import { Link as RouterLink } from "react-router";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { cardSx, cardTitleSx, FileTag, splitSx, UsageBar, shortAgo } from "components/sections/projects/refStyles";
import AvatarBubble from "components/common/AvatarBubble";
import Composer from "components/sections/chat/Composer";
import { paths } from "routes/paths";
import { relativeTime } from "lib/relativeTime";
import type { Activity, ChatSummary, ProjectFile } from "services/api/types";

export interface ProjectOverviewProps {
  projectId: string;
  projectName: string;
  instructions: string;
  capacityPct: number;
  chats: ChatSummary[];
  files: ProjectFile[];
  activity: Activity[];
  onSendChat: (text: string) => void;
  onOpenFile: (file: ProjectFile) => void;
}

type Sort = "recent" | "oldest" | "name";

// "Most recent" is newest first by last activity, whatever order the server sends.
export const sortChats = (chats: ChatSummary[], sort: Sort): ChatSummary[] => {
  const byTime = (x: ChatSummary, y: ChatSummary): number => Date.parse(y.updatedAt) - Date.parse(x.updatedAt);
  if (sort === "name") return [...chats].sort((x, y) => x.title.localeCompare(y.title));
  const recent = [...chats].sort(byTime);
  return sort === "oldest" ? recent.reverse() : recent;
};

const ProjectOverview = ({
  projectName,
  instructions,
  capacityPct,
  chats,
  files,
  activity,
  projectId,
  onSendChat,
  onOpenFile,
}: ProjectOverviewProps): JSX.Element => {
  const [sort, setSort] = useState<Sort>("recent");
  const shown = sortChats(chats, sort);
  return (
    <Box sx={splitSx}>
      <Stack spacing={2.25} sx={{ minWidth: 0 }}>
        <Box data-project-composer>
          <Composer placeholder={`Start a chat in ${projectName}...`} onSend={onSendChat} />
        </Box>
        <Stack direction="row" sx={{ alignItems: "center", gap: 1.25 }}>
          <Typography component="h2" sx={{ fontSize: 18, fontWeight: 700, lineHeight: 1.25, flex: 1 }}>
            Chats <Box component="span" sx={{ color: "var(--color-text3)", fontWeight: 500 }}>{chats.length}</Box>
          </Typography>
          <Box
            component="select"
            aria-label="Sort"
            value={sort}
            onChange={(e: React.ChangeEvent<HTMLSelectElement>) => { setSort(e.target.value as Sort); }}
            sx={{
              height: 32, fontSize: 13, px: "12px", pr: "30px", borderRadius: "8px", border: "1px solid var(--color-line2)",
              bgcolor: "var(--color-surface)", color: "var(--color-text)", fontFamily: "inherit", appearance: "none", cursor: "pointer",
              backgroundImage: "linear-gradient(45deg,transparent 50%,var(--color-text2) 50%),linear-gradient(135deg,var(--color-text2) 50%,transparent 50%)",
              backgroundPosition: "calc(100% - 15px) 13px,calc(100% - 10px) 13px", backgroundSize: "5px 5px", backgroundRepeat: "no-repeat",
            }}
          >
            <option value="recent">Most recent</option>
            <option value="oldest">Oldest</option>
            <option value="name">Name</option>
          </Box>
        </Stack>
        {shown.length === 0 ? (
          <Box sx={{ ...cardSx, textAlign: "center", color: "var(--color-text2)", py: 6, px: 2.5 }}>
            No chats yet - start one above.
          </Box>
        ) : (
          <Box sx={{ border: "1px solid var(--color-line)", borderRadius: "14px", overflow: "hidden" }}>
            {shown.map((c) => (
              <Stack
                key={c.id}
                component={RouterLink}
                to={paths.chat(c.id)}
                direction="row"
                sx={{
                  alignItems: "center",
                  gap: 1.75,
                  px: 2.25,
                  py: 1.75,
                  textDecoration: "none",
                  color: "var(--color-text)",
                  borderBottom: "1px solid var(--color-line)",
                  "&:last-child": { borderBottom: 0 },
                  "&:hover": { bgcolor: "var(--color-bg2)" },
                }}
              >
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Box component="b" sx={{ display: "block", fontSize: 15, fontWeight: 700, lineHeight: 1.5 }}>{c.title}</Box>
                  <Box component="span" sx={{ fontSize: 13, color: "var(--color-text2)", lineHeight: 1.5 }}>{c.previewText}</Box>
                </Box>
                <Box component="span" sx={{ fontSize: 12, color: "var(--color-text3)" }}>{relativeTime(c.updatedAt)}</Box>
              </Stack>
            ))}
          </Box>
        )}
      </Stack>

      <Stack spacing={1.75} sx={{ minWidth: 0 }}>
        <Box sx={cardSx}>
          <Stack direction="row" sx={{ alignItems: "center" }}>
            <Typography component="h3" sx={{ ...cardTitleSx, flex: 1 }}>Instructions</Typography>
            <Box component={RouterLink} to={paths.projectInstructions(projectId)} sx={{ fontSize: 13, color: "var(--color-primary)", textDecoration: "none" }}>
              Edit
            </Box>
          </Stack>
          <Typography sx={{ mt: 1, fontSize: 13, color: "var(--color-text2)", lineHeight: 1.5 }}>
            {instructions === "" ? "No instructions yet." : instructions}
          </Typography>
        </Box>

        <Stack spacing={1.25} sx={cardSx}>
          <Stack direction="row" sx={{ alignItems: "center" }}>
            <Typography component="h3" sx={{ ...cardTitleSx, flex: 1 }}>Knowledge</Typography>
            <Box component={RouterLink} to={paths.projectKnowledge(projectId)} sx={{ fontSize: 13, color: "var(--color-primary)", textDecoration: "none" }}>
              Manage
            </Box>
          </Stack>
          <UsageBar pct={capacityPct}>{String(capacityPct)}% of project capacity used</UsageBar>
          <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: "1fr 1fr" }}>
            {files.slice(0, 4).map((f) => (
              <Box
                key={f.id}
                component="button"
                type="button"
                onClick={() => { onOpenFile(f); }}
                sx={{
                  p: 1.25,
                  textAlign: "left",
                  font: "inherit",
                  cursor: "pointer",
                  borderRadius: "14px",
                  border: "1px solid var(--color-line)",
                  bgcolor: "var(--color-surface)",
                  color: "var(--color-text)",
                  minWidth: 0,
                  "&:hover": { borderColor: "var(--color-line2)" },
                }}
              >
                <FileTag type={f.type} />
                <Box sx={{ mt: 1, fontSize: 13, fontWeight: 600, lineHeight: 1.3, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{f.name}</Box>
                <Box sx={{ fontSize: 12, color: "var(--color-text2)" }}>{f.size}</Box>
              </Box>
            ))}
          </Box>
        </Stack>

        <Stack spacing={1.25} sx={cardSx}>
          <Typography component="h3" sx={cardTitleSx}>Activity</Typography>
          {activity.map((a, i) => (
            <Stack key={i} direction="row" sx={{ alignItems: "center", gap: 1.25, fontSize: 13 }}>
              <AvatarBubble name={a.actor.name} size={26} bg={a.actor.colorBg ?? "var(--color-primary-l)"} fg={a.actor.colorFg ?? "var(--color-primary-t)"} />
              <Box component="span" sx={{ flex: 1 }}>
                <b>{a.actor.name.split(" ")[0]}</b> {a.text}
              </Box>
              <Box component="span" sx={{ fontSize: 12, color: "var(--color-text3)" }}>{shortAgo(a.at)}</Box>
            </Stack>
          ))}
          {activity.length === 0 && (
            <Typography sx={{ fontSize: 13, color: "var(--color-text2)" }}>No activity yet.</Typography>
          )}
        </Stack>
      </Stack>
    </Box>
  );
};

export default ProjectOverview;
