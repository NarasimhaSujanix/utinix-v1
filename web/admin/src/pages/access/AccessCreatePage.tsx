// Users & access › Create & onboard (/access/create).
// Data: access.getCreateSummary, access.updateCreateSettings, access.importManyCsv, access.n1, access.n2Details, access.n3Access, access.n4Sign, access.n5Review, access.nextDetails.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Inline,
  Loadable,
  NavLink,
  PageHeader,
  Panel,
  Section,
  SettingCheck,
  Text,
} from "../../components";

export default function AccessCreatePage() {
  const summary = useApiQuery(api.getCreateSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Create & onboard"}
              subtitle={"Add a person who has no directory or SSO account. They get a Utinix account managed here."}
              actions={
                <>
                  <ActionButton ep={api.importManyCsv} label={"Import many from CSV"} />
                </>
              }
            />
            <Inline>
              <ActionButton ep={api.n1} label={"1 Who"} />
              <ActionButton ep={api.n2Details} label={"2 Details"} />
              <ActionButton ep={api.n3Access} label={"3 Access"} />
              <ActionButton ep={api.n4Sign} label={"4 Sign-in"} />
              <ActionButton ep={api.n5Review} label={"5 Review"} />
            </Inline>
            <Panel>
              <Inline>
                <Text muted>
                  {
                    "Most staff arrive automatically from the directory. Create a local account only for people who have no office account. Vendor companies and consumers are set up under"
                  }
                </Text>
                <NavLink to={"/access/vendors"}>{"External users"}</NavLink>
                <Text muted>{"."}</Text>
              </Inline>
              <Panel>
                <SettingCheck ep={api.updateCreateSettings} field="option" value={d.settings.option} label={"Option"} />
                <Inline>
                  <Text bold>{"Staff without an office account"}</Text>
                  <Text muted>
                    {"Field staff, new joiners before IT creates their account, offices not yet on the directory."}
                  </Text>
                </Inline>
              </Panel>
              <Panel>
                <SettingCheck
                  ep={api.updateCreateSettings}
                  field="option2"
                  value={d.settings.option2}
                  label={"Option"}
                />
                <Inline>
                  <Text bold>{"Contract or outsourced staff"}</Text>
                  <Text muted>
                    {
                      "Meter readers, data-entry operators, call-centre agents from an agency. Needs a sponsor and an end date."
                    }
                  </Text>
                </Inline>
              </Panel>
              <Panel>
                <SettingCheck
                  ep={api.updateCreateSettings}
                  field="option3"
                  value={d.settings.option3}
                  label={"Option"}
                />
                <Inline>
                  <Text bold>{"Consultant or re-engaged officer"}</Text>
                  <Text muted>{"Individuals on a fixed-term engagement. Needs a sponsor and an end date."}</Text>
                </Inline>
              </Panel>
            </Panel>
            <ActionButton ep={api.nextDetails} label={"Next: Details"} variant="primary" />
          </>
        )}
      </Loadable>
    </Section>
  );
}
