// Workflows › one run (/wfrun/:id).
// The steps on the run's path as a timeline: done, current, failed or not started. Remind,
// reassign, retry a failed step or stop the run.
// Data: workflows.getWorkflowRun, stop/remind/retryWorkflowRun, reassignWorkflowTask.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useState } from "react";
import { useParams } from "react-router";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { WfRunDetail } from "../../api/types/workflows";
import { ConfirmDialog, Crumbs, Icon, Loadable, NavLink, PageHeader, Panel, Section, Split, StatGrid, Text } from "../../components";
import { Reassign, wfStatus } from "./wfParts";

const DOT = { done: ["check", "success.main"], cur: ["clock", "warning.main"], bad: ["alert", "error.main"], todo: ["", "divider"] } as const;

function Timeline({ r }: { r: WfRunDetail }) {
  return (
    <Panel outlined>
      {r.timeline.map((s, i) => (
        <Box key={`${s.name}-${String(i)}`} sx={{ display: "flex", gap: 1.5 }}>
          <Box sx={{ display: "flex", flexDirection: "column", alignItems: "center" }}>
            <Box sx={{ width: 22, height: 22, borderRadius: "50%", border: "2px solid", borderColor: DOT[s.state][1], color: DOT[s.state][1], display: "grid", placeItems: "center", flex: "none" }}>
              {DOT[s.state][0] ? <Icon name={DOT[s.state][0]} sx={{ fontSize: 13 }} /> : null}
            </Box>
            {i < r.timeline.length - 1 ? <Box sx={{ width: 2, flex: 1, bgcolor: s.state === "done" ? "success.main" : "divider" }} /> : null}
          </Box>
          <Box sx={{ flex: 1, minWidth: 0, pb: 2, opacity: s.state === "todo" ? 0.6 : 1 }}>
            <Box sx={{ display: "flex", gap: 1, fontSize: 13 }}><b style={{ flex: 1 }}>{s.name}</b><Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{s.type}</Box></Box>
            <Box sx={{ fontSize: 12, color: s.state === "bad" ? "error.main" : "text.secondary" }}>{s.detail}{s.link ? <> · <NavLink to={s.link.to}>{s.link.label}</NavLink></> : null}</Box>
          </Box>
        </Box>
      ))}
    </Panel>
  );
}

export default function WorkflowRunPage() {
  const { id = "" } = useParams();
  const q = useApiQuery(api.getWorkflowRun, { runId: id });
  const remind = useApiSend(api.remindWorkflowRun);
  const retry = useApiSend(api.retryWorkflowRun);
  const stop = useApiSend(api.stopWorkflowRun);
  const [stopping, setStopping] = useState(false);
  const [reassign, setReassign] = useState<string | null>(null);
  const params = { runId: id };
  return (
    <Section>
      <Crumbs items={[{ label: "Workflows", to: "/workflows/overview" }, { label: "Runs", to: "/workflows/runs" }]} />
      <Loadable query={q}>
        {(r) => (
          <>
            <PageHeader
              title={`${r.workflow} · ${r.id}`}
              subtitle={`Started ${r.started} by ${r.startedBy}`}
              actions={<>
                {r.canRemind ? <Button startIcon={<Icon name="bell" fontSize="small" />} onClick={() => { remind.send({}, { params, done: (x) => x.message }); }}>Remind</Button> : null}
                {r.canRemind && r.taskId ? <Button onClick={() => { setReassign(r.taskId); }}>Reassign</Button> : null}
                {r.canRetry ? <Button variant="contained" startIcon={<Icon name="retry" fontSize="small" />} onClick={() => { retry.send({}, { params, done: (x) => x.message }); }}>Retry step</Button> : null}
                {r.canStop ? <Button color="error" variant="contained" startIcon={<Icon name="stop" fontSize="small" />} onClick={() => { setStopping(true); }}>Stop run</Button> : null}
              </>}
            />
            <NavLink to={`/workflow/${r.workflowId}/builder`}>Open workflow</NavLink>
            <StatGrid stats={r.stats} />
            <Split>
              <Timeline r={r} />
              <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
                <Panel title="Status">
                  <Box>{wfStatus(r.status)}</Box>
                  {r.note ? <Text>{r.note}</Text> : null}
                  {r.status === "Stopped by guardrail" ? <NavLink to="/guardrails/decisions">Guardrail decision</NavLink> : null}
                </Panel>
                <Panel title="Records">
                  <NavLink to="/monitoring/audit">Audit log for this run</NavLink>
                  <NavLink to="/monitoring/traces">AI traces</NavLink>
                </Panel>
              </Box>
            </Split>
          </>
        )}
      </Loadable>
      <ConfirmDialog
        open={stopping}
        title={`Stop run ${id}?`}
        text="Open tasks are cancelled and their people told. Changes already made stay made. The stop is recorded with your name."
        confirm="Stop the run"
        pending={stop.pending}
        onClose={() => { setStopping(false); }}
        onConfirm={() => { stop.send({}, { params, done: (x) => x.message, then: () => { setStopping(false); } }); }}
      />
      {reassign ? <Reassign taskId={reassign} onClose={() => { setReassign(null); }} /> : null}
    </Section>
  );
}
