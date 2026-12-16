// Vendor › settings (/vendor/:id/settings).
// Data: access.getVendorSettings, access.updateVendorSettings2, access.invitePeople5, access.endAccess.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Crumbs,
  Inline,
  ItemList,
  Loadable,
  PageHeader,
  PageTabs,
  Panel,
  Section,
  SettingRow,
  SettingSelect,
  SettingSwitch,
  Text,
} from "../../components";

export default function VendorSettingsPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getVendorSettings, { vendorId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Users & access", to: "/access/vendors" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={
                <>
                  <ActionButton
                    ep={api.invitePeople5}
                    params={{ vendorId: id }}
                    label={"Invite people"}
                    variant="primary"
                  />
                </>
              }
            />
            <ItemList items={d.items} />
            <PageTabs
              tabs={[
                { label: "People", to: `/vendor/${id}/people`, badge: "3" },
                { label: "Access", to: `/vendor/${id}/access` },
                { label: "Activity", to: `/vendor/${id}/activity` },
                { label: "Settings", to: `/vendor/${id}/settings` },
              ]}
            />
            <Panel>
              <SettingRow label={"Sponsor"} note={"Responsible officer; reviews people every quarter"}>
                <SettingSelect
                  ep={api.updateVendorSettings2}
                  params={{ vendorId: id }}
                  field="sponsor"
                  value={d.settings?.sponsor}
                  label={"Sponsor"}
                  options={[
                    "Priya Sen",
                    "Arjun Kumar",
                    "Rina Mondal",
                    "Sourav Das",
                    "Neha Bose",
                    "Imran Sheikh",
                    "Ananya Ghosh",
                    "Vikram Rao",
                    "Meera Pillai",
                    "Tapas Dutta",
                    "Kavita Iyer",
                    "Rahul Verma",
                  ]}
                />
              </SettingRow>
              <Inline>{d.text ? <Text>{d.text}</Text> : null}</Inline>
              <Inline>{d.text2 ? <Text>{d.text2}</Text> : null}</Inline>
              <SettingRow label={"Terms at first sign-in"} note={"Non-disclosure and acceptable-use terms"}>
                <SettingSwitch
                  ep={api.updateVendorSettings2}
                  params={{ vendorId: id }}
                  field="termsFirstSign"
                  value={d.settings?.termsFirstSign}
                  label={"Terms at first sign-in"}
                />
              </SettingRow>
              <Inline>{d.text3 ? <Text>{d.text3}</Text> : null}</Inline>
            </Panel>
            <Panel title={"End access now"}>
              <Inline>{d.text4 ? <Text muted>{d.text4}</Text> : null}</Inline>
              <ActionButton ep={api.endAccess} params={{ vendorId: id }} label={"End access"} variant="danger" />
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
