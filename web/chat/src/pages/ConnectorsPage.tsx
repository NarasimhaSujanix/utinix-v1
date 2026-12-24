import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";
import useSWR from "swr";
import { useSnackbar } from "notistack";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import InputAdornment from "@mui/material/InputAdornment";
import Skeleton from "@mui/material/Skeleton";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { Icon } from "@iconify/react";
import PageHeader from "components/common/PageHeader";
import ConnectorCard, {
  categoryLabel,
  type ConnectorCardData,
} from "components/sections/connectors/ConnectorCard";
import ConnectorDetailDrawer, {
  type ConnectorDetail,
  type ToolPolicy,
} from "components/sections/connectors/ConnectorDetailDrawer";
import ConnectorConfirmDialog, {
  type ConfirmMode,
} from "components/sections/connectors/ConnectorConfirmDialog";
import AddCustomConnectorDialog from "components/sections/connectors/AddCustomConnectorDialog";
import { axiosInstance } from "services/axios/client";

type Category = ConnectorCardData["category"];
const categories = Object.keys(categoryLabel) as Category[];
const isCategory = (v: string | undefined): v is Category => categories.some((c) => c === v);

const ConnectorsPage = (): JSX.Element => {
  const { category } = useParams<{ category?: string }>();
  const nav = useNavigate();
  const { enqueueSnackbar } = useSnackbar();
  const [status, setStatus] = useState<"all" | "connected" | "available">(
    category === "connected" ? "connected" : "all",
  );
  const [seenCategory, setSeenCategory] = useState(category);
  if (category !== seenCategory) {
    setSeenCategory(category);
    setStatus(category === "connected" ? "connected" : "all");
  }
  const [query, setQuery] = useState("");
  const [pickedId, setOpenId] = useState<string | null>(null);
  const [customOpen, setCustomOpen] = useState(false);
  const [confirm, setConfirm] = useState<ConfirmMode | null>(null);

  // /connectors/<id> (links from search and banners) opens that connector's drawer.
  const routeId = category === undefined || isCategory(category) || category === "connected" ? null : category;
  const openId = pickedId ?? routeId;

  const { data, isLoading, mutate } = useSWR<{ items: ConnectorCardData[] }>("/connectors");
  const { data: detail, mutate: mutateDetail } = useSWR<ConnectorDetail>(
    openId === null ? null : `/connectors/${openId}`,
  );

  const filter: Category | null = isCategory(category) ? category : null;

  const items = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (data?.items ?? []).filter(
      (c) =>
        (filter === null || c.category === filter) &&
        (status === "all" || (status === "connected" ? c.status === "connected" : c.status !== "connected")) &&
        (q === "" || `${c.name} ${c.desc}`.toLowerCase().includes(q)),
    );
  }, [data, filter, status, query]);

  const refresh = async (): Promise<void> => {
    await Promise.all([mutate(), mutateDetail()]);
  };

  const setPolicy = async (tool: string, policy: ToolPolicy): Promise<void> => {
    if (openId === null) return;
    try {
      await axiosInstance.patch(`/connectors/${openId}/tools/${tool}`, { policy });
      await refresh();
      enqueueSnackbar("Permission updated", { variant: "success" });
    } catch (e: unknown) {
      enqueueSnackbar(e instanceof Error ? e.message : "Could not update permission", { variant: "error" });
    }
  };

  const doConfirm = async (mode: ConfirmMode): Promise<void> => {
    if (openId === null) return;
    await axiosInstance.post(`/connectors/${openId}:${mode}`);
    await refresh();
    if (mode === "disconnect") {
      setOpenId(null);
      enqueueSnackbar("Disconnected", { variant: "success" });
    }
  };

  const goCategory = (c: string | null): void => {
    void nav(c === null ? "/connectors" : `/connectors/${c}`);
  };

  return (
    <Box sx={{ px: { xs: 2.5, md: 5 }, py: { xs: 3, md: 4 }, maxWidth: 1280, mx: "auto" }}>
      <PageHeader
        title="Connectors"
        description="Let Utinix AI read from your organisation’s systems – always with your own permissions."
        actions={
          <Button
            variant="contained"
            startIcon={<Icon icon="material-symbols:add-rounded" width={18} />}
            onClick={() => { setCustomOpen(true); }}
          >
            Add custom connector
          </Button>
        }
      />

      <Alert
        severity="info"
        icon={<Icon icon="material-symbols:shield-outline-rounded" width={20} />}
        sx={{ mb: 2.5, borderRadius: 2 }}
      >
        Your administrator decides which connectors are available and whether write actions are allowed.
        Every tool call is logged.
      </Alert>

      <TextField
        size="small"
        placeholder="Search connectors"
        value={query}
        onChange={(e) => { setQuery(e.target.value); }}
        slotProps={{
          htmlInput: { "aria-label": "Search connectors" },
          input: {
            startAdornment: (
              <InputAdornment position="start">
                <Icon icon="material-symbols:search-rounded" width={18} />
              </InputAdornment>
            ),
          },
        }}
        sx={{ width: { xs: "100%", sm: 420 }, mb: 2 }}
      />

      <Stack direction="row" sx={{ mb: 3, flexWrap: "wrap", gap: 1 }}>
        <Chip label="All" variant={filter === null ? "filled" : "outlined"} color={filter === null ? "primary" : "default"} onClick={() => { goCategory(null); }} />
        {categories.map((c) => (
          <Chip
            key={c}
            label={categoryLabel[c]}
            variant={filter === c ? "filled" : "outlined"}
            color={filter === c ? "primary" : "default"}
            onClick={() => { goCategory(c); }}
          />
        ))}
        <Box sx={{ flex: 1 }} />
        <Chip label="All statuses" variant={status === "all" ? "filled" : "outlined"} onClick={() => { setStatus("all"); }} />
        <Chip label="Connected" variant={status === "connected" ? "filled" : "outlined"} onClick={() => { setStatus("connected"); }} />
        <Chip label="Available" variant={status === "available" ? "filled" : "outlined"} onClick={() => { setStatus("available"); }} />
      </Stack>

      <Box
        sx={{
          display: "grid",
          gap: 2,
          gridTemplateColumns: { xs: "1fr", sm: "repeat(2, 1fr)", md: "repeat(3, 1fr)" },
        }}
      >
        {isLoading && Array.from({ length: 6 }).map((_, i) => (
          <Skeleton key={i} variant="rounded" height={160} />
        ))}
        {!isLoading && items.map((c) => <ConnectorCard key={c.id} connector={c} onOpen={setOpenId} />)}
      </Box>
      {!isLoading && items.length === 0 && (
        <Typography sx={{ color: "text.secondary", textAlign: "center", py: 6 }}>No connectors match.</Typography>
      )}

      <ConnectorDetailDrawer
        detail={detail ?? null}
        onClose={() => {
          setOpenId(null);
          if (routeId !== null) goCategory(null);
        }}
        onSetPolicy={(tool, policy) => void setPolicy(tool, policy)}
        onConnect={() => { setConfirm("connect"); }}
        onDisconnect={() => { setConfirm("disconnect"); }}
        onReconnect={() => { setConfirm("connect"); }}
      />

      <ConnectorConfirmDialog
        mode={confirm}
        name={detail?.name ?? ""}
        capabilities={(detail?.tools ?? []).filter((t) => t.policy !== "blockedByAdmin").map((t) => t.desc)}
        onClose={() => { setConfirm(null); }}
        onConfirm={doConfirm}
      />

      <AddCustomConnectorDialog
        open={customOpen}
        onClose={() => { setCustomOpen(false); }}
        onCreate={async (values) => {
          await axiosInstance.post("/connectors", values);
          await mutate();
          enqueueSnackbar("Custom connector added", { variant: "success" });
          goCategory("custom-mcp");
        }}
      />
    </Box>
  );
};

export default ConnectorsPage;
