// Users & access › Requests (/access/requests).
// Data: access.getRequestsSummary, access.decline, access.approve.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, Inline, ItemList, Loadable, PageHeader, Panel, Section, Text } from "../../components";

export default function AccessRequestsPage() {
  const summary = useApiQuery(api.getRequestsSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Requests"}
              subtitle={
                "Staff ask for access, limits or publishing here instead of by email. Every decision is recorded."
              }
            />
            <Panel>
              <ItemList items={d.items} />
              <Text>{"SAP IS-U lookups for Revenue-Circle2 (96 people)"}</Text>
              <Inline>
                <ActionButton ep={api.decline} label={"Decline"} />
                <ActionButton ep={api.approve} label={"Approve"} variant="primary" />
              </Inline>
            </Panel>
            <Panel>
              <ItemList items={d.items2} />
              <Text>{"“Tender clause finder” to Procurement-CO"}</Text>
              <Inline>
                <ActionButton ep={api.decline} label={"Decline"} />
                <ActionButton ep={api.approve} label={"Approve"} variant="primary" />
              </Inline>
            </Panel>
            <Panel>
              <ItemList items={d.items3} />
              <Text>{"+200 Reason messages a day for CC-Agents during the billing week"}</Text>
              <Inline>
                <ActionButton ep={api.decline} label={"Decline"} />
                <ActionButton ep={api.approve} label={"Approve"} variant="primary" />
              </Inline>
            </Panel>
            <Panel>
              <ItemList items={d.items4} />
              <Text>{"Work-Order Insights pilot for O&M-Div2"}</Text>
              <Inline>
                <ActionButton ep={api.decline} label={"Decline"} />
                <ActionButton ep={api.approve} label={"Approve"} variant="primary" />
              </Inline>
            </Panel>
            <Panel>
              <ItemList items={d.items5} />
              <Text>{"Land records system (vendor-hosted inside the DC)"}</Text>
              <Inline>
                <ActionButton ep={api.decline} label={"Decline"} />
                <ActionButton ep={api.approve} label={"Approve"} variant="primary" />
              </Inline>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
