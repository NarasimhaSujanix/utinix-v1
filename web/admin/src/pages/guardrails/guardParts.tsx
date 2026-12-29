// Shared by the Guardrails pages: the decision table and the panel that explains one request.
import Box from "@mui/material/Box";
import { useState } from "react";
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery } from "../../api/hooks";
import type { DecisionRow } from "../../api/types/guardrails";
import { Icon, IconBox, Loadable, NavButton, RowTable, SidePanel, StatusChip, Text } from "../../components";

function DecisionPanel({ requestId, onClose }: { requestId: string; onClose: () => void }) {
  const q = useApiQuery(api.getDecision, { requestId });
  return (
    <SidePanel open onClose={onClose} title={requestId} sub={q.data ? `${q.data.decision.assistant} · ${q.data.decision.time}` : ""} icon={<IconBox icon="book" tone="sec" />}>
      <Loadable query={q}>
        {({ decision: d, checks }) => (
          <>
            <Box sx={{ display: "flex", gap: 1, alignItems: "center", flexWrap: "wrap" }}><StatusChip label={d.decision} /><b>{d.check}</b><code style={{ fontSize: 12 }}>{d.rule}</code></Box>
            <Text>{d.reason}</Text>
            <Text muted>Asked from {d.askedFrom}</Text>
            <Text bold>All checks on this request</Text>
            {checks.map((c) => (
              <Box key={c.name} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
                <Box component="span" sx={{ width: 80, fontSize: 12, color: "text.secondary" }}>{c.stage}</Box>
                <Box component="span" sx={{ flex: 1 }}>{c.name}</Box>
                <StatusChip label={c.decision} />
              </Box>
            ))}
            <Box><NavButton to={`/monitoring/traces?request=${d.request}`} label="Open full trace" icon="layers" /></Box>
          </>
        )}
      </Loadable>
    </SidePanel>
  );
}

export function DecisionTable({ rows, empty }: { rows: DecisionRow[]; empty?: string }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <>
      <RowTable
        rows={rows}
        empty={empty ?? "No decisions match."}
        onRowClick={(d) => { setOpen(d.request); }}
        rowLabel={(d) => `Details for ${d.request}`}
        columns={[
          { label: "Time", width: "9%", render: (d) => <Text>{d.time}</Text> },
          { label: "Request", width: "11%", render: (d) => <code style={{ fontSize: 12 }}>{d.request}</code> },
          { label: "Assistant", width: "18%", render: (d) => d.assistant },
          { label: "Asked from", width: "15%", render: (d) => <Text muted>{d.askedFrom}</Text> },
          { label: "Check", width: "17%", render: (d) => <Text>{d.check}</Text> },
          { label: "Decision", width: "9%", render: (d) => <StatusChip label={d.decision} /> },
          { label: "Reason", width: "19%", render: (d) => <Text>{d.reason}</Text> },
          { label: "", width: "2%", align: "right", render: () => <Icon name="right" fontSize="small" /> },
        ]}
      />
      {open ? <DecisionPanel requestId={open} onClose={() => { setOpen(null); }} /> : null}
    </>
  );
}
