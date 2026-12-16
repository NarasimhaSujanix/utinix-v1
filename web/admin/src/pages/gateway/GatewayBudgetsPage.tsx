// AI gateway › Budgets (/gateway/budgets).
// Data: gateway.getBudgetsSummary, gateway.listBudgets, gateway.updateBudget, gateway.addBudget, gateway.temporaryIncreaseBudget.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/gateway";
import { useApiQuery } from "../../api/hooks";
import type { BudgetsRow } from "../../api/types/gateway";
import type { Column } from "../../components";
import {
  ActionButton,
  DataTable,
  Inline,
  Loadable,
  PageHeader,
  RichCell,
  Section,
  SettingSwitch,
  StatGrid,
  Text,
} from "../../components";

const colsBudgets: Column<BudgetsRow>[] = [
  { label: "Department", width: "16%", render: (r) => <RichCell text={r.department} bold /> },
  { label: "Owner", width: "17%", render: (r) => <RichCell text={r.owner} person={r.owner} /> },
  { label: "Monthly budget", width: "13%", align: "right", render: (r) => <RichCell text={r.monthlyBudget} /> },
  { label: "Used", width: "22%", render: (r) => <RichCell note={r.used} pct={r.usedPct} /> },
  { label: "Alert at", width: "8%", align: "right", render: (r) => <RichCell text={r.alert} /> },
  {
    label: "Hard limit",
    width: "10%",
    align: "right",
    render: (r) => (
      <SettingSwitch
        ep={api.updateBudget}
        params={{ id: r.id }}
        field="hardLimit"
        value={r.hardLimit}
        label={"Hard limit"}
      />
    ),
  },
  {
    label: "",
    width: "14%",
    align: "right",
    render: (r) => (
      <Inline>
        <ActionButton ep={api.temporaryIncreaseBudget} params={{ id: r.id }} label={"Temporary increase"} />
      </Inline>
    ),
  },
];

export default function GatewayBudgetsPage() {
  const summary = useApiQuery(api.getBudgetsSummary);
  const qBudgets = useApiQuery(api.listBudgets);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Budgets"}
              subtitle={"Department chargeback instead of credit cards. Owners get alerts before a budget runs out."}
              actions={
                <>
                  <ActionButton ep={api.addBudget} label={"Add budget"} variant="primary" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qBudgets} columns={colsBudgets} />
            <Text muted>
              {
                "Cost is worked out from GPU time on your own servers, so it shows real usage rather than a vendor bill."
              }
            </Text>
          </>
        )}
      </Loadable>
    </Section>
  );
}
