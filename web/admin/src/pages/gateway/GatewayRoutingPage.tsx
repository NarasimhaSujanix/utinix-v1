// AI gateway › Models & routing (/gateway/routing): apps ask for a route, not a model. Edit the
// model, fallback and canary behind a route, create routes and switch routing rules.
// Data: gateway.listRoutes, gateway.updateRoute, gateway.createRoute, gateway.updateRoutingRules.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import Slider from "@mui/material/Slider";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/gateway";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { canWrite, mocksOn } from "../../config/capabilities";
import type { RouteRow, RoutesView } from "../../api/types/gateway";
import { Callout, Columns, Field, Icon, Loadable, Modal, PageHeader, Panel, RowTable, Section, SettingRow, SettingSwitch, SidePanel, Text } from "../../components";

function RoutePanel({ r, view, onClose }: { r: RouteRow; view: RoutesView; onClose: () => void }) {
  const send = useApiSend(api.updateRoute);
  const [primary, setPrimary] = useState(view.models.find((m) => m.startsWith(`${r.primary} `)) ?? r.primary);
  const [fallback, setFallback] = useState(r.fallback);
  const [canary, setCanary] = useState(r.canary);
  return (
    <SidePanel
      open
      onClose={onClose}
      title={`Route: ${r.name}`}
      sub={r.usedFor}
      footer={<><Button onClick={onClose}>Cancel</Button><Box sx={{ flex: 1 }} /><Button variant="contained" loading={send.pending} onClick={() => { send.send({ primary, fallback, canary }, { params: { routeId: r.id }, done: (x) => x.message, then: onClose }); }}>Save route</Button></>}
    >
      <TextField select label="Primary model" value={primary} onChange={(e) => { setPrimary(e.target.value); }}>{[...new Set([primary, ...view.models])].map((m) => <MenuItem key={m} value={m}>{m}</MenuItem>)}</TextField>
      <TextField select label="Fallback" value={fallback} onChange={(e) => { setFallback(e.target.value); }}>{[...new Set([r.fallback, "Swift", "Reason", "None"])].map((m) => <MenuItem key={m} value={m}>{m}</MenuItem>)}</TextField>
      <Field label={`Canary: send ${String(canary)}% to the next version`}><Slider value={canary} min={0} max={50} onChange={(_, v) => { setCanary(typeof v === "number" ? v : canary); }} aria-label="Canary share" /></Field>
      <Callout>Changing a model is a configuration change followed by a Proof re-test, not a rebuild.</Callout>
    </SidePanel>
  );
}

function NewRoute({ models, onClose }: { models: string[]; onClose: () => void }) {
  const send = useApiSend(api.createRoute);
  const names = models.map((m) => m.split(" ")[0] ?? m).slice(0, 6);
  const [name, setName] = useState("");
  const [primary, setPrimary] = useState(names[0] ?? "Reason");
  const [fallback, setFallback] = useState("None");
  return (
    <Modal open onClose={onClose} title="New route" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!name.trim()} loading={send.pending} onClick={() => { send.send({ name, primary, fallback }, { done: (x) => x.message, then: onClose }); }}>Create route</Button></>}>
      <TextField label="Route name" placeholder="e.g. legal-long" value={name} onChange={(e) => { setName(e.target.value); }} />
      <Columns cols={2}>
        <TextField select label="Primary model" value={primary} onChange={(e) => { setPrimary(e.target.value); }}>{names.map((m) => <MenuItem key={m} value={m}>{m}</MenuItem>)}</TextField>
        <TextField select label="Fallback" value={fallback} onChange={(e) => { setFallback(e.target.value); }}>{["None", ...names].map((m) => <MenuItem key={m} value={m}>{m}</MenuItem>)}</TextField>
      </Columns>
    </Modal>
  );
}

export default function GatewayRoutingPage() {
  const q = useApiQuery(api.listRoutes);
  const [open, setOpen] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const p = { ep: api.updateRoutingRules };
  return (
    <Section>
      <PageHeader
        title="Models & routing"
        subtitle="Apps ask for a route, not a model. Change the model behind a route without touching any app."
        actions={canWrite(api.createRoute) ? <Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setAdding(true); }}>New route</Button> : null}
      />
      <Loadable query={q}>
        {(d) => {
          const r = d.items.find((x) => x.id === open);
          return (
            <>
              <RowTable
                rows={d.items}
                columns={[
                  { label: "Route", width: "16%", render: (x) => <code style={{ fontSize: 13 }}>{x.name}</code> },
                  { label: "Primary model", width: "18%", render: (x) => <b style={{ fontSize: 13 }}>{x.primary}</b> },
                  ...(mocksOn ? [{ label: "Fallback", width: "18%", render: (x: RouteRow) => <Text>{x.fallback}</Text> }] : []),
                  { label: "Used for", width: "28%", render: (x) => <Text muted>{x.usedFor}{x.canary ? ` · canary ${String(x.canary)}%` : ""}</Text> },
                  { label: "Traffic", width: "10%", align: "right", render: (x) => `${String(x.traffic)}%` },
                  { label: "", width: "10%", align: "right", render: (x) => (canWrite(api.updateRoute) ? <Button size="small" variant="outlined" onClick={() => { setOpen(x.id); }}>Edit</Button> : null) },
                ]}
              />
              {d.rules ? <Panel title="Routing rules" outlined>
                <SettingRow label="Fall back to Swift when Reason queue is long" note="When p95 wait exceeds 20 s"><SettingSwitch {...p} field="fallbackOnQueue" label="Fallback" value={d.rules.fallbackOnQueue} /></SettingRow>
                <SettingRow label="Retry on server error" note="Up to 2 times, then fall back"><SettingSwitch {...p} field="retryOnError" label="Retry" value={d.rules.retryOnError} /></SettingRow>
                <SettingRow label="Route long documents to the long-context profile" note="Above 60K tokens"><SettingSwitch {...p} field="longContext" label="Long context" value={d.rules.longContext} /></SettingRow>
                <SettingRow label="Cache identical questions for 10 minutes" note="Within the same permission scope only"><SettingSwitch {...p} field="cacheIdentical" label="Cache" value={d.rules.cacheIdentical} /></SettingRow>
              </Panel> : null}
              {r ? <RoutePanel key={r.id} r={r} view={d} onClose={() => { setOpen(null); }} /> : null}
              {adding ? <NewRoute models={d.models} onClose={() => { setAdding(false); }} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
