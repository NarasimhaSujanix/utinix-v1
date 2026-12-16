// Workflows › Templates (/workflows/templates).
// Data: workflows.createWorkflow3, workflows.useTemplate.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/workflows";
import { ActionButton, Columns, PageHeader, Panel, Section, Text } from "../../components";

export default function WorkflowsTemplatesPage() {
  return (
    <Section>
      <PageHeader
        title={"Templates"}
        subtitle={
          "Ready-made workflows for utility work. Start from one, then change steps, approvers and deadlines to fit your offices."
        }
        actions={
          <>
            <ActionButton ep={api.createWorkflow3} label={"New workflow"} variant="primary" />
          </>
        }
      />
      <Columns cols={3}>
        <Panel title={"New connection application check"}>
          <Text muted>{"Revenue · 9 steps"}</Text>
          <Text>{"Documents, inspection, estimate, approval and service order."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
        <Panel title={"Billing complaint routing"}>
          <Text muted>{"Commercial · 8 steps"}</Text>
          <Text>{"Classify, check with an agent, route with supply-code deadlines."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
        <Panel title={"Arrears notice"}>
          <Text muted>{"Revenue · 7 steps"}</Text>
          <Text>{"Monthly notices in the consumer’s language after batch approval."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
        <Panel title={"RTI reply"}>
          <Text muted>{"Secretariat · 7 steps"}</Text>
          <Text>{"From receipt to reply inside 30 days, with escalation."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
        <Panel title={"Tender compliance check"}>
          <Text muted>{"Procurement · 5 steps"}</Text>
          <Text>{"Compliance matrix per bid, committee review and sign-off."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
        <Panel title={"Invoice three-way match"}>
          <Text muted>{"Finance · 5 steps"}</Text>
          <Text>{"Daily matching, mismatch review, payment note drafts."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
        <Panel title={"Meter replacement request"}>
          <Text muted>{"Operations · 4 steps"}</Text>
          <Text>{"Field report, history check, approval and work order."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
        <Panel title={"New employee onboarding"}>
          <Text muted>{"HR · 5 steps"}</Text>
          <Text>{"Accounts, access and welcome pack before joining."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
        <Panel title={"Grievance routing"}>
          <Text muted>{"HR · 6 steps"}</Text>
          <Text>{"Route staff grievances to the right officer with deadlines."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
        <Panel title={"Outage communication"}>
          <Text muted>{"Operations · 5 steps"}</Text>
          <Text>{"Planned shutdown notices with approval before sending."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
        <Panel title={"Vendor bill approval"}>
          <Text muted>{"Finance · 6 steps"}</Text>
          <Text>{"Extract, check against the order, approval by limit."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
        <Panel title={"Legal notice handling"}>
          <Text muted>{"Legal · 6 steps"}</Text>
          <Text>{"Classify, find the case, draft a reply for counsel."}</Text>
          <ActionButton ep={api.useTemplate} label={"Use template"} />
        </Panel>
      </Columns>
    </Section>
  );
}
