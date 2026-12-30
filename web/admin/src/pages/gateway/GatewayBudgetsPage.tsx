// AI gateway › Budgets (/gateway/budgets): department chargeback with alerts and hard limits.
// Data: gateway.listBudgets, gateway.updateBudget, gateway.increaseBudget, gateway.createBudget.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import LinearProgress from "@mui/material/LinearProgress";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/gateway";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { canWrite } from "../../config/capabilities";
import type { BudgetRow, BudgetsView } from "../../api/types/gateway";
import { Columns, Icon, Loadable, Modal, PageHeader, PersonAvatar, RowTable, Section, SettingSwitch, StatGrid, Text } from "../../components";

const inr = (n: number) => `₹ ${n.toLocaleString("en-IN")}`;
const UNTIL = ["End of this week", "End of this month", "End of next month"];

function Increase({ b, onClose }: { b: BudgetRow; onClose: () => void }) {
  const send = useApiSend(api.increaseBudget);
  const [amount, setAmount] = useState("50000");
  const [until, setUntil] = useState(UNTIL[0] ?? "");
  const [reason, setReason] = useState("Month-end billing load");
  return (
    <Modal open onClose={onClose} title={`Temporary increase – ${b.department}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send({ amount: Number(amount), until, reason }, { params: { budgetId: b.id }, done: (r) => r.message, then: onClose }); }}>Approve increase</Button></>}>
      <Text muted>Raise the budget for a short period without changing the monthly figure.</Text>
      <Columns cols={2}>
        <TextField label="Extra amount (₹)" type="number" value={amount} onChange={(e) => { setAmount(e.target.value); }} />
        <TextField select label="Until" value={until} onChange={(e) => { setUntil(e.target.value); }}>{UNTIL.map((u) => <MenuItem key={u} value={u}>{u}</MenuItem>)}</TextField>
      </Columns>
      <TextField label="Reason" value={reason} onChange={(e) => { setReason(e.target.value); }} />
    </Modal>
  );
}

function AddBudget({ view, onClose }: { view: BudgetsView; onClose: () => void }) {
  const send = useApiSend(api.createBudget);
  const [department, setDepartment] = useState(view.departments[0] ?? "");
  const [ownerId, setOwner] = useState(view.owners[0]?.id ?? "");
  const [monthly, setMonthly] = useState("100000");
  const [alertAt, setAlert] = useState("80");
  return (
    <Modal open onClose={onClose} title="Add budget" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!department} loading={send.pending} onClick={() => { send.send({ department, ownerId, monthly: Number(monthly), alertAt: Number(alertAt) }, { done: (r) => r.message, then: onClose }); }}>Add budget</Button></>}>
      {view.departments.length ? null : <Text muted>Every department already has a budget.</Text>}
      <Columns cols={2}>
        <TextField select label="Department" value={department} onChange={(e) => { setDepartment(e.target.value); }}>{view.departments.map((d) => <MenuItem key={d} value={d}>{d}</MenuItem>)}</TextField>
        <TextField select label="Owner" value={ownerId} onChange={(e) => { setOwner(e.target.value); }}>{view.owners.map((o) => <MenuItem key={o.id} value={o.id}>{o.name}</MenuItem>)}</TextField>
        <TextField label="Monthly budget (₹)" type="number" value={monthly} onChange={(e) => { setMonthly(e.target.value); }} />
        <TextField label="Alert at (%)" type="number" value={alertAt} onChange={(e) => { setAlert(e.target.value); }} />
      </Columns>
    </Modal>
  );
}

export default function GatewayBudgetsPage() {
  const q = useApiQuery(api.listBudgets);
  const [inc, setInc] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  return (
    <Section>
      <PageHeader
        title="Budgets"
        subtitle="Department chargeback instead of credit cards. Owners get alerts before a budget runs out."
        actions={canWrite(api.createBudget) ? <Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setAdding(true); }}>Add budget</Button> : null}
      />
      <Loadable query={q}>
        {(d) => {
          const b = d.items.find((x) => x.id === inc);
          return (
            <>
              <StatGrid stats={d.stats} />
              <RowTable
                rows={d.items}
                columns={[
                  { label: "Department", width: "16%", render: (x) => <Box><b style={{ fontSize: 13 }}>{x.department}</b>{x.extra ? <Box sx={{ fontSize: 12, color: "text.secondary" }}>{x.extra}</Box> : null}</Box> },
                  { label: "Owner", width: "17%", render: (x) => (x.owner ? <Box sx={{ display: "flex", gap: 1, alignItems: "center", fontSize: 13 }}><PersonAvatar name={x.owner} size={24} />{x.owner}</Box> : <Text muted>Not set</Text>) },
                  { label: "Monthly budget", width: "13%", align: "right", render: (x) => (x.monthly === null ? "Not set" : inr(x.monthly)) },
                  { label: "Used", width: "22%", render: (x) => x.monthly === null ? <Text muted>No budget set</Text> : <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><LinearProgress variant="determinate" value={x.usedPct} color={x.alertAt !== null && x.usedPct >= x.alertAt ? "error" : "primary"} sx={{ flex: 1, height: 6, borderRadius: 3 }} aria-label={`${x.department} used`} /><Box component="span" sx={{ fontSize: 12 }}>{x.usedPct}%</Box></Box> },
                  { label: "Alert at", width: "8%", align: "right", render: (x) => (x.alertAt === null ? "—" : `${String(x.alertAt)}%`) },
                  { label: "Hard limit", width: "10%", align: "right", render: (x) => <SettingSwitch ep={api.updateBudget} params={{ budgetId: x.id }} field="hardLimit" label={`Hard limit for ${x.department}`} value={x.hardLimit} /> },
                  { label: "", width: "14%", align: "right", render: (x) => (canWrite(api.increaseBudget) ? <Button size="small" variant="outlined" onClick={() => { setInc(x.id); }}>Temporary increase</Button> : null) },
                ]}
              />
              <Text muted>{d.note ?? "Cost is worked out from GPU time on your own servers, so it shows real usage rather than a vendor bill."}</Text>
              {b ? <Increase b={b} onClose={() => { setInc(null); }} /> : null}
              {adding ? <AddBudget view={d} onClose={() => { setAdding(false); }} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
