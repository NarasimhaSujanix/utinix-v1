// Integrations › Approval queue (/integrations/approvals).
// Data: integrations.getApprovalsSummary, integrations.reject, integrations.approve.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/integrations";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, Inline, Loadable, PageHeader, Panel, Section, StatusChip, Text } from "../../components";

export default function IntegrationsApprovalsPage() {
  const summary = useApiQuery(api.getApprovalsSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Approval queue"}
              subtitle={
                "Writes the assistants prepared. The person who asked approves first; anything they cannot approve comes here."
              }
            />
            <Panel
              title={"Save circular to e-Office"}
              aside={
                <>
                  <StatusChip label={d.saveCircularEOffice} />
                  <Text muted>{"2 min ago"}</Text>
                </>
              }
            >
              <Inline>
                <Text muted>{"Requested by Ananya Ghosh through"}</Text>
                <Text muted bold>
                  {"Letter and Circular Drafter"}
                </Text>
              </Inline>
              <Panel>
                <Text>{"Circular COM/2026/119 – draft v2 into “Commercial / Outgoing”"}</Text>
              </Panel>
              <Inline>
                <ActionButton ep={api.reject} label={"Reject"} />
                <ActionButton ep={api.approve} label={"Approve"} variant="primary" />
              </Inline>
            </Panel>
            <Panel
              title={"Send SMS to consumer"}
              aside={
                <>
                  <StatusChip label={d.sendSmsConsumerBadge} />
                  <Text muted>{"6 min ago"}</Text>
                </>
              }
            >
              <Inline>
                <Text muted>{"Requested by Meera Pillai through"}</Text>
                <Text muted bold>
                  {"Call-Centre Assist"}
                </Text>
              </Inline>
              <Panel>
                <Text>{"“Your complaint 88412 is registered. A lineman will visit by 6 pm.”"}</Text>
              </Panel>
              <Inline>
                <ActionButton ep={api.reject} label={"Reject"} />
                <ActionButton ep={api.approve} label={"Approve"} variant="primary" />
              </Inline>
            </Panel>
            <Panel
              title={"Create ticket"}
              aside={
                <>
                  <StatusChip label={d.createTicketBadge} />
                  <Text muted>{"11 min ago"}</Text>
                </>
              }
            >
              <Inline>
                <Text muted>{"Requested by Rina Mondal through"}</Text>
                <Text muted bold>
                  {"IT Service Desk"}
                </Text>
              </Inline>
              <Panel>
                <Text>{"P3 · VPN access for field tablet TAB-2231"}</Text>
              </Panel>
              <Inline>
                <ActionButton ep={api.reject} label={"Reject"} />
                <ActionButton ep={api.approve} label={"Approve"} variant="primary" />
              </Inline>
            </Panel>
            <Panel
              title={"Post bill adjustment request"}
              aside={
                <>
                  <StatusChip label={d.postBillAdjustmentRequest} />
                  <Text muted>{"24 min ago"}</Text>
                </>
              }
            >
              <Inline>
                <Text muted>{"Requested by Priya Sen through"}</Text>
                <Text muted bold>
                  {"Bill Explainer"}
                </Text>
              </Inline>
              <Panel>
                <Text>{"Consumer CN-⟨token⟩ · ₹ 1,240 arrears in 3 instalments"}</Text>
              </Panel>
              <Inline>
                <ActionButton ep={api.reject} label={"Reject"} />
                <ActionButton ep={api.approve} label={"Approve"} variant="primary" />
              </Inline>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
