// Guardrails › Maturity (/guardrails/maturity).
// Data: guardrails.getMaturitySummary, guardrails.updateMaturitySettings.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery } from "../../api/hooks";
import {
  Callout,
  Inline,
  Loadable,
  MaturityLevels,
  NavButton,
  PageHeader,
  Panel,
  Section,
  SettingCheck,
  SettingRow,
  Split,
  Text,
} from "../../components";

export default function GuardrailsMaturityPage() {
  const summary = useApiQuery(api.getMaturitySummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Guardrail maturity"}
              subtitle={
                "Five levels from absent to adaptive. A utility should not put AI in front of staff or consumers below level 3."
              }
            />
            <MaturityLevels levels={d.maturityLevels} />
            <Split>
              <Section dense>
                <Panel title={"Self-assessment"}>
                  <Text muted>{"Tick what is true today. Updated live."}</Text>
                  <SettingRow label={"Every request passes input and output checks in code"}>
                    <SettingCheck
                      ep={api.updateMaturitySettings}
                      field="everyRequestPassesInput"
                      value={d.settings.everyRequestPassesInput}
                      label={"Every request passes input and output checks in code"}
                    />
                  </SettingRow>
                  <SettingRow label={"Indian identifiers are masked in prompts, answers and logs"}>
                    <SettingCheck
                      ep={api.updateMaturitySettings}
                      field="indianIdentifiersMaskedPrompts"
                      value={d.settings.indianIdentifiersMaskedPrompts}
                      label={"Indian identifiers are masked in prompts, answers and logs"}
                    />
                  </SettingRow>
                  <SettingRow label={"Tools run as the signed-in person; writes need approval"}>
                    <SettingCheck
                      ep={api.updateMaturitySettings}
                      field="toolsRunSignedPerson"
                      value={d.settings.toolsRunSignedPerson}
                      label={"Tools run as the signed-in person; writes need approval"}
                    />
                  </SettingRow>
                  <SettingRow label={"Every decision is logged with rule and version"}>
                    <SettingCheck
                      ep={api.updateMaturitySettings}
                      field="everyDecisionLoggedRule"
                      value={d.settings.everyDecisionLoggedRule}
                      label={"Every decision is logged with rule and version"}
                    />
                  </SettingRow>
                  <SettingRow label={"Red-team suites run before every change"}>
                    <SettingCheck
                      ep={api.updateMaturitySettings}
                      field="redTeamSuitesRun"
                      value={d.settings.redTeamSuitesRun}
                      label={"Red-team suites run before every change"}
                    />
                  </SettingRow>
                  <SettingRow label={"Drift and new threats feed back into rules monthly"}>
                    <SettingCheck
                      ep={api.updateMaturitySettings}
                      field="driftNewThreatsFeed"
                      value={d.settings.driftNewThreatsFeed}
                      label={"Drift and new threats feed back into rules monthly"}
                    />
                  </SettingRow>
                  <Callout>
                    <Text>{"Indicative level:"}</Text>
                    <Text bold>{"3 – Enforced"}</Text>
                  </Callout>
                </Panel>
              </Section>
              <Section dense>
                <Panel title={"To reach Level 4"}>
                  <Inline>
                    <Text>{"Gate every policy change on the red-team suite in Proof."}</Text>
                    <Text>{"Review the content-gap and feedback reports monthly."}</Text>
                    <Text>{"Add new attack patterns from the vigilance team each quarter."}</Text>
                  </Inline>
                  <NavButton to={"/quality/gates"} label={"Open release gates"} />
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
