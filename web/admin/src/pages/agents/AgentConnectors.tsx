// One agent › Connectors card: the connectors given to the agent, what each tool does at its level
// (runs, asks the owner first, or not allowed), and the shared give dialog to add or change one.
// Data: connectors.listGrants, connectors.setGrant, connectors.removeGrant.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useState } from "react";
import * as api from "../../api/endpoints/connectors";
import { useApiQuery } from "../../api/hooks";
import { Icon, Loadable, NavLink, Panel, StatusChip, Text } from "../../components";
import { GiveDialog, RemoveGrant } from "../integrations/connectorParts";

export function AgentConnectors({ id, name, owner }: { id: string; name: string; owner: string }) {
  const to = `agent:${id}`;
  const q = useApiQuery(api.listGrants, undefined, { to });
  const [giving, setGiving] = useState<{ connectorId?: string; title: string; ok?: string } | null>(null);
  return (
    <Panel title="Connectors" outlined aside={<Button size="small" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setGiving({ title: `Add a connector to ${name}`, ok: "Add" }); }}>Add</Button>}>
      <Box sx={{ fontSize: 12, color: "text.secondary" }}>Runs with {owner}’s access. Writes stop for {owner.split(" ")[0]}’s approval unless the tool is marked for unattended runs and the agent is level 3 or 4.</Box>
      <Loadable query={q}>
        {(v) => (v.items.length ? (
          <Box sx={{ display: "flex", flexDirection: "column", gap: 1.25 }}>
            {v.items.map((g) => (
              <Box key={g.connector.id} sx={{ borderBottom: 1, borderColor: "divider", pb: 1 }}>
                <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                  <Box sx={{ flex: 1 }}><NavLink to={`/integrations/c/${g.connector.id}`}>{g.connector.name}</NavLink></Box>
                  <Button size="small" onClick={() => { setGiving({ connectorId: g.connector.id, title: `Change ${g.connector.name} for ${name}`, ok: "Save" }); }}>Change</Button>
                  <RemoveGrant to={to} connectorId={g.connector.id} connector={g.connector.name} label={name} people={false} />
                </Box>
                {g.tools.map((t) => (
                  <Box key={t.id} sx={{ display: "flex", gap: 1, alignItems: "center", fontSize: 13, py: 0.25 }}>
                    <Box sx={{ flex: 1 }}>{t.name}</Box>
                    <StatusChip label={t.rule} tone={/Blocked|Off/.test(t.rule) ? "mut" : /Asks/i.test(t.rule) ? "warn" : "ok"} />
                  </Box>
                ))}
              </Box>
            ))}
          </Box>
        ) : <Text muted>No connectors. The agent can only use its own steps.</Text>)}
      </Loadable>
      {giving ? <GiveDialog to={to} {...giving} onClose={() => { setGiving(null); }} /> : null}
    </Panel>
  );
}
