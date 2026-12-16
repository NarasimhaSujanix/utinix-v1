// Vendor › access (/vendor/:id/access).
// Data: access.getVendorAccess, access.updateVendorSettings, access.invitePeople3, access.shareSomethingElse.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Crumbs,
  FilterSelect,
  ItemList,
  KeyValues,
  Loadable,
  PageHeader,
  PageTabs,
  Panel,
  Section,
  SettingRow,
  SettingSwitch,
  Split,
} from "../../components";

export default function VendorAccessPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getVendorAccess, { vendorId: id });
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
                    ep={api.invitePeople3}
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
                { label: "People", to: `/vendor/${id}/people`, badge: "1" },
                { label: "Access", to: `/vendor/${id}/access` },
                { label: "Activity", to: `/vendor/${id}/activity` },
                { label: "Settings", to: `/vendor/${id}/settings` },
              ]}
            />
            <Split>
              <Section dense>
                <Panel
                  title={"Package: Project collaboration"}
                  aside={
                    <>
                      <FilterSelect
                        label={"Access package"}
                        options={[
                          "Project collaboration",
                          "Support desk",
                          "Field operations",
                          "Auditor – read only",
                          "Application status",
                        ]}
                      />
                    </>
                  }
                >
                  <ItemList items={d.packageProjectCollaborationItems} />
                </Panel>
                <Panel title={"Shared with them"}>
                  <ItemList items={d.sharedThemItems} />
                  <ActionButton ep={api.shareSomethingElse} params={{ vendorId: id }} label={"Share something else"} />
                </Panel>
              </Section>
              <Section dense>
                <Panel title={"Safeguards"}>
                  <SettingRow label={"Second factor at every sign-in"}>
                    <SettingSwitch
                      ep={api.updateVendorSettings}
                      params={{ vendorId: id }}
                      field="secondFactorEverySign"
                      value={d.settings?.secondFactorEverySign}
                      label={"Second factor at every sign-in"}
                    />
                  </SettingRow>
                  <SettingRow label={"Vendor portal only, separate from the staff workspace"}>
                    <SettingSwitch
                      ep={api.updateVendorSettings}
                      params={{ vendorId: id }}
                      field="vendorPortalOnlySeparate"
                      value={d.settings?.vendorPortalOnlySeparate}
                      label={"Vendor portal only, separate from the staff workspace"}
                    />
                  </SettingRow>
                  <SettingRow label={"Watermark with name and time on every page"}>
                    <SettingSwitch
                      ep={api.updateVendorSettings}
                      params={{ vendorId: id }}
                      field="watermarkNameTimeEvery"
                      value={d.settings?.watermarkNameTimeEvery}
                      label={"Watermark with name and time on every page"}
                    />
                  </SettingRow>
                  <SettingRow label={"Downloads and copy-out blocked"}>
                    <SettingSwitch
                      ep={api.updateVendorSettings}
                      params={{ vendorId: id }}
                      field="downloadsCopyOutBlocked"
                      value={d.settings?.downloadsCopyOutBlocked}
                      label={"Downloads and copy-out blocked"}
                    />
                  </SettingRow>
                  <SettingRow label={"Allowed networks: their office IPs"}>
                    <SettingSwitch
                      ep={api.updateVendorSettings}
                      params={{ vendorId: id }}
                      field="allowedNetworksTheirOffice"
                      value={d.settings?.allowedNetworksTheirOffice}
                      label={"Allowed networks: their office IPs"}
                    />
                  </SettingRow>
                  <SettingRow label={"Mobile app"}>
                    <SettingSwitch
                      ep={api.updateVendorSettings}
                      params={{ vendorId: id }}
                      field="mobileApp"
                      value={d.settings?.mobileApp}
                      label={"Mobile app"}
                    />
                  </SettingRow>
                </Panel>
                <Panel title={"Limits"}>
                  <KeyValues items={d.limitsDetails} />
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
