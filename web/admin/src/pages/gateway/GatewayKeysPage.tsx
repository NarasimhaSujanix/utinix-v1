// AI gateway › Apps & keys (/gateway/keys): one key per app. A row opens the key (profile, expiry,
// rotate, revoke); a new or rotated key is shown once. Below, a live "how an app calls Utinix" box.
// Data: gateway.listKeys, gateway.getKey, gateway.createKey, gateway.updateKey, gateway.rotateKey,
// gateway.revokeKey, gateway.tryApi.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import { useState } from "react";
import * as api from "../../api/endpoints/gateway";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { canWrite, gatewayMock } from "../../config/capabilities";
import type { ApiTryResult, KeyRow, KeySecret, KeysView } from "../../api/types/gateway";
import {
  Callout, CodeBlock, Columns, ConfirmDialog, Field, Icon, IconBox, KeyValues, Loadable, Modal, NavLink, PageHeader, Panel, RowTable, Section, SettingSelect, SidePanel, StatusChip, Text, useNotify,
} from "../../components";
import { apiSnippet, type ApiBoxMode, type ApiLang } from "./apiExample";

function SecretShown({ s, onClose }: { s: KeySecret; onClose: () => void }) {
  const notify = useNotify();
  return (
    <Modal open onClose={onClose} title={`Key for ${s.key.app}`} footer={<Button variant="contained" onClick={onClose}>Done</Button>}>
      <Text muted>{s.note}</Text>
      <Box sx={{ display: "flex", gap: 1 }}>
        <TextField fullWidth value={s.secret} slotProps={{ htmlInput: { readOnly: true, "aria-label": "New key", style: { fontFamily: "ui-monospace, monospace" } } }} />
        <Button startIcon={<Icon name="copy" fontSize="small" />} onClick={() => { void navigator.clipboard.writeText(s.secret).then(() => { notify("Copied"); }); }}>Copy</Button>
      </Box>
      <Callout>Store it in your own secrets vault. The gateway keeps only a hash.</Callout>
    </Modal>
  );
}

function KeyPanel({ k, view, onClose }: { k: KeyRow; view: KeysView; onClose: () => void }) {
  const q = useApiQuery(api.getKey, { keyId: k.id });
  const rotate = useApiSend(api.rotateKey);
  const revoke = useApiSend(api.revokeKey);
  const [secret, setSecret] = useState<KeySecret | null>(null);
  const [revoking, setRevoking] = useState(false);
  const p = { ep: api.updateKey, params: { keyId: k.id } };
  const active = k.status === "Active";
  return (
    <SidePanel
      open
      onClose={onClose}
      title={k.app}
      sub={`App key ${k.key}`}
      icon={<IconBox icon="key" />}
      footer={active && canWrite(api.rotateKey) ? <><Button color="error" variant="outlined" onClick={() => { setRevoking(true); }}>Revoke</Button><Box sx={{ flex: 1 }} /><Button loading={rotate.pending} onClick={() => { rotate.send({}, { params: { keyId: k.id }, then: setSecret }); }}>Rotate</Button></> : null}
    >
      <Loadable query={q}>
        {(d) => (
          <>
            <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><StatusChip label={k.status} /><Text muted>Last used {k.lastUsed}</Text></Box>
            <KeyValues items={[{ label: "Routes", value: k.routes }, { label: "Rate limit", value: k.rateLimit }, { label: "Charged to", value: k.chargedTo }, { label: "Created by", value: d.createdBy }, { label: "Requests (24 h)", value: d.requests24h.toLocaleString("en-IN") }]} />
            {active && gatewayMock ? (
              <>
                <Field label="Guardrail profile"><SettingSelect {...p} field="profile" label="Guardrail profile" value={k.profile} options={view.profiles} /></Field>
                <Field label="Expires"><SettingSelect {...p} field="expires" label="Expires" value={k.expires} options={view.expiries} /></Field>
              </>
            ) : null}
            {gatewayMock ? <Callout>The full key is shown only once, when it is created. It is stored in your own secrets vault.</Callout> : null}
          </>
        )}
      </Loadable>
      <ConfirmDialog open={revoking} title="Revoke key?" text={`${k.app} will stop working immediately.`} confirm="Revoke" pending={revoke.pending} onClose={() => { setRevoking(false); }} onConfirm={() => { revoke.send({}, { params: { keyId: k.id }, done: (r) => r.message, then: () => { setRevoking(false); } }); }} />
      {secret ? <SecretShown s={secret} onClose={() => { setSecret(null); }} /> : null}
    </SidePanel>
  );
}

function NewKey({ view, onClose }: { view: KeysView; onClose: () => void }) {
  const send = useApiSend(api.createKey);
  const [app, setApp] = useState("");
  const [routes, setRoutes] = useState<string[]>(view.routes.slice(0, 1));
  const [rate, setRate] = useState("60");
  const [chargeTo, setChargeTo] = useState(view.departments[0] ?? "");
  const [secret, setSecret] = useState<KeySecret | null>(null);
  if (secret) return <SecretShown s={secret} onClose={onClose} />;
  return (
    <Modal open onClose={onClose} title="Create API key" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!app.trim() || !routes.length} loading={send.pending} onClick={() => { send.send({ app, routes, ratePerMinute: Number(rate), chargeTo }, { then: setSecret }); }}>Create key</Button></>}>
      <TextField label="App name" placeholder="e.g. Consumer app backend" value={app} onChange={(e) => { setApp(e.target.value); }} />
      <Field label="Routes">
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
          {view.routes.slice(0, 6).map((r) => <FormControlLabel key={r} label={r} control={<Checkbox size="small" checked={routes.includes(r)} onChange={(e) => { setRoutes(e.target.checked ? [...routes, r] : routes.filter((x) => x !== r)); }} />} />)}
        </Box>
      </Field>
      <Columns cols={2}>
        <TextField label="Rate limit (per minute)" type="number" value={rate} onChange={(e) => { setRate(e.target.value); }} />
        <TextField select label="Charge to" value={chargeTo} onChange={(e) => { setChargeTo(e.target.value); }}>{view.departments.map((d) => <MenuItem key={d} value={d}>{d}</MenuItem>)}</TextField>
      </Columns>
    </Modal>
  );
}

const MODES: [ApiBoxMode, string][] = [["model", "Ask a model"], ["assistant", "Ask an assistant"], ["embed", "Embed a chat box"]];
const LANGS: [ApiLang, string][] = [["curl", "cURL"], ["python", "Python"], ["js", "JavaScript"], ["java", "Java"]];

function ApiBox({ view }: { view: KeysView }) {
  const live = view.items.filter((k) => k.status === "Active");
  const notify = useNotify();
  const send = useApiSend(api.tryApi);
  const [keyId, setKeyId] = useState(live.find((k) => k.app.includes("Billing"))?.id ?? live[0]?.id ?? "");
  const [mode, setMode] = useState<ApiBoxMode>("model");
  const [lang, setLang] = useState<ApiLang>("curl");
  const [out, setOut] = useState<ApiTryResult | "embed" | null>(null);
  const k = live.find((x) => x.id === keyId) ?? live[0];
  const sn = apiSnippet(mode, lang);
  return (
    <Panel outlined>
      <Box sx={{ display: "flex", gap: 1.5, alignItems: "center", flexWrap: "wrap" }}>
        <IconBox icon="code" />
        <Box sx={{ flex: 1, minWidth: 220 }}><b>How an app calls Utinix</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>Any existing system can use Utinix over HTTPS inside your network. Same guardrails, logging and budgets as the workspace.</Box></Box>
        <TextField select size="small" label="Calling as" value={k?.id ?? ""} onChange={(e) => { setKeyId(e.target.value); setOut(null); }} sx={{ minWidth: 200 }}>{live.map((x) => <MenuItem key={x.id} value={x.id}>{x.app}</MenuItem>)}</TextField>
      </Box>
      <Box sx={{ display: "flex", gap: 1, flexWrap: "wrap" }}>
        <ToggleButtonGroup size="small" exclusive value={mode} onChange={(_, v: ApiBoxMode | null) => { if (v) { setMode(v); setOut(null); } }} aria-label="What to call">{MODES.map(([v, l]) => <ToggleButton key={v} value={v}>{l}</ToggleButton>)}</ToggleButtonGroup>
        <Box sx={{ flex: 1 }} />
        {mode !== "embed" ? <ToggleButtonGroup size="small" exclusive value={lang} onChange={(_, v: ApiLang | null) => { if (v) setLang(v); }} aria-label="Language">{LANGS.map(([v, l]) => <ToggleButton key={v} value={v}>{l}</ToggleButton>)}</ToggleButtonGroup> : null}
      </Box>
      <Box>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1, px: 1.5, py: 0.75, bgcolor: "action.selected", borderRadius: "12px 12px 0 0", fontSize: 12 }}>
          <span>{sn.lang}</span><Box sx={{ flex: 1 }} />
          <Button size="small" startIcon={<Icon name="copy" sx={{ fontSize: 14 }} />} onClick={() => { void navigator.clipboard.writeText(sn.code).then(() => { notify("Copied"); }); }}>Copy</Button>
          <Button size="small" variant="contained" startIcon={<Icon name="play" sx={{ fontSize: 14 }} />} loading={send.pending} onClick={() => { if (mode === "embed") setOut("embed"); else if (k) send.send({ mode, keyId: k.id }, { then: setOut }); }}>{mode === "embed" ? "Preview" : "Send request"}</Button>
        </Box>
        <CodeBlock>{sn.code}</CodeBlock>
      </Box>
      {out === "embed" ? (
        <Box sx={{ display: "flex", gap: 2, p: 2, borderRadius: 3, bgcolor: "action.hover", flexWrap: "wrap" }}>
          <Box sx={{ flex: 1, minWidth: 200 }}><Text muted>Officer portal · Consumer CN-⟨token⟩</Text>{[100, 70, 50].map((w) => <Box key={w} sx={{ height: 10, width: `${String(w)}%`, bgcolor: "divider", borderRadius: 1, mt: 1 }} />)}</Box>
          <Panel outlined>
            <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><Icon name="sparkle" fontSize="small" /><b style={{ flex: 1, fontSize: 13 }}>Bill Explainer</b><Text muted>Utinix</Text></Box>
            <Box sx={{ alignSelf: "flex-end", px: 1.25, py: 0.75, borderRadius: 2, bgcolor: "primary.main", color: "primary.contrastText", fontSize: 13 }}>Why is the October bill so high?</Box>
            <Box sx={{ px: 1.25, py: 0.75, borderRadius: 2, bgcolor: "action.hover", fontSize: 13, maxWidth: 300 }}>The October bill used an estimated reading because the meter was faulty. It will be revised on actual readings (Supply Code 5.7).</Box>
            <Text muted>Source: Supply Code 2026, p. 41</Text>
          </Panel>
        </Box>
      ) : out ? (
        <Box>
          <Box sx={{ display: "flex", alignItems: "center", gap: 1, px: 1.5, py: 0.75, bgcolor: "action.selected", borderRadius: "12px 12px 0 0", fontSize: 12 }}><span>Response</span><Box sx={{ flex: 1 }} /><StatusChip label={out.status} tone="ok" /><span>{out.took}</span></Box>
          <CodeBlock>{out.body}</CodeBlock>
        </Box>
      ) : null}
      <Columns cols={3}>
        {[
          ["key", "One key per app", k ? `“${k.app}” may use: ${k.routes} · ${k.rateLimit} · charged to ${k.chargedTo}.` : ""],
          ["user", "Acts for the officer", "Send Utinix-On-Behalf-Of with the user’s sign-in token and answers only use what that officer may see."],
          ["shield", "Same rules everywhere", "Personal data masked, guardrails on input and output, every call in the request log."],
        ].map(([icon = "", t, n]) => (
          <Box key={icon} sx={{ display: "flex", gap: 1.25, alignItems: "flex-start", fontSize: 13 }}><Icon name={icon} fontSize="small" /><Box><b>{t}</b><Box sx={{ fontSize: 12, color: "text.secondary" }}>{n}{icon === "shield" ? <> <NavLink to="/gateway/requests">Open the log</NavLink></> : null}</Box></Box></Box>
        ))}
      </Columns>
    </Panel>
  );
}

export default function GatewayKeysPage() {
  const q = useApiQuery(api.listKeys);
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  return (
    <Section>
      <PageHeader
        title="Apps & keys"
        subtitle="Each app gets its own key with the routes, limits and budget it needs. Keys are held by IT, never by vendors."
        actions={canWrite(api.createKey) ? <Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setAdding(true); }}>Create key</Button> : null}
      />
      <Loadable query={q}>
        {(d) => {
          const k = d.items.find((x) => x.id === open);
          return (
            <>
              {d.note ? <Callout>{d.note}</Callout> : null}
              <RowTable
                rows={d.items}
                onRowClick={(x) => { setOpen(x.id); }}
                rowLabel={(x) => `Open the key for ${x.app}`}
                columns={[
                  { label: "App", width: "22%", render: (x) => <b style={{ fontSize: 13 }}>{x.app}</b> },
                  { label: "Key", width: "14%", render: (x) => <code style={{ fontSize: 13 }}>{x.key}</code> },
                  { label: "Routes", width: "20%", render: (x) => <Text>{x.routes}</Text> },
                  { label: "Rate limit", width: "10%", render: (x) => x.rateLimit },
                  { label: "Charged to", width: "14%", render: (x) => x.chargedTo },
                  { label: "Last used", width: "10%", render: (x) => <Text>{x.lastUsed}</Text> },
                  { label: "Status", width: "10%", render: (x) => <StatusChip label={x.status} /> },
                ]}
              />
              {gatewayMock ? <ApiBox view={d} /> : null}
              {k ? <KeyPanel key={k.id} k={k} view={d} onClose={() => { setOpen(null); }} /> : null}
              {adding ? <NewKey view={d} onClose={() => { setAdding(false); }} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
