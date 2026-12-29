// Users & access › Requests (/access/requests).
// Staff requests for access, limits or publishing, approved or declined here. Approving
// assistant access adds the group to the assistant's audience.
// Data: access.listRequests, access.decideRequest.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { Icon, Loadable, PageHeader, PersonAvatar, Section, StatusChip } from "../../components";

export default function AccessRequestsPage() {
  const q = useApiQuery(api.listRequests);
  const decide = useApiSend(api.decideRequest);
  return (
    <Section>
      <PageHeader title="Requests" subtitle="Staff ask for access, limits or publishing here instead of by email. Every decision is recorded." />
      <Loadable query={q}>
        {(v) =>
          v.items.length ? (
            <Box sx={{ display: "flex", flexDirection: "column", gap: 1.5 }}>
              {v.items.map((r) => (
                <Card key={r.id} sx={{ p: 2.25, display: "flex", flexDirection: "column", gap: 1.25 }}>
                  <Box sx={{ display: "flex", alignItems: "center", gap: 1.25, flexWrap: "wrap" }}>
                    <PersonAvatar name={r.name} size={32} />
                    <Box sx={{ flex: 1 }}>
                      <b>{r.kind}</b>
                      <Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{r.name} · {r.department} · {r.when}</Box>
                    </Box>
                    <StatusChip label={r.kind} tone="mut" />
                  </Box>
                  <Box sx={{ fontSize: 13 }}>{r.detail}</Box>
                  <Box sx={{ display: "flex", justifyContent: "flex-end", gap: 1 }}>
                    <Button onClick={() => { decide.send({ decision: "decline" }, { params: { requestId: r.id }, done: (x) => x.message }); }}>Decline</Button>
                    <Button variant="contained" startIcon={<Icon name="check" fontSize="small" />} onClick={() => { decide.send({ decision: "approve" }, { params: { requestId: r.id }, done: (x) => x.message }); }}>Approve</Button>
                  </Box>
                </Card>
              ))}
            </Box>
          ) : (
            <Card sx={{ p: 5, textAlign: "center", color: "text.secondary", display: "flex", flexDirection: "column", alignItems: "center", gap: 1 }}>
              <Icon name="check" />
              No open requests.
            </Card>
          )
        }
      </Loadable>
    </Section>
  );
}
