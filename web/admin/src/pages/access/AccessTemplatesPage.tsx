// Users & access › Access templates (/access/templates).
// Data: access.getTemplatesSummary, access.createTemplate.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, Columns, ItemList, Loadable, PageHeader, Panel, Section, Text } from "../../components";

export default function AccessTemplatesPage() {
  const summary = useApiQuery(api.getTemplatesSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Access templates"}
              subtitle={"Ready-made rules for how far up and across the organisation people can see."}
              actions={
                <>
                  <ActionButton ep={api.createTemplate} label={"New template"} variant="primary" />
                </>
              }
            />
            <Columns cols={3}>
              <Panel>
                <ItemList items={d.items} />
                <Text bold>{"Corporate office"}</Text>
                <Text muted>{"Sees corporate policies, circulars and their own department’s files"}</Text>
                <Text muted>{"Scope: Department + “All staff” documents"}</Text>
              </Panel>
              <Panel>
                <ItemList items={d.items2} />
                <Text bold>{"Circle"}</Text>
                <Text muted>{"Sees circle-level records for their circle and all policies"}</Text>
                <Text muted>{"Scope: Circle code from directory"}</Text>
              </Panel>
              <Panel>
                <ItemList items={d.items3} />
                <Text bold>{"Division"}</Text>
                <Text muted>{"Sees division records, route data and all policies"}</Text>
                <Text muted>{"Scope: Division code from directory"}</Text>
              </Panel>
              <Panel>
                <ItemList items={d.items4} />
                <Text bold>{"Sub-division"}</Text>
                <Text muted>{"Field manuals, SOPs and their own sub-division records"}</Text>
                <Text muted>{"Scope: Sub-division code"}</Text>
              </Panel>
              <Panel>
                <ItemList items={d.items5} />
                <Text bold>{"Confidential files"}</Text>
                <Text muted>{"Board papers, vigilance and HR cases: named people only"}</Text>
                <Text muted>{"Scope: Explicit ACL from file share"}</Text>
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
