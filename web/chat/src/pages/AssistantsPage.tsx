import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";
import useSWR from "swr";
import { Icon } from "@iconify/react";
import { useSnackbar } from "notistack";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import InputAdornment from "@mui/material/InputAdornment";
import MenuItem from "@mui/material/MenuItem";
import Skeleton from "@mui/material/Skeleton";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import PageHeader from "components/common/PageHeader";
import Tabs from "components/common/Tabs";
import AssistantCard, {
  type AssistantCardData,
} from "components/sections/assistants/AssistantCard";
import { paths } from "routes/paths";
import { useChat } from "providers/ChatProvider";
import {
  createAssistant,
  getAssistant,
  requestPublish,
  type AssistantDetail,
} from "services/api/assistants";

/** /assistants/:dept carries either a tab (owned, mine) or a department to filter All by. */
export const readAssistantsSegment = (segment: string | undefined): { tab: "all" | "owned" | "mine"; dept: string } =>
  segment === "owned" || segment === "mine" ? { tab: segment, dept: "" } : { tab: "all", dept: segment ?? "" };

const AssistantsPage = (): JSX.Element => {
  // The route is /assistants/:dept, where the segment is a tab (owned, mine) or a department name.
  const { dept: segment } = useParams<{ dept?: string }>();
  const navigate = useNavigate();
  const { enqueueSnackbar } = useSnackbar();
  const { setAssistant } = useChat();
  const { tab, dept: segmentDept } = readAssistantsSegment(segment);
  const setTab = (next: string): void => { void navigate(paths.assistants(next === "all" ? undefined : next)); };
  const [dept, setDept] = useState(segmentDept);
  const [seenSegment, setSeenSegment] = useState(segment);
  if (segment !== seenSegment) {
    setSeenSegment(segment);
    setDept(segmentDept);
  }
  const [q, setQ] = useState("");
  const [openId, setOpenId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const scopeQs = tab === "all" ? "" : `scope=${tab}`;
  const { data, isLoading, mutate } = useSWR<{ items: AssistantCardData[] }>(
    `/assistants${scopeQs === "" ? "" : `?${scopeQs}`}`,
  );
  const { data: allData } = useSWR<{ items: AssistantCardData[] }>("/assistants");
  const { data: detail } = useSWR<AssistantDetail>(openId === null ? null : `/assistants/${openId}`, () =>
    getAssistant(openId ?? ""),
  );

  const depts = useMemo(
    () => [...new Set((allData?.items ?? []).map((a) => a.dept))].sort(),
    [allData],
  );
  const items = (data?.items ?? []).filter(
    (a) =>
      (dept === "" || a.dept === dept) &&
      (q.trim() === "" || `${a.name} ${a.desc} ${a.dept}`.toLowerCase().includes(q.trim().toLowerCase())),
  );

  const startChat = (id: string): void => {
    setAssistant(id);
    setOpenId(null);
    void navigate("/");
  };

  const reqPublish = async (id: string): Promise<void> => {
    try {
      await requestPublish(id);
      await mutate();
      enqueueSnackbar("Sent to admins for approval", { variant: "success" });
    } catch {
      enqueueSnackbar("Could not send the request", { variant: "error" });
    }
  };

  return (
    <Box sx={{ px: { xs: 2.5, md: 5 }, py: { xs: 3, md: 4 }, maxWidth: 1280, mx: "auto" }}>
      <PageHeader
        title={tab === "owned" ? "Owned by me" : tab === "mine" ? "Made by me" : "Assistants"}
        description={
          tab === "owned"
            ? "Assistants you own. You can change their setup, add knowledge and publish new versions."
            : tab === "mine"
              ? "Assistants you built. Private ones only you can use; publishing to a group needs an admin's approval."
              : "Ready-made assistants for each department, each answering from its own approved documents."
        }
        actions={
          <Button
            variant="contained"
            startIcon={<Icon icon="material-symbols:add-rounded" width={18} />}
            onClick={() => { setCreating(true); }}
          >
            Create assistant
          </Button>
        }
      />
      <Tabs
        value={tab}
        onChange={setTab}
        items={[
          { value: "all", label: "All assistants" },
          { value: "owned", label: "Owned by me" },
          { value: "mine", label: "Made by me" },
        ]}
      />
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5} sx={{ mt: 2.5 }}>
        <TextField
          size="small"
          placeholder="Search assistants"
          value={q}
          onChange={(e) => { setQ(e.target.value); }}
          sx={{ width: { xs: "100%", sm: 380 } }}
          slotProps={{
            htmlInput: { "aria-label": "Search assistants" },
            input: {
              startAdornment: (
                <InputAdornment position="start">
                  <Icon icon="material-symbols:search-rounded" width={18} />
                </InputAdornment>
              ),
            },
          }}
        />
        <TextField
          select
          size="small"
          label="Department"
          value={dept}
          onChange={(e) => { setDept(e.target.value); }}
          sx={{ width: { xs: "100%", sm: 240 } }}
        >
          <MenuItem value="">All departments</MenuItem>
          {depts.map((d) => (
            <MenuItem key={d} value={d}>{d}</MenuItem>
          ))}
        </TextField>
      </Stack>
      <Box
        sx={{
          mt: 3,
          display: "grid",
          gap: 2,
          gridTemplateColumns: { xs: "1fr", sm: "repeat(2, minmax(0, 1fr))", md: "repeat(3, minmax(0, 1fr))" },
        }}
      >
        {isLoading && Array.from({ length: 6 }).map((_, i) => (
          <Skeleton key={i} variant="rounded" height={180} />
        ))}
        {!isLoading && items.map((a) => (
          <Box key={a.id} sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
            <AssistantCard a={a} onOpen={(x) => { setOpenId(x.id); }} />
            {tab === "mine" && (
              <Stack direction="row" spacing={1}>
                <Button size="small" onClick={() => void navigate(paths.assistant(a.id, "setup"))}>Edit</Button>
                {a.status === "private" && (
                  <Button size="small" onClick={() => void reqPublish(a.id)}>Request to publish</Button>
                )}
              </Stack>
            )}
          </Box>
        ))}
        {!isLoading && items.length === 0 && (
          <Typography sx={{ color: "text.secondary" }}>No assistants match.</Typography>
        )}
      </Box>

      <Dialog open={openId !== null} onClose={() => { setOpenId(null); }} fullWidth maxWidth="sm">
        <DialogTitle sx={{ fontWeight: 700 }}>
          {detail?.name ?? "Assistant"}
          <Typography variant="body2" sx={{ color: "text.secondary" }}>{detail?.dept}</Typography>
        </DialogTitle>
        <DialogContent>
          {detail !== undefined && (
            <Stack spacing={2}>
              <Typography>{detail.desc}</Typography>
              <Stack spacing={0.5}>
                <Typography variant="body2"><b>Answers from:</b> {detail.know}</Typography>
                <Typography variant="body2"><b>Can use:</b> {detail.toolsText}</Typography>
                <Typography variant="body2"><b>Languages:</b> {detail.languages.join(", ")}</Typography>
                <Typography variant="body2"><b>Owner:</b> {detail.ownerName}{detail.ownedByMe === true ? " (you)" : ""}</Typography>
              </Stack>
              {detail.starters.length > 0 && (
                <Stack spacing={0.5}>
                  <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>Try asking</Typography>
                  {detail.starters.map((s) => (
                    <Typography key={s} variant="body2" sx={{ color: "text.secondary" }}>{s}</Typography>
                  ))}
                </Stack>
              )}
              <Typography variant="caption" sx={{ color: "text.secondary" }}>
                You only see passages you are allowed to open. Anything it writes to another system waits for your approval.
              </Typography>
            </Stack>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => { setOpenId(null); }}>Close</Button>
          {detail?.canEdit === true ? (
            <Button onClick={() => void navigate(paths.assistant(detail.id))}>Manage</Button>
          ) : (
            <Button onClick={() => { enqueueSnackbar("Suggestion sent to the owner", { variant: "success" }); setOpenId(null); }}>
              Suggest a change
            </Button>
          )}
          <Button variant="contained" onClick={() => { startChat(openId ?? ""); }}>Start a chat</Button>
        </DialogActions>
      </Dialog>

      <CreateDialog
        open={creating}
        onClose={() => { setCreating(false); }}
        onCreated={async (_a, pending) => {
          setCreating(false);
          await mutate();
          enqueueSnackbar(pending ? "Created, sent to admins for publishing approval" : "Assistant created (private)", {
            variant: "success",
          });
          void navigate(paths.assistants("mine"));
        }}
      />
    </Box>
  );
};

const CreateDialog = ({
  open,
  onClose,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  onCreated: (a: AssistantCardData, pending: boolean) => Promise<void>;
}): JSX.Element => {
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [instructions, setInstructions] = useState("");
  const [scope, setScope] = useState<"me" | "request">("me");
  const [busy, setBusy] = useState(false);
  const [touched, setTouched] = useState(false);

  const submit = async (): Promise<void> => {
    setTouched(true);
    if (name.trim() === "") return;
    setBusy(true);
    try {
      const a = await createAssistant({
        name: name.trim(),
        desc: desc.trim(),
        instructions: instructions.trim(),
        publishScope: scope,
      });
      setName("");
      setDesc("");
      setInstructions("");
      setTouched(false);
      await onCreated(a, scope === "request");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle sx={{ fontWeight: 700 }}>Create an assistant</DialogTitle>
      <DialogContent>
        <Stack spacing={2} sx={{ mt: 1 }}>
          <TextField
            label="Name"
            placeholder="e.g. Exception code explainer"
            value={name}
            onChange={(e) => { setName(e.target.value); }}
            error={touched && name.trim() === ""}
            helperText={touched && name.trim() === "" ? "Give it a name" : undefined}
          />
          <TextField label="Short description" value={desc} onChange={(e) => { setDesc(e.target.value); }} />
          <TextField
            label="Instructions"
            placeholder="Who it is for, what it should do, tone, format. It always cites sources."
            value={instructions}
            onChange={(e) => { setInstructions(e.target.value); }}
            multiline
            minRows={4}
          />
          <TextField
            select
            label="Who can use it"
            value={scope}
            onChange={(e) => { setScope(e.target.value as "me" | "request"); }}
          >
            <MenuItem value="me">Only me</MenuItem>
            <MenuItem value="request">Request to publish to Billing Operations (admin approval)</MenuItem>
          </TextField>
          <Typography variant="caption" sx={{ color: "text.secondary" }}>
            Guardrails and your organisation's policies apply to every assistant and cannot be turned off.
          </Typography>
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" disabled={busy} onClick={() => void submit()}>
          Create
        </Button>
      </DialogActions>
    </Dialog>
  );
};

export default AssistantsPage;
