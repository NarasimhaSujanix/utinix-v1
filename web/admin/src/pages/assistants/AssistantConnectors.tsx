// One assistant › Connectors (/assistant/:id/tools): the connectors given to this assistant and which
// of their tools it may use. Everyone who can use the assistant can use these tools inside it, each
// call running as the person asking. Giving and changing uses the same dialog as everywhere else.
// Data: connectors.listGrants, connectors.setGrant, connectors.removeGrant, connectors.getGiveOptions.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useState } from "react";
import * as api from "../../api/endpoints/connectors";
import { useApiQuery } from "../../api/hooks";
import { Callout, Heading, Icon, Loadable, Panel, NavButton, NavLink, Text } from "../../components";
import { ConnBox, GiveDialog, GrantChips, RemoveGrant } from "../integrations/connectorParts";

export function AssistantConnectors({ id, name, groups }: { id: string; name: string; groups: number }) {
  const to = `assistant:${id}`;
  const q = useApiQuery(api.listGrants, undefined, { to });
  const [giving, setGiving] = useState<{ connectorId?: string; title: string; ok?: string } | null>(null);
  return (
    <>
      <Text muted>
        Everyone who can use {name} (<NavLink to={`/assistant/${id}/rollout`}>{groups} {groups === 1 ? "group" : "groups"} in its rollout audience</NavLink>) can use these tools inside it, each with their own access. Nothing for them to set up.
      </Text>
      <Loadable query={q}>
        {(v) => (
          <>
            <Heading aside={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setGiving({ title: `Add a connector to ${name}`, ok: "Add" }); }}>Add a connector</Button>}>Connectors ({v.items.length})</Heading>
            {v.items.length === 0 ? <Panel outlined><Text muted>No connectors. The assistant only answers from its knowledge.</Text></Panel> : null}
            {v.items.map((g) => {
              const writes = g.tools.filter((t) => t.on && t.kind !== "read");
              return (
                <Panel key={g.connector.id} outlined>
                  <Box sx={{ display: "flex", gap: 1.5, alignItems: "flex-start" }}>
                    <ConnBox short={g.connector.short} />
                    <Box sx={{ flex: 1, minWidth: 0 }}>
                      <Box><NavLink to={`/integrations/c/${g.connector.id}`}><b>{g.connector.name}</b></NavLink></Box>
                      <Box sx={{ fontSize: 12, color: "text.secondary" }}>{g.connector.identityLabel}</Box>
                    </Box>
                    <Box sx={{ display: "flex", gap: 0.5, alignItems: "center" }}>
                      <Button size="small" variant="outlined" onClick={() => { setGiving({ connectorId: g.connector.id, title: `Change ${g.connector.name} for ${name}`, ok: "Save" }); }}>Change tools</Button>
                      <RemoveGrant to={to} connectorId={g.connector.id} connector={g.connector.name} label={name} people={false} />
                    </Box>
                  </Box>
                  <Box sx={{ mt: 1 }}><GrantChips g={g} /></Box>
                  {writes.length ? <Box sx={{ mt: 1, fontSize: 12, color: "text.secondary" }}>{writes.map((t) => `${t.name}: ${t.kind === "risky" ? "always asks first" : "the person confirms before it runs"}`).join(" · ")}</Box> : null}
                </Panel>
              );
            })}
          </>
        )}
      </Loadable>
      <Callout>Tools are switched on or off for everyone on each <NavLink to="/integrations/installed">connector’s page</NavLink>. Writes show the person a confirmation card before anything changes.</Callout>
      <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
        <NavButton to="/integrations/approvals" label="Writes waiting for approval" icon="clock" />
      </Box>
      {giving ? <GiveDialog to={to} {...giving} onClose={() => { setGiving(null); }} /> : null}
    </>
  );
}
