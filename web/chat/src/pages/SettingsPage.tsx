import { useState } from "react";
import { useNavigate, useParams, Link as RouterLink } from "react-router";
import useSWR from "swr";
import { useSnackbar } from "notistack";
import Box from "@mui/material/Box";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import SettingsProfile from "components/sections/settings/SettingsProfile";
import { profilePatch } from "lib/profile";
import SettingsUsage from "components/sections/settings/SettingsUsage";
import SettingsPrompts from "components/sections/settings/SettingsPrompts";
import SettingsAppearance, { type AppearanceValues } from "components/sections/settings/SettingsAppearance";
import SettingsMemory from "components/sections/settings/SettingsMemory";
import SettingsStyles from "components/sections/settings/SettingsStyles";
import SettingsCapabilities, { type CapabilityRow } from "components/sections/settings/SettingsCapabilities";
import SettingsNotifications, { type NotificationChannel } from "components/sections/settings/SettingsNotifications";
import SettingsDesktop from "components/sections/settings/SettingsDesktop";
import SettingsPrivacy from "components/sections/settings/SettingsPrivacy";
import ConfirmDialog from "components/sections/home/ConfirmDialog";
import { refreshChatLists } from "components/sections/home/chatListShared";
import { useSettings } from "providers/SettingsProvider";
import * as meApi from "services/api/me";
import type { Capabilities, Memory, Profile, SavedPrompt, Style, Usage } from "services/api/types";

const sections = [
  { key: "profile", label: "Profile" },
  { key: "usage", label: "My usage" },
  { key: "prompts", label: "Saved prompts" },
  { key: "appearance", label: "Appearance" },
  { key: "memory", label: "Memory" },
  { key: "styles", label: "Styles" },
  { key: "capabilities", label: "Capabilities" },
  { key: "notifications", label: "Notifications" },
  { key: "desktop", label: "Desktop app" },
  { key: "privacy", label: "Privacy & data" },
];

const CAPABILITY_ROWS: Array<{ key: string; label: string; source?: string; locked?: boolean }> = [
  { key: "codeExec", label: "Code execution & file creation", source: "Run analysis in a sandbox and create Excel, Word and PDF files" },
  { key: "research", label: "Research mode", source: "Allow multi-step research across your sources" },
  { key: "memory", label: "Personal memory", source: "Remember useful context from your chats" },
  { key: "vision", label: "Read images and scans", source: "Meter photos, scanned forms and screenshots" },
  { key: "webSearch", label: "Web search", source: "Turned off by your administrator", locked: true },
];

const SettingsPage = (): JSX.Element => {
  const { section = "profile" } = useParams<{ section?: string }>();
  const navigate = useNavigate();
  const { enqueueSnackbar } = useSnackbar();
  const { settings, update } = useSettings();
  const [confirmDeleteAll, setConfirmDeleteAll] = useState(false);

  const { data: profile, mutate: mutateProfile } = useSWR<Profile>(section === "profile" ? "/me/profile" : null);
  const { data: usage } = useSWR<Usage>(section === "usage" ? "/me/usage" : null);
  const { data: prompts, mutate: mutatePrompts } = useSWR<SavedPrompt[]>(section === "prompts" ? "/me/prompts" : null);
  const { data: memory, mutate: mutateMemory } = useSWR<Memory[]>(section === "memory" ? "/me/memory" : null);
  const { data: styles, mutate: mutateStyles } = useSWR<Array<Style & { default?: boolean }>>(
    section === "styles" ? "/me/styles" : null,
  );
  const { data: caps, mutate: mutateCaps } = useSWR<Capabilities>(section === "capabilities" ? "/me/capabilities" : null);
  const { data: prefs, mutate: mutatePrefs } = useSWR<meApi.NotifPrefRowDto[]>(
    section === "notifications" ? "/me/notification-prefs" : null,
  );
  const { data: privacy } = useSWR<{ archiveDays: number }>(section === "privacy" ? "/me/privacy" : null);

  const notify = (message: string): void => {
    enqueueSnackbar(message, { variant: "success" });
  };

  const appearance: AppearanceValues = {
    theme: settings.themePreset,
    fontFamily: settings.fontFamily,
    fontSize: settings.fontSize,
    enterToSend: settings.enterToSend,
    showThinking: settings.showThinkingByDefault,
  };

  const cell = (c: { used: number; limit: number } | undefined): { used: number; limit: number } =>
    c ?? { used: 0, limit: 1 };

  const capRows: CapabilityRow[] = CAPABILITY_ROWS.map((r) => ({
    key: r.key,
    label: r.label,
    enabled: r.locked === true ? false : caps?.[r.key] === true,
    ...(r.source !== undefined ? { source: r.source } : {}),
    ...(r.locked !== undefined ? { locked: r.locked } : {}),
  }));

  return (
    <Box sx={{ px: { xs: 2, md: 5 }, py: { xs: 3, md: 5 }, maxWidth: 820, mx: "auto" }}>
      <Tabs
        value={section}
        variant="scrollable"
        scrollButtons="auto"
        aria-label="Settings sections"
        sx={{ display: { xs: "flex", md: "none" }, mb: 2 }}
      >
        {sections.map((s) => (
          <Tab key={s.key} value={s.key} label={s.label} component={RouterLink} to={`/settings/${s.key}`} sx={{ textTransform: "none" }} />
        ))}
      </Tabs>

      {section === "profile" && profile !== undefined && (
        <SettingsProfile
          key={JSON.stringify(profile)}
          initial={{ nickname: profile.nickname ?? "", dept: profile.dept ?? "", lang: profile.lang ?? "en-IN", context: profile.context ?? "" }}
          onSave={async (v) => {
            await meApi.patchProfile(profilePatch(v));
            await mutateProfile();
            notify("Profile saved");
          }}
        />
      )}
      {section === "usage" && usage !== undefined && (
        <SettingsUsage
          usage={{
            messages: cell(usage.messages),
            research: cell(usage.research),
            files: cell(usage.files),
            topAssistant: usage.topAssistantId ?? "none yet",
          }}
          onRequestHigher={(kind) => {
            void meApi.requestLimit({ kind, amount: 100, reason: "Requested from settings" }).then(() => {
              notify("Request sent to your administrator");
            });
          }}
        />
      )}
      {section === "prompts" && (
        <SettingsPrompts
          prompts={prompts ?? []}
          onAdd={async (name, body) => {
            await meApi.addPrompt(name, body);
            await mutatePrompts();
            notify("Saved prompt added");
          }}
          onDelete={async (id) => {
            await meApi.deletePrompt(id);
            await mutatePrompts();
          }}
        />
      )}
      {section === "appearance" && (
        <SettingsAppearance
          key={JSON.stringify(appearance)}
          initial={appearance}
          onSave={(v) => {
            update({
              themePreset: v.theme,
              fontFamily: v.fontFamily,
              fontSize: v.fontSize,
              enterToSend: v.enterToSend,
              showThinkingByDefault: v.showThinking,
            });
            notify("Appearance saved");
          }}
        />
      )}
      {section === "memory" && (
        <SettingsMemory
          items={memory ?? []}
          onAdd={async (text) => {
            await meApi.addMemory(text);
            await mutateMemory();
          }}
          onDelete={async (id) => {
            await meApi.deleteMemory(id);
            await mutateMemory();
          }}
          onClearAll={async () => {
            await meApi.clearMemory();
            await mutateMemory();
          }}
        />
      )}
      {section === "styles" && (
        <SettingsStyles
          styles={(styles ?? []).map((s) => ({
            id: s.id,
            name: s.name,
            ...(s.desc !== undefined ? { desc: s.desc } : {}),
            ...(s.builtin !== undefined ? { builtin: s.builtin } : {}),
            defaultStyle: s.default === true,
          }))}
          onAdd={async (name, sample) => {
            await meApi.addStyle(name, sample);
            await mutateStyles();
            notify("Style created");
          }}
          onDelete={async (id) => {
            await meApi.deleteStyle(id);
            await mutateStyles();
          }}
          onSetDefault={async (id) => {
            await meApi.setDefaultStyle(id);
            await mutateStyles();
          }}
        />
      )}
      {section === "capabilities" && (
        <SettingsCapabilities
          rows={capRows}
          onToggle={(key, on) => {
            void meApi.patchCapabilities({ [key]: on }).then(() => mutateCaps());
          }}
        />
      )}
      {section === "notifications" && (
        <SettingsNotifications
          rows={prefs ?? []}
          onToggle={(event, channel: NotificationChannel, on) => {
            void meApi.patchNotificationPref(event, channel, on).then((next) => mutatePrefs(next, { revalidate: false }));
          }}
        />
      )}
      {section === "desktop" && <SettingsDesktop />}
      {section === "privacy" && (
        <SettingsPrivacy
          archiveDays={privacy?.archiveDays ?? 90}
          onExport={async () => {
            await meApi.exportMyData();
            notify("Export started. You will be notified when it is ready.");
          }}
          onDeleteAllChats={() => {
            setConfirmDeleteAll(true);
          }}
        />
      )}
      {!sections.some((s) => s.key === section) && (
        <Box sx={{ color: "text.secondary" }}>
          Unknown settings section. <RouterLink to="/settings/profile">Back to profile</RouterLink>
        </Box>
      )}

      <ConfirmDialog
        open={confirmDeleteAll}
        title="Delete all chats?"
        text="Every chat in this workspace will be deleted. Artifacts and projects stay. This can't be undone."
        confirmLabel="Delete all"
        onClose={() => {
          setConfirmDeleteAll(false);
        }}
        onConfirm={() => {
          void meApi.deleteAllChats().then(() => {
            void refreshChatLists();
            notify("All chats deleted");
            void navigate("/");
          });
        }}
      />
    </Box>
  );
};

export default SettingsPage;
