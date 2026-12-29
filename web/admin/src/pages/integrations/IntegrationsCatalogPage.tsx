// Integrations › Catalog (/integrations/catalog): 149 connectors in 17 categories. Choosing a system
// that can search, look up, act or notify connects it and finds its tools; one that only signs in or
// exports opens the add form; an installed one goes to Connectors.
// Data: integrations.getCatalog, integrations.installConnector, connectors.connect, connectors.setToolsOn.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/integrations";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { CatalogCategory, CatalogItem } from "../../api/types/integrations";
import { FilterField, Heading, Loadable, Modal, NavButton, PageHeader, Section, StatusChip, Text } from "../../components";
import { ConnectDialog } from "./connectorParts";
import { ALL_KINDS, Initials, Kinds } from "./integrationParts";

/** Systems that can search, look up, act or notify get tools; the rest only sign in or export. */
const makesTools = (x: CatalogItem) => x.kinds.some((k) => k === "Search" || k === "Lookup" || k === "Actions" || k === "Notify");

function AddConnector({ item, category, onClose }: { item: CatalogItem; category: CatalogCategory; onClose: () => void }) {
  const send = useApiSend(api.installConnector);
  const [address, setAddress] = useState("https://");
  const [credentials, setCredentials] = useState("From secrets vault: new entry");
  const [availableTo, setAvailableTo] = useState("Admins only (testing)");
  return (
    <Modal open onClose={onClose} title={`Add ${item.name}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={address.length < 10} loading={send.pending} onClick={() => { send.send({ name: item.name, category: category.name, address, credentials, availableTo }, { done: (r) => r.message, then: onClose }); }}>Add connector</Button></>}>
      <Text muted>{category.description}</Text>
      <Kinds kinds={item.kinds} />
      <TextField label="Connection address (inside your network)" value={address} onChange={(e) => { setAddress(e.target.value); }} />
      <TextField select label="Credentials" value={credentials} onChange={(e) => { setCredentials(e.target.value); }}>{["From secrets vault: new entry", "Sign in as each user (OAuth)"].map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}</TextField>
      {item.kinds.includes("Actions") ? <FormControlLabel control={<Checkbox checked disabled />} label="Every write waits for a person to approve it" /> : null}
      <TextField select label="Available to" value={availableTo} onChange={(e) => { setAvailableTo(e.target.value); }}>{["Admins only (testing)", "Selected groups", "Everyone"].map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}</TextField>
    </Modal>
  );
}

export default function IntegrationsCatalogPage() {
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("All");
  const all = useApiQuery(api.getCatalog);
  const list = useApiQuery(api.getCatalog, undefined, { q, category }, { keepPrevious: true });
  const [adding, setAdding] = useState<{ item: CatalogItem; category: CatalogCategory } | null>(null);
  const navigate = useNavigate();
  const total = all.data?.total ?? 149;
  return (
    <Section>
      <PageHeader title="Connector catalog" subtitle={`${String(total)} connectors in ${String(all.data?.categories.length ?? 17)} categories – sign-in, files, email, chat, ITSM, HR, ERP, CRM, data, security and utility systems.`} actions={<NavButton to="/integrations/custom" label="Build a custom connector" icon="code" />} />
      <Box sx={{ display: "flex", gap: 1.5, flexWrap: "wrap" }}>
        <FilterField value={q} onChange={setQ} placeholder={`Search ${String(total)} connectors`} />
        <TextField select size="small" value={category} onChange={(e) => { setCategory(e.target.value); }} slotProps={{ htmlInput: { "aria-label": "Category" } }} sx={{ width: 260 }}>
          <MenuItem value="All">All</MenuItem>
          {(all.data?.categories ?? []).map((c) => <MenuItem key={c.name} value={c.name}>{c.name}</MenuItem>)}
        </TextField>
      </Box>
      <Box sx={{ display: "flex", gap: 1, alignItems: "center", flexWrap: "wrap" }}><Kinds kinds={ALL_KINDS} /><Text muted>what each connector can do</Text></Box>
      <Loadable query={list}>
        {(d) => (d.categories.length ? (
          <>
            {d.categories.map((c) => (
              <Box key={c.name} component="section" sx={{ display: "flex", flexDirection: "column", gap: 1.25 }}>
                <Box sx={{ display: "flex", alignItems: "baseline", gap: 2 }}><Box sx={{ flex: 1 }}><Heading>{c.name} <Box component="span" sx={{ color: "text.disabled", fontWeight: 500 }}>{c.count}</Box></Heading></Box><Box sx={{ display: { xs: "none", md: "block" } }}><Text muted>{c.description}</Text></Box></Box>
                <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))" }}>
                  {c.items.map((x) => (
                    <ButtonBase key={x.name} onClick={() => { if (x.installed) void navigate("/integrations/installed"); else setAdding({ item: x, category: c }); }} sx={{ display: "flex", flexDirection: "column", alignItems: "stretch", gap: 1, p: 1.75, textAlign: "left", border: "1px solid", borderColor: "divider", borderRadius: 3, "&:hover": { borderColor: "primary.main" } }}>
                      <Box sx={{ display: "flex", alignItems: "center" }}><Initials name={x.name} /><Box sx={{ flex: 1 }} />{x.installed ? <StatusChip label="Installed" tone="ok" /> : null}</Box>
                      <b style={{ fontSize: 13, lineHeight: 1.3 }}>{x.name}</b>
                      <Kinds kinds={x.kinds} />
                    </ButtonBase>
                  ))}
                </Box>
              </Box>
            ))}
          </>
        ) : <Text muted>No connectors match.</Text>)}
      </Loadable>
      {adding && makesTools(adding.item) ? <ConnectDialog name={adding.item.name} category={adding.category.name} onClose={() => { setAdding(null); }} /> : null}
      {adding && !makesTools(adding.item) ? <AddConnector item={adding.item} category={adding.category} onClose={() => { setAdding(null); }} /> : null}
    </Section>
  );
}
