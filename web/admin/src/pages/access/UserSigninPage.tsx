// User › signin (/user/:id/signin).
// Data: access.getUserSignin, access.signOutEverywhere3, access.suspend3, access.extendAccount, access.sendPasswordReset, access.resetSecondFactor, access.resendActivation, access.end.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Columns,
  Crumbs,
  Inline,
  ItemList,
  KeyValues,
  Loadable,
  PageHeader,
  PageTabs,
  Panel,
  Section,
  Text,
} from "../../components";

export default function UserSigninPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getUserSignin, { userId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Users & access", to: "/access/users" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={
                <>
                  <ActionButton ep={api.signOutEverywhere3} params={{ userId: id }} label={"Sign out everywhere"} />
                  <ActionButton ep={api.suspend3} params={{ userId: id }} label={"Suspend"} variant="danger" />
                  <ActionButton ep={api.extendAccount} params={{ userId: id }} label={"Extend account"} />
                </>
              }
            />
            <ItemList items={d.items} />
            <PageTabs
              tabs={[
                { label: "Overview", to: `/user/${id}/overview` },
                { label: "Effective access", to: `/user/${id}/access` },
                { label: "Sign-in & devices", to: `/user/${id}/signin` },
                { label: "Activity", to: `/user/${id}/activity` },
                { label: "History", to: `/user/${id}/history` },
              ]}
            />
            <Columns cols={2}>
              <Panel title={"How they sign in"}>
                <KeyValues items={d.howTheySignDetails} />
                <Inline>
                  <ActionButton ep={api.sendPasswordReset} params={{ userId: id }} label={"Send password reset"} />
                  <ActionButton ep={api.resetSecondFactor} params={{ userId: id }} label={"Reset second factor"} />
                  <ActionButton ep={api.resendActivation} params={{ userId: id }} label={"Resend activation"} />
                </Inline>
              </Panel>
              <Panel title={"Devices"}>
                <Inline>
                  <Text bold>{"Web · Chrome on Windows"}</Text>
                  <Text muted>{"Managed laptop now"}</Text>
                  <ActionButton ep={api.end} params={{ userId: id }} label={"End"} />
                </Inline>
                <Inline>
                  <Text bold>{"Mobile app · Android"}</Text>
                  <Text muted>{"Work profile Yesterday"}</Text>
                  <ActionButton ep={api.end} params={{ userId: id }} label={"End"} />
                </Inline>
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
