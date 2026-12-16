// Assistant › rollout (/assistant/:id/rollout).
// Data: assistants.getAssistantRollout, assistants.updateAssistantSettings, assistants.promoteNextStage.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/assistants";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Crumbs,
  Inline,
  ItemList,
  Loadable,
  NavButton,
  PageHeader,
  PageTabs,
  Panel,
  Section,
  SettingCheck,
  SettingRow,
  Split,
  Tags,
  Text,
} from "../../components";

export default function AssistantRolloutPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getAssistantRollout, { assistantId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Assistants", to: "/assistants" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={<>{d.badges ? <Tags items={d.badges} /> : null}</>}
            />
            <PageTabs
              tabs={[
                { label: "Overview", to: `/assistant/${id}/overview` },
                { label: "Prompt versions", to: `/assistant/${id}/prompts` },
                { label: "Knowledge", to: `/assistant/${id}/knowledge` },
                { label: "Tools", to: `/assistant/${id}/tools` },
                { label: "Guardrails", to: `/assistant/${id}/guardrails` },
                { label: "Tests", to: `/assistant/${id}/tests` },
                { label: "Rollout", to: `/assistant/${id}/rollout` },
              ]}
            />
            <Split>
              <Section dense>
                <Panel title={"Audience"}>
                  <SettingRow label={"Commercial-CO"} note={"(86)"}>
                    <SettingCheck
                      ep={api.updateAssistantSettings}
                      params={{ assistantId: id }}
                      field="commercialCo"
                      value={d.settings?.commercialCo}
                      label={"Commercial-CO"}
                    />
                  </SettingRow>
                  <SettingRow label={"Commercial-Div4"} note={"(142)"}>
                    <SettingCheck
                      ep={api.updateAssistantSettings}
                      params={{ assistantId: id }}
                      field="commercialDiv4"
                      value={d.settings?.commercialDiv4}
                      label={"Commercial-Div4"}
                    />
                  </SettingRow>
                  <SettingRow label={"HR-CO"} note={"(38)"}>
                    <SettingCheck
                      ep={api.updateAssistantSettings}
                      params={{ assistantId: id }}
                      field="hrCo"
                      value={d.settings?.hrCo}
                      label={"HR-CO"}
                    />
                  </SettingRow>
                  <SettingRow label={"HR-Contract"} note={"(1,260)"}>
                    <SettingCheck
                      ep={api.updateAssistantSettings}
                      params={{ assistantId: id }}
                      field="hrContract"
                      value={d.settings?.hrContract}
                      label={"HR-Contract"}
                    />
                  </SettingRow>
                  <SettingRow label={"O&M-Div2"} note={"(214)"}>
                    <SettingCheck
                      ep={api.updateAssistantSettings}
                      params={{ assistantId: id }}
                      field="oMDiv2"
                      value={d.settings?.oMDiv2}
                      label={"O&M-Div2"}
                    />
                  </SettingRow>
                  <SettingRow label={"O&M-Field"} note={"(3,420)"}>
                    <SettingCheck
                      ep={api.updateAssistantSettings}
                      params={{ assistantId: id }}
                      field="oMField"
                      value={d.settings?.oMField}
                      label={"O&M-Field"}
                    />
                  </SettingRow>
                  <SettingRow label={"Revenue-Circle2"} note={"(96)"}>
                    <SettingCheck
                      ep={api.updateAssistantSettings}
                      params={{ assistantId: id }}
                      field="revenueCircle2"
                      value={d.settings?.revenueCircle2}
                      label={"Revenue-Circle2"}
                    />
                  </SettingRow>
                  <SettingRow label={"Finance-CO"} note={"(64)"}>
                    <SettingCheck
                      ep={api.updateAssistantSettings}
                      params={{ assistantId: id }}
                      field="financeCo"
                      value={d.settings?.financeCo}
                      label={"Finance-CO"}
                    />
                  </SettingRow>
                  <Inline>
                    <NavButton to={"/access/groups"} label={"All groups"} />
                    <NavButton to={"/access/tester"} label={"Check who can use it"} />
                  </Inline>
                </Panel>
              </Section>
              <Section dense>
                <Panel title={"Stage"}>
                  <ItemList items={d.stageItems} />
                  <ActionButton
                    ep={api.promoteNextStage}
                    params={{ assistantId: id }}
                    label={"Promote to next stage"}
                    variant="primary"
                  />
                  <Inline>{d.text ? <Text muted>{d.text}</Text> : null}</Inline>
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
