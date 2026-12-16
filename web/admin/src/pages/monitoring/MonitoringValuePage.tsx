// Monitoring & audit › Value report (/monitoring/value).
// Data: monitoring.getValueSummary, monitoring.downloadPdf.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, BarChart, Columns, Inline, Loadable, PageHeader, Panel, Section, Text } from "../../components";

export default function MonitoringValuePage() {
  const summary = useApiQuery(api.getValueSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Value report – November 2026"}
              subtitle={"Questions answered, hours saved and adoption, for leadership."}
              actions={
                <>
                  <ActionButton ep={api.downloadPdf} label={"Download PDF"} variant="primary" />
                </>
              }
            />
            <Columns cols={4}>
              <Panel>
                <Text>{"16.4 lakh"}</Text>
                <Text muted>{"Questions answered"}</Text>
              </Panel>
              <Panel>
                <Text>{"54,600"}</Text>
                <Text muted>{"Staff hours saved (est.)"}</Text>
              </Panel>
              <Panel>
                <Text>{"62%"}</Text>
                <Text muted>{"Weekly active staff"}</Text>
              </Panel>
              <Panel>
                <Text>{"₹ 0.31"}</Text>
                <Text muted>{"Cost per answer"}</Text>
              </Panel>
            </Columns>
            <Panel title={"Highlights"}>
              <Inline>
                <Text>{"HR Policy Assistant answered 28,900 questions – HR section emails down 41%."}</Text>
                <Text>{"Bill Explainer pilot: average dispute call 3.2 minutes shorter at Section Office 4."}</Text>
                <Text>{"Safety and SOP Search used by 2,140 field staff, 38% in Hindi or Bengali."}</Text>
                <Text>{"Content gaps closed: 22 documents added after the October gap report."}</Text>
              </Inline>
              <Text muted>
                {"Hours saved = questions × measured minutes saved per question type, from the October time study."}
              </Text>
            </Panel>
            <Panel title={"Hours saved by department"}>
              <BarChart series={d.hoursSavedDepartmentSeries} />
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
