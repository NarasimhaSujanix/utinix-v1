// Testing & release › Review queue (/quality/review).
// Data: quality.getReviewSummary, quality.updateReviewSettings, quality.wrong, quality.partlyRight, quality.correct.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/quality";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  FilterSelect,
  Inline,
  Loadable,
  PageHeader,
  Panel,
  Section,
  SettingCheck,
  SettingRow,
  StatusChip,
  Text,
} from "../../components";

export default function QualityReviewPage() {
  const summary = useApiQuery(api.getReviewSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Review queue"}
              subtitle={
                "Experts grade a sample of real answers. Good examples become test questions; wrong ones go to the assistant owner."
              }
              actions={
                <>
                  <FilterSelect label={"Sampling"} options={["Sample 2% + every low rating", "Sample 5%"]} />
                </>
              }
            />
            <Panel
              title={"Regulatory Library"}
              aside={
                <>
                  <StatusChip label={d.regulatoryLibraryBadge} />
                  <Text code>{"req_8f1a21"}</Text>
                </>
              }
            >
              <Inline>
                <Text bold>{"Q:"}</Text>
                <Text>{"What is the fixed charge for LT-D consumers above 5 kW?"}</Text>
              </Inline>
              <Inline>
                <Text muted bold>
                  {"A:"}
                </Text>
                <Text muted>{"The fixed charge is ₹ 60 per kW per month…"}</Text>
              </Inline>
              <Text muted>{"Source: Tariff Order 2023 · p. 41"}</Text>
              <SettingRow label={"Add to test set"}>
                <SettingCheck
                  ep={api.updateReviewSettings}
                  field="addTestSet"
                  value={d.settings.addTestSet}
                  label={"Add to test set"}
                />
                <ActionButton ep={api.wrong} label={"Wrong"} />
                <ActionButton ep={api.partlyRight} label={"Partly right"} />
                <ActionButton ep={api.correct} label={"Correct"} variant="primary" />
              </SettingRow>
            </Panel>
            <Panel
              title={"HR Policy Assistant"}
              aside={
                <>
                  <StatusChip label={d.hrPolicyAssistantBadge} />
                  <Text code>{"req_8f1b02"}</Text>
                </>
              }
            >
              <Inline>
                <Text bold>{"Q:"}</Text>
                <Text>{"Can contract staff encash leave on transfer?"}</Text>
              </Inline>
              <Inline>
                <Text muted bold>
                  {"A:"}
                </Text>
                <Text muted>{"I couldn’t find a rule on leave encashment for contract staff…"}</Text>
              </Inline>
              <Text muted>{"Source: —"}</Text>
              <SettingRow label={"Add to test set"}>
                <SettingCheck
                  ep={api.updateReviewSettings}
                  field="addTestSet2"
                  value={d.settings.addTestSet2}
                  label={"Add to test set"}
                />
                <ActionButton ep={api.wrong} label={"Wrong"} />
                <ActionButton ep={api.partlyRight} label={"Partly right"} />
                <ActionButton ep={api.correct} label={"Correct"} variant="primary" />
              </SettingRow>
            </Panel>
            <Panel
              title={"Bill Explainer"}
              aside={
                <>
                  <StatusChip label={d.billExplainerBadge} />
                  <Text code>{"req_8f1c44"}</Text>
                </>
              }
            >
              <Inline>
                <Text bold>{"Q:"}</Text>
                <Text>{"Why did consumer CN-⟨tok⟩ get two bills in October?"}</Text>
              </Inline>
              <Inline>
                <Text muted bold>
                  {"A:"}
                </Text>
                <Text muted>{"A supplementary bill was raised for the meter-change month…"}</Text>
              </Inline>
              <Text muted>{"Source: Supply Code · Cl. 6.14"}</Text>
              <SettingRow label={"Add to test set"}>
                <SettingCheck
                  ep={api.updateReviewSettings}
                  field="addTestSet3"
                  value={d.settings.addTestSet3}
                  label={"Add to test set"}
                />
                <ActionButton ep={api.wrong} label={"Wrong"} />
                <ActionButton ep={api.partlyRight} label={"Partly right"} />
                <ActionButton ep={api.correct} label={"Correct"} variant="primary" />
              </SettingRow>
            </Panel>
            <Panel
              title={"Safety and SOP Search"}
              aside={
                <>
                  <StatusChip label={d.safetySopSearchBadge} />
                  <Text code>{"req_8f1d90"}</Text>
                </>
              }
            >
              <Inline>
                <Text bold>{"Q:"}</Text>
                <Text>{"क्या 11 kV लाइन पर अकेले काम कर सकते हैं?"}</Text>
              </Inline>
              <Inline>
                <Text muted bold>
                  {"A:"}
                </Text>
                <Text muted>{"नहीं। 11 kV लाइन पर कम से कम दो व्यक्ति…"}</Text>
              </Inline>
              <Text muted>{"Source: Safety Manual · §7.4"}</Text>
              <SettingRow label={"Add to test set"}>
                <SettingCheck
                  ep={api.updateReviewSettings}
                  field="addTestSet4"
                  value={d.settings.addTestSet4}
                  label={"Add to test set"}
                />
                <ActionButton ep={api.wrong} label={"Wrong"} />
                <ActionButton ep={api.partlyRight} label={"Partly right"} />
                <ActionButton ep={api.correct} label={"Correct"} variant="primary" />
              </SettingRow>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
