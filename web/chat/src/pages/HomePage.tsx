import { Icon } from "@iconify/react";
import { Box, Button, Chip, Stack, Typography } from "@mui/material";
import { Link as RouterLink, useNavigate } from "react-router";
import useSWR from "swr";
import Composer from "components/sections/chat/Composer";
import SourceDrawer from "components/sections/chat/SourceDrawer";
import FeedbackModal from "components/sections/chat/FeedbackModal";
import { useAuth } from "providers/AuthProvider";
import { useChat } from "providers/ChatProvider";
import { realChat } from "config";
import { paths } from "routes/paths";
import type { Banner, Suggestions } from "services/api/types";

const greet = (): string => {
  const h = new Date().getHours();
  if (h < 12) return "Good morning";
  if (h < 17) return "Good afternoon";
  return "Good evening";
};

const PROJECT_TONE: Record<string, [string, string]> = {
  pri: ["var(--color-primary-l)", "var(--color-primary-t)"],
  sec: ["var(--color-secondary-l)", "var(--color-secondary-t)"],
  ok: ["var(--color-ok-l)", "var(--color-ok-t)"],
  warn: ["var(--color-warn-l)", "var(--color-warn-t)"],
  err: ["var(--color-err-l)", "var(--color-err-t)"],
};

const SectionHead = ({ title, to, linkLabel }: { title: string; to: string; linkLabel: string }): JSX.Element => (
  <Stack direction="row" sx={{ alignItems: "baseline" }}>
    <Typography component="h2" sx={{ fontSize: 18, fontWeight: 700, flex: 1 }}>
      {title}
    </Typography>
    <Typography component={RouterLink} to={to} sx={{ fontSize: 14, color: "var(--color-primary)", textDecoration: "none" }}>
      {linkLabel}
    </Typography>
  </Stack>
);

const HomePage = (): JSX.Element => {
  const { user, activeWorkspaceId } = useAuth();
  const { openSourceId, closeSource, startNewChat } = useChat();
  const navigate = useNavigate();
  const { data: suggestions } = useSWR<Suggestions>(
    activeWorkspaceId ? `/workspaces/${activeWorkspaceId}/suggestions` : null,
  );
  // With the real chat on, starter questions come from Weave (#542), chosen by the person's own
  // departments; recent projects and artifacts still come from the workspace call.
  const { data: mine } = useSWR<{ starters: Array<{ id: string; text: string }> }>(realChat ? "/suggestions" : null);
  const starters: Array<{ text: string; label?: string; icon?: string }> = realChat ? (mine?.starters ?? []) : (suggestions?.starters ?? []);
  const { data: banners } = useSWR<Banner[]>(
    activeWorkspaceId ? `/workspaces/${activeWorkspaceId}/banners` : null,
  );

  const handleSend = async (text: string): Promise<void> => {
    const newChatId = await startNewChat(text);
    if (newChatId) void navigate(paths.chat(newChatId));
  };

  const first = (user?.name ?? "").split(" ")[0] ?? "";
  const callouts = (banners ?? []).filter((b) => b.actionHref !== undefined);
  const today = new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" });

  return (
    <Box>
      <Box sx={{ maxWidth: 820, mx: "auto", px: 3, pt: 7, pb: 5, display: "flex", flexDirection: "column", gap: 3 }}>
        <Box>
          <Typography sx={{ fontSize: 14, color: "var(--color-text2)" }}>{today}</Typography>
          <Typography component="h1" sx={{ fontSize: { xs: 30, sm: 40 }, fontWeight: 700, lineHeight: 1.2, mt: 0.5 }}>
            {greet()}
            {first !== "" ? `, ${first}` : ""}
          </Typography>
        </Box>

        <Composer placeholder="How can I help you today?" onSend={(t) => void handleSend(t)} />

        {starters.length ? (
          <Stack direction="row" spacing={1.25} sx={{ flexWrap: "wrap" }} useFlexGap>
            {starters.slice(0, 5).map((s) => (
              <Chip
                key={s.text}
                clickable
                variant="outlined"
                icon={s.icon ? <Icon icon={s.icon} width={16} /> : undefined}
                label={s.label ?? s.text}
                onClick={() => void handleSend(s.text)}
                sx={{ borderRadius: 999, height: 36, fontSize: 14 }}
              />
            ))}
            <Chip
              clickable
              variant="outlined"
              component={RouterLink}
              to={paths.assistants()}
              icon={<Icon icon="material-symbols:grid-view-outline-rounded" width={16} />}
              label="Browse assistants"
              sx={{ borderRadius: 999, height: 36, fontSize: 14 }}
            />
          </Stack>
        ) : null}

        {(suggestions?.recentProjects ?? []).length > 0 ? (
          <Stack spacing={1.75} component="section" sx={{ borderTop: "1px solid var(--color-line)", pt: 3 }}>
            <SectionHead title="Continue in your projects" to={paths.projects} linkLabel="All projects" />
            <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "repeat(auto-fit, minmax(220px, 1fr))" } }}>
              {(suggestions?.recentProjects ?? []).slice(0, 3).map((p) => {
                const tone = PROJECT_TONE[p.color] ?? PROJECT_TONE.pri ?? ["", ""];
                return (
                  <Box
                    key={p.id}
                    component={RouterLink}
                    to={paths.project(p.id)}
                    sx={{
                      display: "flex",
                      flexDirection: "column",
                      gap: 0.75,
                      p: 2,
                      borderRadius: 3,
                      bgcolor: "var(--color-bg2)",
                      color: "var(--color-text)",
                      textDecoration: "none",
                      "&:hover": { bgcolor: "var(--color-bg3)" },
                    }}
                  >
                    <Box sx={{ width: 36, height: 36, borderRadius: "50%", bgcolor: tone[0], color: tone[1], display: "flex", alignItems: "center", justifyContent: "center" }}>
                      <Icon icon="material-symbols:folder-open-outline-rounded" width={18} />
                    </Box>
                    <Typography sx={{ fontWeight: 700, fontSize: 15, mt: 0.5 }}>{p.name}</Typography>
                    <Typography
                      variant="body2"
                      color="text.secondary"
                      sx={{ overflow: "hidden", maxHeight: "3em" }}
                    >
                      {p.desc}
                    </Typography>
                    <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5 }}>
                      {p.chats ?? 0} {p.chats === 1 ? "chat" : "chats"}
                    </Typography>
                  </Box>
                );
              })}
            </Box>
          </Stack>
        ) : null}

        {(suggestions?.recentArtifacts ?? []).length > 0 ? (
          <Stack spacing={1.75} component="section">
            <SectionHead title="Recent artifacts" to={paths.artifacts()} linkLabel="View all" />
            <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", sm: "repeat(auto-fit, minmax(200px, 1fr))" } }}>
              {(suggestions?.recentArtifacts ?? []).slice(0, 3).map((a) => (
                <Box
                  key={a.id}
                  component={RouterLink}
                  to={paths.artifact(a.id)}
                  sx={{
                    display: "block",
                    p: 2,
                    borderRadius: 3,
                    border: "1px solid var(--color-line)",
                    bgcolor: "var(--color-surface)",
                    color: "var(--color-text)",
                    textDecoration: "none",
                    "&:hover": { bgcolor: "var(--color-bg2)" },
                  }}
                >
                  <Typography sx={{ fontWeight: 600, fontSize: 15 }} noWrap>
                    {a.title}
                  </Typography>
                  <Typography variant="caption" color="text.secondary">
                    {a.type}
                  </Typography>
                </Box>
              ))}
            </Box>
          </Stack>
        ) : null}

        {callouts.map((b) => (
          <Stack
            key={b.id}
            direction="row"
            spacing={2}
            sx={{ alignItems: "center", flexWrap: "wrap", p: 2.5, borderRadius: 3, bgcolor: "var(--color-secondary-l)", color: "var(--color-secondary-t)" }}
            useFlexGap
          >
            <Icon icon="material-symbols:power-outline-rounded" width={28} />
            <Box sx={{ flex: "1 1 260px" }}>{b.text}</Box>
            {b.actionHref && b.actionLabel ? (
              <Button component={RouterLink} to={b.actionHref} variant="contained">
                {b.actionLabel}
              </Button>
            ) : null}
          </Stack>
        ))}

        <Typography variant="caption" color="text.secondary" sx={{ textAlign: "center" }}>
          Utinix AI runs on your organisation&apos;s private infrastructure. Responses can be wrong, so check important figures.
        </Typography>
      </Box>

      <SourceDrawer openId={openSourceId} onClose={closeSource} />
      <FeedbackModal />
    </Box>
  );
};

export default HomePage;
