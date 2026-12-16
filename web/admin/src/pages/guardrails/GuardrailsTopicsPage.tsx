// Guardrails › Topic rails (/guardrails/topics).
// Data: guardrails.getTopicsSummary, guardrails.edit.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, Columns, ItemList, Loadable, PageHeader, Panel, Section, Text } from "../../components";

export default function GuardrailsTopicsPage() {
  const summary = useApiQuery(api.getTopicsSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Topic rails"}
              subtitle={
                "Each assistant stays on its job. Off-topic or banned questions get a polite refusal you control."
              }
            />
            <Columns cols={2}>
              <Panel
                title={"HR Policy Assistant"}
                aside={
                  <>
                    <ActionButton ep={api.edit} label={"Edit"} />
                  </>
                }
              >
                <Text>{"Allowed topics"}</Text>
                <ItemList items={d.hrPolicyAssistantItems} />
                <Text>{"Blocked"}</Text>
                <ItemList items={d.hrPolicyAssistantItems2} />
                <Text>{"Refusal message"}</Text>
                <Panel>
                  <Text>
                    {
                      "I can help with HR rules and circulars. For questions about a specific person’s records, please contact the HR section."
                    }
                  </Text>
                </Panel>
              </Panel>
              <Panel
                title={"Bill Explainer"}
                aside={
                  <>
                    <ActionButton ep={api.edit} label={"Edit"} />
                  </>
                }
              >
                <Text>{"Allowed topics"}</Text>
                <ItemList items={d.billExplainerItems} />
                <Text>{"Blocked"}</Text>
                <ItemList items={d.billExplainerItems2} />
                <Text>{"Refusal message"}</Text>
                <Panel>
                  <Text>{"I can explain this bill. Decisions on waivers are made by the section officer."}</Text>
                </Panel>
              </Panel>
              <Panel
                title={"Safety and SOP Search"}
                aside={
                  <>
                    <ActionButton ep={api.edit} label={"Edit"} />
                  </>
                }
              >
                <Text>{"Allowed topics"}</Text>
                <ItemList items={d.safetySopSearchItems} />
                <Text>{"Blocked"}</Text>
                <ItemList items={d.safetySopSearchItems2} />
                <Text>{"Refusal message"}</Text>
                <Panel>
                  <Text>{"I can only share approved safety procedures. Never start work without a valid permit."}</Text>
                </Panel>
              </Panel>
              <Panel
                title={"Code Assistant"}
                aside={
                  <>
                    <ActionButton ep={api.edit} label={"Edit"} />
                  </>
                }
              >
                <Text>{"Allowed topics"}</Text>
                <ItemList items={d.codeAssistantItems} />
                <Text>{"Blocked"}</Text>
                <ItemList items={d.codeAssistantItems2} />
                <Text>{"Refusal message"}</Text>
                <Panel>
                  <Text>{"I can’t help with credentials. Use the secrets vault."}</Text>
                </Panel>
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
