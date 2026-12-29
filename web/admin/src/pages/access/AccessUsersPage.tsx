// Users & access › Users (/access/users).
// Directory staff and local accounts, filtered by text, status, source, department and group; a
// row opens the person. Import CSV, invite from the directory, or create a local account.
// Data: access.listUsers, access.importUsers, access.inviteUsers.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { UserRow } from "../../api/types/access";
import type { Column } from "../../components";
import { FilterField, Icon, Loadable, PageHeader, PersonAvatar, RowTable, Section, SegmentFilter, StatGrid, StatusChip, Text } from "../../components";
import { ImportUsers, InviteUsers } from "./userDialogs";

export const sourceChip = (u: { source: string }) => (u.source === "Local" ? <StatusChip label="Local account" tone="warn" /> : <StatusChip label="Directory" tone="mut" />);

const columns: Column<UserRow>[] = [
  {
    label: "Name",
    width: "25%",
    render: (u) => (
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.25 }}>
        <PersonAvatar name={u.name} size={30} />
        <Box sx={{ minWidth: 0 }}><Box>{u.name}</Box><Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{u.email}</Box></Box>
      </Box>
    ),
  },
  { label: "Department", width: "12%", render: (u) => u.department },
  { label: "Office", width: "13%", render: (u) => <>{u.office} <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>· {u.grade}</Box></> },
  { label: "Source", width: "12%", render: (u) => <Box>{sourceChip(u)}{u.expires ? <Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>until {u.expires}</Box> : null}</Box> },
  { label: "Role", width: "12%", render: (u) => u.role },
  { label: "Last active", width: "10%", render: (u) => <Text>{u.lastActive}</Text> },
  { label: "Status", width: "9%", render: (u) => <StatusChip label={u.status} /> },
  { label: "MFA", width: "7%", render: (u) => <Box component="span" aria-label={u.mfa ? "Second factor on" : "No second factor"} sx={{ display: "inline-flex", color: u.mfa ? "success.main" : "warning.main" }}><Icon name={u.mfa ? "check" : "alert"} fontSize="small" /></Box> },
];

const select = (label: string, value: string, options: string[], onChange: (v: string) => void) => (
  <TextField select size="small" value={value} onChange={(e) => { onChange(e.target.value); }} slotProps={{ htmlInput: { "aria-label": label } }} sx={{ minWidth: 150 }}>
    {options.map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}
  </TextField>
);

export default function AccessUsersPage() {
  const q = useApiQuery(api.listUsers);
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [status, setStatus] = useState("All");
  const [source, setSource] = useState("All sources");
  const [dept, setDept] = useState("All departments");
  const [group, setGroup] = useState("All groups");
  const [dialog, setDialog] = useState<"import" | "invite" | null>(null);
  const rows = useMemo(() => {
    const t = text.trim().toLowerCase();
    return (q.data?.items ?? []).filter((u) =>
      (dept === "All departments" || u.department === dept) &&
      (group === "All groups" || u.groups.includes(group)) &&
      (status === "All" || u.status === status) &&
      (source === "All sources" || (source === "Directory" ? u.source === "Directory" : u.source === "Local")) &&
      (!t || `${u.name} ${u.email} ${u.department} ${u.office} ${u.groups.join(" ")}`.toLowerCase().includes(t)));
  }, [q.data, text, status, source, dept, group]);

  return (
    <Section>
      <PageHeader
        title="Users"
        subtitle="Staff from your directory, plus local accounts for people who have no office account. Vendors and consumers are under External users."
        actions={
          <>
            <Button startIcon={<Icon name="upload" fontSize="small" />} onClick={() => { setDialog("import"); }}>Import CSV</Button>
            <Button startIcon={<Icon name="mail" fontSize="small" />} onClick={() => { setDialog("invite"); }} disabled={!q.data}>Invite from directory</Button>
            <Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { void navigate("/access/create"); }}>Create user</Button>
          </>
        }
      />
      <Loadable query={q}>
        {(v) => (
          <>
            <StatGrid stats={v.stats} />
            <Box sx={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 1.5 }}>
              <FilterField value={text} onChange={setText} placeholder="Search name, email, office or group" />
              <SegmentFilter label="Status" options={["All", "Active", "Invited", "Suspended"]} value={status} onChange={setStatus} />
              {select("Source", source, ["All sources", "Directory", "Local accounts"], setSource)}
              {select("Department", dept, ["All departments", ...v.departments], setDept)}
              {select("Group", group, ["All groups", ...v.groups.map((g) => g.name)], setGroup)}
            </Box>
            <RowTable rows={rows} columns={columns} onRowClick={(u) => { void navigate(`/user/${u.id}`); }} rowLabel={(u) => `Open ${u.name}`} empty="Nobody matches." />
            <Text muted>Showing {rows.length} sample users. Directory fields come from Entra ID and Active Directory; local accounts are managed here.</Text>
            {dialog === "invite" ? <InviteUsers view={v} onClose={() => { setDialog(null); }} /> : null}
          </>
        )}
      </Loadable>
      {dialog === "import" ? <ImportUsers onClose={() => { setDialog(null); }} /> : null}
    </Section>
  );
}
