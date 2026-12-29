// Shared bits for connectors (prototype p18.js): the kind chip, the granted-tools chips, the one
// "Give a connector" dialog used from every page, the remove button and the connect-and-discover flow.
// Data: connectors.getGiveOptions, connectors.setGrant, connectors.removeGrant, connectors.connect, connectors.setToolsOn.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import ListSubheader from "@mui/material/ListSubheader";
import MenuItem from "@mui/material/MenuItem";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import TextField from "@mui/material/TextField";
import Alert from "@mui/material/Alert";
import { useState } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/connectors";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { ConnectorIdentity, GrantRow, GrantTarget, NewToolsRule, Tool, ToolKind } from "../../api/types/connectors";
import { Callout, CheckRow, ConfirmDialog, Icon, Label, Loadable, Modal, StatusChip, Text } from "../../components";

const KIND_LABEL: Record<ToolKind, string> = { read: "Read", write: "Write", risky: "Risky" };

export function KindChip({ kind }: { kind: ToolKind }) {
  return <StatusChip label={KIND_LABEL[kind]} tone={kind === "risky" ? "err" : kind === "write" ? "warn" : "mut"} />;
}

export function ConnBox({ short, size = 30 }: { short: string; size?: number }) {
  return <Box aria-hidden sx={{ width: size, height: size, flex: "none", borderRadius: 1.5, bgcolor: "action.selected", display: "grid", placeItems: "center", fontSize: size * 0.36, fontWeight: 700 }}>{short.slice(0, 3)}</Box>;
}

/** "All tools (3)", or one chip per selected tool, and how many IT has since switched off. */
export function GrantChips({ g }: { g: GrantRow }) {
  if (g.all) return <StatusChip label={`All tools (${String(g.tools.filter((t) => t.on).length)})`} tone="ok" />;
  return (
    <Box sx={{ display: "flex", gap: 0.5, flexWrap: "wrap", alignItems: "center" }}>
      {g.tools.filter((t) => t.on).map((t) => <StatusChip key={t.id} label={t.name} tone={t.kind === "write" ? "warn" : t.kind === "risky" ? "err" : "mut"} />)}
      {g.offCount ? <Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{g.offCount} switched off by IT</Box> : null}
    </Box>
  );
}

export interface GiveProps {
  /** Fixed connector, or let the person pick one. */
  connectorId?: string;
  /** Fixed target, or let the person pick an assistant or people. */
  to?: GrantTarget;
  /** Which kind of target the picker starts on. */
  kind?: "assistant" | "people";
  title: string;
  ok?: string;
  onClose: () => void;
}

/** The one dialog for giving a connector, used from the connector page, assistants, agents, groups and people. */
export function GiveDialog({ connectorId, to: fixedTo, kind = "assistant", title, ok = "Give", onClose }: GiveProps) {
  const [cid, setCid] = useState(connectorId ?? "");
  const [k, setK] = useState(kind);
  const [asst, setAsst] = useState("");
  const [ppl, setPpl] = useState("all");
  const to = fixedTo ?? (k === "assistant" ? asst : ppl);
  const q = useApiQuery(api.getGiveOptions, undefined, { ...(cid ? { connectorId: cid } : {}), ...(to ? { to } : {}) }, { keepPrevious: true });
  const send = useApiSend(api.setGrant);
  const [mode, setMode] = useState<"all" | "sel" | null>(null);
  const [picked, setPicked] = useState<Record<string, boolean>>({});
  const d = q.data;
  const chosenC = cid || d?.connectors[0]?.id || "";
  const chosenTo = to || (k === "assistant" ? d?.assistants[0]?.to : "all") || "";
  const sel = (mode ?? (d?.existing && !d.existing.all ? "sel" : "all")) === "sel";
  const isOn = (t: { id: string; given: boolean }) => picked[t.id] ?? t.given;
  const give = () => {
    const ids = (d?.tools ?? []).filter((t) => t.on && isOn(t)).map((t) => t.id);
    send.send({ to: chosenTo, connectorId: chosenC, tools: sel ? ids : "all" }, { done: (r) => r.message, then: onClose });
  };
  return (
    <Modal open wide onClose={onClose} title={title} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} disabled={!d || (sel && !(d.tools.some((t) => t.on && isOn(t))))} onClick={give}>{ok}</Button></>}>
      <Loadable query={q}>
        {(o) => (
          <>
            {connectorId ? null : (
              <TextField select label="Connector" value={chosenC} onChange={(e) => { setCid(e.target.value); setPicked({}); setMode(null); }}>
                {o.connectors.map((c) => <MenuItem key={c.id} value={c.id}>{c.name}</MenuItem>)}
              </TextField>
            )}
            {fixedTo ? null : (
              <Box>
                <Label>Give it to</Label>
                <RadioGroup row value={k} onChange={(e) => { setK(e.target.value as "assistant" | "people"); setPicked({}); setMode(null); }}>
                  <FormControlLabel value="assistant" control={<Radio size="small" />} label="An assistant" />
                  <FormControlLabel value="people" control={<Radio size="small" />} label="People, for their own chats" />
                </RadioGroup>
                {k === "assistant" ? (
                  <TextField select fullWidth label="Assistant" value={chosenTo} onChange={(e) => { setAsst(e.target.value); setPicked({}); setMode(null); }}>
                    {o.assistants.map((a) => <MenuItem key={a.to} value={a.to}>{a.label}</MenuItem>)}
                  </TextField>
                ) : (
                  <TextField select fullWidth label="People" value={ppl} onChange={(e) => { setPpl(e.target.value); setPicked({}); setMode(null); }}>
                    {o.people.flatMap((g) => [<ListSubheader key={`h-${g.group}`}>{g.group}</ListSubheader>, ...g.options.map((p) => <MenuItem key={p.to} value={p.to}>{p.label}</MenuItem>)])}
                  </TextField>
                )}
              </Box>
            )}
            <Box>
              <Label>Tools</Label>
              <RadioGroup value={sel ? "sel" : "all"} onChange={(e) => { setMode(e.target.value as "all" | "sel"); }}>
                <FormControlLabel value="all" control={<Radio size="small" />} label={<>All tools <Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>including ones IT turns on later</Box></>} />
                <FormControlLabel value="sel" control={<Radio size="small" />} label="Selected tools" />
              </RadioGroup>
              <Box sx={{ pl: 3 }}>
                {o.tools.map((t) => (
                  <CheckRow key={t.id} checked={t.on && (!sel || isOn(t))} disabled={!t.on || !sel} onChange={(v) => { setPicked((p) => ({ ...p, [t.id]: v })); }} aside={<><KindChip kind={t.kind} />{t.on ? null : <Text muted>off in IT settings</Text>}</>}>
                    {t.name}
                  </CheckRow>
                ))}
              </Box>
            </Box>
            {o.existing ? <Text muted>Already given: {o.existing.all ? "all tools" : `${String(o.existing.count)} selected`}. Saving replaces it.</Text> : null}
            {o.warning && !sel ? <Alert severity="warning" icon={<Icon name="alert" fontSize="small" />}>{o.warning}</Alert> : null}
            {o.note ? <Text muted>{o.note}</Text> : null}
          </>
        )}
      </Loadable>
    </Modal>
  );
}

/** The ✕ that takes a connector away from a target, with a confirmation. */
export function RemoveGrant({ to, connectorId, connector, label, people }: { to: GrantTarget; connectorId: string; connector: string; label: string; people: boolean }) {
  const [asking, setAsking] = useState(false);
  const send = useApiSend(api.removeGrant);
  return (
    <>
      <IconButton size="small" aria-label={`Remove ${connector} from ${label}`} onClick={() => { setAsking(true); }}><Icon name="x" fontSize="small" /></IconButton>
      <ConfirmDialog
        open={asking}
        title={`Remove ${connector} from ${label}?`}
        text={people ? "Their own chats stop using its tools at once. Assistants they use are not affected." : "It stops using its tools at once."}
        confirm="Remove"
        pending={send.pending}
        onClose={() => { setAsking(false); }}
        onConfirm={() => { send.send({ to, connectorId }, { done: (r) => r.message, then: () => { setAsking(false); } }); }}
      />
    </>
  );
}

/**
 * Connect a system: its address and the account it uses, then Utinix finds its tools and sorts them.
 * The person ticks which to switch on and lands on the connector's "Who has it" tab to give it out.
 */
export function ConnectDialog({ name, category, custom = false, address: initial = "", onClose }: { name: string; category: string; custom?: boolean; address?: string; onClose: () => void }) {
  const nav = useNavigate();
  const connect = useApiSend(api.connect);
  const finish = useApiSend(api.setToolsOn);
  const [address, setAddress] = useState(initial);
  const [identity, setIdentity] = useState<ConnectorIdentity>("user");
  const [newTools, setNewTools] = useState<NewToolsRule>("review");
  const [found, setFound] = useState<{ id: string; message: string; tools: Tool[] } | null>(null);
  const [on, setOn] = useState<Record<string, boolean>>({});
  const go = () => {
    if (!found) {
      connect.send({ name, category, address, identity, newTools, custom }, { then: (r) => { setFound({ id: r.connectorId, message: r.message, tools: r.tools }); setOn(Object.fromEntries(r.tools.map((t) => [t.id, t.on]))); } });
      return;
    }
    finish.send({ on: found.tools.filter((t) => on[t.id]).map((t) => t.id) }, { params: { connectorId: found.id }, done: (r) => r.message, then: () => { onClose(); void nav(`/integrations/c/${found.id}/access`); } });
  };
  return (
    <Modal open wide onClose={onClose} title={`Add ${name}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={connect.pending || finish.pending} disabled={!found && !address.trim()} onClick={go}>{found ? "Finish" : "Connect and find tools"}</Button></>}>
      {found ? (
        <>
          <Callout>{found.message}</Callout>
          {found.tools.map((t) => (
            <CheckRow key={t.id} checked={on[t.id] ?? false} onChange={(v) => { setOn((p) => ({ ...p, [t.id]: v })); }} aside={<KindChip kind={t.kind} />}>
              {t.name}<Box sx={{ fontSize: 12, color: "text.secondary" }}>{t.does}</Box>
            </CheckRow>
          ))}
        </>
      ) : (
        <>
          <TextField label="Address (inside your network)" placeholder="https://" value={address} onChange={(e) => { setAddress(e.target.value); }} />
          <Box>
            <Label>Account it uses</Label>
            <RadioGroup value={identity} onChange={(e) => { setIdentity(e.target.value as ConnectorIdentity); }}>
              <FormControlLabel value="user" control={<Radio size="small" />} label={<Box><b>User-level</b> (recommended)<Box sx={{ fontSize: 12, color: "text.secondary" }}>Each person’s own sign-in is passed through, so the system’s own permissions apply. Nobody connects anything.</Box></Box>} />
              <FormControlLabel value="service" control={<Radio size="small" />} label={<Box><b>Service-level</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>One account from the secrets vault, for systems without single sign-on. Utinix limits every call to the person’s office and department.</Box></Box>} />
            </RadioGroup>
          </Box>
          <Box>
            <Label>Tools it adds later</Label>
            <RadioGroup value={newTools} onChange={(e) => { setNewTools(e.target.value as NewToolsRule); }}>
              <FormControlLabel value="review" control={<Radio size="small" />} label="Keep them off until IT reviews them (recommended)" />
              <FormControlLabel value="auto-read" disabled={custom} control={<Radio size="small" />} label="Turn on new read tools automatically" />
            </RadioGroup>
          </Box>
        </>
      )}
    </Modal>
  );
}
