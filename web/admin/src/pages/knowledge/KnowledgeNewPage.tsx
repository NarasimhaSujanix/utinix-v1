// Knowledge › new (/knowledge/new).
// Data: knowledge.getNewSummary, knowledge.updateNewSettings, knowledge.cancel, knowledge.n1Basics, knowledge.n2Sources, knowledge.n3Include, knowledge.n4Access, knowledge.n5ReadingRefresh, knowledge.n6Review, knowledge.nextSources.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Columns,
  Field,
  Inline,
  Loadable,
  PageHeader,
  Panel,
  Section,
  SettingInput,
  SettingSelect,
} from "../../components";

export default function KnowledgeNewPage() {
  const summary = useApiQuery(api.getNewSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"New collection"}
              subtitle={"Create a collection, connect where its documents live, and choose who can find them."}
              actions={
                <>
                  <ActionButton ep={api.cancel} label={"Cancel"} />
                </>
              }
            />
            <Inline>
              <ActionButton ep={api.n1Basics} label={"1 Basics"} />
              <ActionButton ep={api.n2Sources} label={"2 Sources"} />
              <ActionButton ep={api.n3Include} label={"3 What to include"} />
              <ActionButton ep={api.n4Access} label={"4 Access"} />
              <ActionButton ep={api.n5ReadingRefresh} label={"5 Reading & refresh"} />
              <ActionButton ep={api.n6Review} label={"6 Review"} />
            </Inline>
            <Panel>
              <Field label={"Name"}>
                <SettingInput
                  ep={api.updateNewSettings}
                  field="name"
                  value={d.settings.name}
                  label={"Name"}
                  placeholder={"e.g. Commercial circulars 2020–2026"}
                />
              </Field>
              <Field label={"What is in it, and who is it for?"}>
                <SettingInput
                  ep={api.updateNewSettings}
                  field="whatIsInIt"
                  value={d.settings.whatIsInIt}
                  label={"What is in it, and who is it for?"}
                  placeholder={"Shown to assistant owners when they choose collections"}
                  multiline
                />
              </Field>
              <Columns cols={2}>
                <Field label={"Department"}>
                  <SettingSelect
                    ep={api.updateNewSettings}
                    field="department"
                    value={d.settings.department}
                    label={"Department"}
                    options={[
                      "Commercial",
                      "Revenue",
                      "HR",
                      "Finance",
                      "Operations",
                      "Legal",
                      "IT",
                      "Procurement",
                      "Regulatory",
                      "Secretariat",
                    ]}
                  />
                </Field>
                <Field label={"Knowledge owner"} hint={"Keeps it current, approves documents added by others."}>
                  <SettingSelect
                    ep={api.updateNewSettings}
                    field="knowledgeOwner"
                    value={d.settings.knowledgeOwner}
                    label={"Knowledge owner"}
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
              </Columns>
            </Panel>
            <ActionButton ep={api.nextSources} label={"Next: Sources"} variant="primary" />
          </>
        )}
      </Loadable>
    </Section>
  );
}
