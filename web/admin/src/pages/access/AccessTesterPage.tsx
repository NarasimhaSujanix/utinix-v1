// Users & access › Permission tester (/access/tester).
// Data: access.getTesterSummary, access.updateTesterSettings, access.runTest.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Field,
  Loadable,
  PageHeader,
  Panel,
  Section,
  SettingInput,
  SettingSelect,
  Split,
  Text,
} from "../../components";

export default function AccessTesterPage() {
  const summary = useApiQuery(api.getTesterSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Permission tester"}
              subtitle={"See exactly what a person can search and do, before you approve access."}
            />
            <Split>
              <Section dense>
                <Panel>
                  <Field label={"Person"}>
                    <SettingSelect
                      ep={api.updateTesterSettings}
                      field="person"
                      value={d.settings.person}
                      label={"Person"}
                      options={[
                        "Priya Sen · Commercial",
                        "Arjun Kumar · IT",
                        "Rina Mondal · Revenue",
                        "Sourav Das · Operations",
                        "Neha Bose · Legal",
                        "Imran Sheikh · HR",
                        "Ananya Ghosh · Commercial",
                        "Vikram Rao · Finance",
                        "Meera Pillai · Customer Care",
                        "Tapas Dutta · Operations",
                        "Kavita Iyer · Vigilance",
                        "Rahul Verma · IT",
                        "Sunil Pradhan · Commercial",
                        "Deepa Nayak · Regulatory",
                        "Bikash Mahato · Operations",
                      ]}
                    />
                  </Field>
                  <Field label={"Assistant"}>
                    <SettingSelect
                      ep={api.updateTesterSettings}
                      field="assistant"
                      value={d.settings.assistant}
                      label={"Assistant"}
                      options={[
                        "HR Policy Assistant",
                        "Safety and SOP Search",
                        "Work-Order Insights",
                        "Outage Notices",
                        "Regulatory Library",
                        "Bill Explainer",
                        "Contract and PPA Summaries",
                        "Bhasha Translator",
                        "Complaint Router",
                        "Call-Centre Assist",
                        "Letter and Circular Drafter",
                        "Meeting Minutes",
                        "IT Service Desk",
                        "Code Assistant",
                        "Tender and Bid Assistant",
                        "Invoice Extraction",
                        "Safety Incident Analysis",
                      ]}
                    />
                  </Field>
                  <Field label={"Test question (optional)"}>
                    <SettingInput
                      ep={api.updateTesterSettings}
                      field="testQuestionOptional"
                      value={d.settings.testQuestionOptional}
                      label={"Test question (optional)"}
                    />
                  </Field>
                  <ActionButton ep={api.runTest} label={"Run test"} variant="primary" />
                </Panel>
              </Section>
              <Section dense>
                <Panel>
                  <Text>{"Pick a person and run the test."}</Text>
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
