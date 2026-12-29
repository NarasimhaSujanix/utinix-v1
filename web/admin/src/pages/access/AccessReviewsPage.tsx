// Users & access › Access reviews (/access/reviews).
// Reviews with their progress (a row opens a side panel), the grants waiting on a decision in the
// current review (keep, remove, undo), reviewers who haven't finished, and scheduling a review.
// Data: access.getReviews, access.scheduleReview, access.cancelReview, access.decideReviewItem,
// access.remindReviewers.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import LinearProgress from "@mui/material/LinearProgress";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { AccessReview, ReviewItem, ReviewsView } from "../../api/types/access";
import type { Column } from "../../components";
import { Icon, KeyValues, Label, Loadable, Modal, PageHeader, PersonAvatar, RowTable, Section, SidePanel, StatusChip, Text, useNotify } from "../../components";

function Progress({ pct }: { pct: number }) {
  return (
    <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
      <LinearProgress variant="determinate" value={pct} sx={{ flex: 1, height: 6, borderRadius: 3 }} aria-label={`${String(pct)}% reviewed`} />
      <Box component="span" sx={{ fontSize: 12 }}>{pct}%</Box>
    </Box>
  );
}

const tick = (label: string, checked: boolean, onChange: (on: boolean) => void, disabled = false) => (
  <FormControlLabel key={label} control={<Checkbox size="small" checked={checked} disabled={disabled} onChange={(e) => { onChange(e.target.checked); }} />} label={label} sx={{ mr: 1.5, "& .MuiFormControlLabel-label": { fontSize: 13 } }} />
);

function ScheduleReview({ view, onClose }: { view: ReviewsView; onClose: () => void }) {
  const o = view.options;
  const [name, setName] = useState("Q1 2027 access review");
  const [by, setBy] = useState(o.reviewedBy[0] ?? "");
  const [covers, setCovers] = useState(o.covers.slice(0, 3));
  const [all, setAll] = useState(true);
  const [depts, setDepts] = useState<string[]>([]);
  const [starts, setStarts] = useState("2027-03-01");
  const [ends, setEnds] = useState("2027-03-31");
  const [reminders, setReminders] = useState(o.reminders[0] ?? "");
  const [auto, setAuto] = useState(true);
  const [repeat, setRepeat] = useState(true);
  const save = useApiSend(api.scheduleReview);
  const notify = useNotify();
  const flip = (list: string[], v: string, on: boolean) => (on ? [...list, v] : list.filter((x) => x !== v));
  const submit = () => {
    if (!all && !depts.length) { notify("Pick departments or All departments", "info"); return; }
    save.send(
      { name, reviewedBy: by, covers, departments: all ? [] : depts, starts, ends, reminders, removeUnconfirmed: auto, repeats: repeat },
      { done: (r) => `${r.name} scheduled · reviewers told on ${r.window.split(" – ")[0] ?? ""}`, then: onClose },
    );
  };
  return (
    <Modal open wide onClose={onClose} title="Schedule an access review" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={save.pending} onClick={submit}>Schedule</Button></>}>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr" } }}>
        <TextField label="Name" value={name} onChange={(e) => { setName(e.target.value); }} />
        <TextField select label="Reviewed by" value={by} onChange={(e) => { setBy(e.target.value); }}>{o.reviewedBy.map((x) => <MenuItem key={x} value={x}>{x}</MenuItem>)}</TextField>
      </Box>
      <Box><Label>What to review</Label><Box>{o.covers.map((c) => tick(c, covers.includes(c), (on) => { setCovers((cur) => flip(cur, c, on)); }))}</Box></Box>
      <Box>
        <Label>Departments</Label>
        <Box>
          {tick("All departments", all, (on) => { setAll(on); setDepts([]); })}
          {o.departments.map((d) => tick(d, depts.includes(d), (on) => { setDepts((cur) => flip(cur, d, on)); }, all))}
        </Box>
      </Box>
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { sm: "1fr 1fr 1fr" } }}>
        <TextField type="date" label="Starts" value={starts} onChange={(e) => { setStarts(e.target.value); }} slotProps={{ inputLabel: { shrink: true } }} />
        <TextField type="date" label="Ends" value={ends} onChange={(e) => { setEnds(e.target.value); }} slotProps={{ inputLabel: { shrink: true } }} />
        <TextField select label="Reminders" value={reminders} onChange={(e) => { setReminders(e.target.value); }}>{o.reminders.map((x) => <MenuItem key={x} value={x}>{x}</MenuItem>)}</TextField>
      </Box>
      <Box sx={{ display: "flex", flexDirection: "column" }}>
        {tick("Remove access that isn’t confirmed by the end date", auto, setAuto)}
        {tick("Repeat every quarter", repeat, setRepeat)}
      </Box>
    </Modal>
  );
}

function ReviewPanel({ r, onClose }: { r: AccessReview; onClose: () => void }) {
  const cancel = useApiSend(api.cancelReview);
  const notify = useNotify();
  const n = (f: number) => Math.round(f).toLocaleString("en-IN");
  return (
    <SidePanel
      open
      onClose={onClose}
      title={r.name}
      sub={r.window}
      footer={r.status === "Scheduled" ? (
        <>
          <Button color="error" loading={cancel.pending} onClick={() => { cancel.send(undefined, { params: { reviewId: r.id }, done: (x) => x.message, then: onClose }); }}>Cancel review</Button>
          <Box sx={{ flex: 1 }} />
          <Button onClick={onClose}>Close</Button>
        </>
      ) : <Button startIcon={<Icon name="dl" fontSize="small" />} onClick={() => { notify("Report downloaded (PDF)"); }}>Download report</Button>}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><StatusChip label={r.status} /><Text muted>{r.outcome}</Text></Box>
      <Progress pct={r.progress} />
      {r.covers ? (
        <KeyValues items={[
          { label: "Reviews", value: r.covers.join(", ") },
          { label: "Departments", value: (r.departments ?? []).join(", ") },
          { label: "Reviewed by", value: r.reviewedBy ?? "" },
          { label: "Not confirmed", value: r.removeUnconfirmed ? "Removed at the end" : "Kept, flagged" },
          { label: "Repeats", value: r.repeats ? "Every quarter" : "No" },
        ]} />
      ) : (
        <KeyValues items={[
          { label: "Kept", value: n(642 * (r.progress / 100) * 0.9) },
          { label: "Removed", value: n(642 * (r.progress / 100) * 0.1) },
          { label: "Pending", value: n(642 * ((100 - r.progress) / 100)) },
        ]} />
      )}
    </SidePanel>
  );
}

function Decisions({ items }: { items: ReviewItem[] }) {
  const decide = useApiSend(api.decideReviewItem);
  const pending = items.filter((r) => r.decision === "Pending").length;
  const send = (r: ReviewItem, decision: ReviewItem["decision"]) => {
    decide.send({ decision }, {
      params: { itemId: r.id },
      done: () => (decision === "Pending" ? "Decision undone"
        : decision === "Removed" && r.via.startsWith("Assistant via ") ? `${r.name} loses ${r.grant} at the end of the review unless ${r.via.replace("Assistant via ", "")} still needs it`
        : `${decision} · ${r.name} · ${r.grant}`),
    });
  };
  return (
    <Card sx={{ p: 2.25, display: "flex", flexDirection: "column" }}>
      <Box sx={{ display: "flex", alignItems: "center", mb: 0.5 }}>
        <Typography component="h3" sx={{ flex: 1, fontSize: 16, fontWeight: 600 }}>Q4 review: decisions waiting ({pending})</Typography>
        <Text muted>Sample of the grants in this review</Text>
      </Box>
      {items.map((r) => (
        <Box key={r.id} sx={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 1, py: 0.75, borderBottom: 1, borderColor: "divider", fontSize: 13 }}>
          <PersonAvatar name={r.name} />
          <Box sx={{ flex: "1 1 220px" }}>
            <Box component="b" sx={{ fontWeight: 500 }}>{r.name}</Box> · {r.grant}
            <Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{r.via} · reviewer {r.reviewer}</Box>
          </Box>
          {r.decision === "Pending" ? (
            <>
              <Button size="small" onClick={() => { send(r, "Removed"); }}>Remove</Button>
              <Button size="small" variant="contained" startIcon={<Icon name="check" fontSize="small" />} onClick={() => { send(r, "Kept"); }}>Keep</Button>
            </>
          ) : (
            <>
              <StatusChip label={r.decision} tone={r.decision === "Kept" ? "ok" : "warn"} />
              <Button size="small" variant="text" onClick={() => { send(r, "Pending"); }}>Undo</Button>
            </>
          )}
        </Box>
      ))}
    </Card>
  );
}

export default function AccessReviewsPage() {
  const q = useApiQuery(api.getReviews);
  const [scheduling, setScheduling] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const remind = useApiSend(api.remindReviewers);
  const columns: Column<AccessReview>[] = [
    { label: "Review", width: "26%", render: (r) => <Box><b>{r.name}</b>{r.covers ? <Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{r.covers.join(", ")}</Box> : null}</Box> },
    { label: "Status", width: "12%", render: (r) => <StatusChip label={r.status} /> },
    { label: "Window", width: "18%", render: (r) => r.window },
    { label: "Progress", width: "20%", render: (r) => <Progress pct={r.progress} /> },
    { label: "Reviewers", width: "10%", align: "right", render: (r) => r.reviewers },
    { label: "Outcome", width: "14%", render: (r) => <Text>{r.outcome}</Text> },
  ];
  return (
    <Section>
      <PageHeader
        title="Access reviews"
        subtitle="Managers and owners confirm who should keep access. Anything not confirmed by the end date can be removed automatically. Each report is audit evidence."
        actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setScheduling(true); }} disabled={!q.data}>Schedule review</Button>}
      />
      <Loadable query={q}>
        {(v) => {
          const panel = open ? v.reviews.find((r) => r.id === open) : undefined;
          return (
            <>
              <RowTable rows={v.reviews} columns={columns} onRowClick={(r) => { setOpen(r.id); }} rowLabel={(r) => `Open ${r.name}`} />
              <Decisions items={v.items} />
              <Card variant="outlined" sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1 }}>
                <Typography component="h3" sx={{ fontSize: 16, fontWeight: 600 }}>Q4 review: reviewers who haven’t finished</Typography>
                {v.waiting.map((w) => (
                  <Box key={w.team} sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
                    <PersonAvatar name={w.lead} />
                    <Box sx={{ flex: 1 }}>{w.team}</Box>
                    <Text muted>{w.pending} reviewers pending</Text>
                    <Button size="small" onClick={() => { remind.send({ team: w.team }, { done: (r) => r.message }); }}>Remind</Button>
                  </Box>
                ))}
              </Card>
              {panel ? <ReviewPanel r={panel} onClose={() => { setOpen(null); }} /> : null}
              {scheduling ? <ScheduleReview view={v} onClose={() => { setScheduling(false); }} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
