// Knowledge › Search settings (/knowledge/retrieval).
// Data: knowledge.getRetrievalSummary, knowledge.updateRetrievalSettings, knowledge.testSave, knowledge.search.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Columns,
  Field,
  Loadable,
  PageHeader,
  Panel,
  Section,
  SettingInput,
  SettingRow,
  SettingSelect,
  SettingSlider,
  SettingSwitch,
  Split,
} from "../../components";

export default function KnowledgeRetrievalPage() {
  const summary = useApiQuery(api.getRetrievalSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Search settings"}
              subtitle={"How Weave and Vault find passages. Changes are tested by Proof before they go live."}
              actions={
                <>
                  <ActionButton ep={api.testSave} label={"Test and save"} variant="primary" />
                </>
              }
            />
            <Split>
              <Section dense>
                <Panel>
                  <Field
                    label={"Balance: meaning vs exact words – 60 / 40"}
                    hint={"Exact words matter for order numbers and clause references."}
                  >
                    <SettingSlider
                      ep={api.updateRetrievalSettings}
                      field="balanceMeaningVsExact"
                      value={d.settings.balanceMeaningVsExact}
                      label={"Balance: meaning vs exact words – 60 / 40"}
                      min={0}
                      max={100}
                    />
                  </Field>
                  <Columns cols={2}>
                    <Field label={"Passage size"}>
                      <SettingSelect
                        ep={api.updateRetrievalSettings}
                        field="passageSize"
                        value={d.settings.passageSize}
                        label={"Passage size"}
                        options={["Section-aware (recommended)", "512 tokens", "1,024 tokens"]}
                      />
                    </Field>
                    <Field label={"Passages retrieved → kept"}>
                      <SettingSelect
                        ep={api.updateRetrievalSettings}
                        field="passagesRetrievedKept"
                        value={d.settings.passagesRetrievedKept}
                        label={"Passages retrieved → kept"}
                        options={["20 → 6", "12 → 4", "8 → 3"]}
                      />
                    </Field>
                    <Field label={"Search model"}>
                      <SettingSelect
                        ep={api.updateRetrievalSettings}
                        field="searchModel"
                        value={d.settings.searchModel}
                        label={"Search model"}
                        options={["Embed v3.0"]}
                      />
                    </Field>
                    <Field label={"Re-ranker"}>
                      <SettingSelect
                        ep={api.updateRetrievalSettings}
                        field="reRanker"
                        value={d.settings.reRanker}
                        label={"Re-ranker"}
                        options={["Rank v2.1", "Off"]}
                      />
                    </Field>
                  </Columns>
                  <SettingRow
                    label={"Rank documents marked current first"}
                    note={"Owners mark the current version in each collection"}
                  >
                    <SettingSwitch
                      ep={api.updateRetrievalSettings}
                      field="rankDocumentsMarkedCurrent"
                      value={d.settings.rankDocumentsMarkedCurrent}
                      label={"Rank documents marked current first"}
                    />
                  </SettingRow>
                  <SettingRow label={"Prefer newer circulars"} note={"When two passages say different things"}>
                    <SettingSwitch
                      ep={api.updateRetrievalSettings}
                      field="preferNewerCirculars"
                      value={d.settings.preferNewerCirculars}
                      label={"Prefer newer circulars"}
                    />
                  </SettingRow>
                  <SettingRow
                    label={"Exclude replaced documents from answers"}
                    note={"They stay searchable for history"}
                  >
                    <SettingSwitch
                      ep={api.updateRetrievalSettings}
                      field="excludeReplacedDocumentsAnswers"
                      value={d.settings.excludeReplacedDocumentsAnswers}
                      label={"Exclude replaced documents from answers"}
                    />
                  </SettingRow>
                  <SettingRow
                    label={"Search in English, Hindi and Bengali together"}
                    note={"Expands each question into the other languages"}
                  >
                    <SettingSwitch
                      ep={api.updateRetrievalSettings}
                      field="searchEnglishHindiBengali"
                      value={d.settings.searchEnglishHindiBengali}
                      label={"Search in English, Hindi and Bengali together"}
                    />
                  </SettingRow>
                  <SettingRow label={"Say “not found” below this confidence"}>
                    <SettingSelect
                      ep={api.updateRetrievalSettings}
                      field="sayNotFoundBelow"
                      value={d.settings.sayNotFoundBelow}
                      label={"Say “not found” below this confidence"}
                      options={["0.35", "0.45", "0.55"]}
                    />
                  </SettingRow>
                </Panel>
              </Section>
              <Section dense>
                <Panel title={"Try a search"}>
                  <Field label={"As"}>
                    <SettingSelect
                      ep={api.updateRetrievalSettings}
                      field="as"
                      value={d.settings.as}
                      label={"As"}
                      options={[
                        "Priya Sen · Commercial",
                        "Arjun Kumar · IT",
                        "Rina Mondal · Revenue",
                        "Sourav Das · Operations",
                        "Neha Bose · Legal",
                        "Imran Sheikh · HR",
                        "Ananya Ghosh · Commercial",
                        "Vikram Rao · Finance",
                      ]}
                    />
                  </Field>
                  <Field label={"Question"}>
                    <SettingInput
                      ep={api.updateRetrievalSettings}
                      field="question"
                      value={d.settings.question}
                      label={"Question"}
                    />
                  </Field>
                  <ActionButton ep={api.search} label={"Search"} />
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
