// Users & access › Feature permissions (/access/features).
// Data: access.listFeatures, access.updateFeature, access.listModelAccess, access.updateModelAcces, access.previewPersonAccess, access.save.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { FeaturesRow, ModelAccessRow } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  Callout,
  DataTable,
  Heading,
  PageHeader,
  RichCell,
  Section,
  SettingCheck,
  Text,
} from "../../components";

const colsFeatures: Column<FeaturesRow>[] = [
  { label: "Feature", width: "28%", render: (r) => <RichCell text={r.feature} /> },
  {
    label: "All staff (default)",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateFeature}
        params={{ id: r.id }}
        field="staffDefault"
        value={r.staffDefault}
        label={"All staff (default)"}
      />
    ),
  },
  {
    label: "Commercial-CO",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateFeature}
        params={{ id: r.id }}
        field="commercialCo"
        value={r.commercialCo}
        label={"Commercial-CO"}
      />
    ),
  },
  {
    label: "HR-CO",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck ep={api.updateFeature} params={{ id: r.id }} field="hrCo" value={r.hrCo} label={"HR-CO"} />
    ),
  },
  {
    label: "O&M-Field",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateFeature}
        params={{ id: r.id }}
        field="oMField"
        value={r.oMField}
        label={"O&M-Field"}
      />
    ),
  },
  {
    label: "CC-Agents",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateFeature}
        params={{ id: r.id }}
        field="ccAgents"
        value={r.ccAgents}
        label={"CC-Agents"}
      />
    ),
  },
  {
    label: "IT-Platform",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateFeature}
        params={{ id: r.id }}
        field="platform"
        value={r.platform}
        label={"IT-Platform"}
      />
    ),
  },
];

const colsModelAccess: Column<ModelAccessRow>[] = [
  { label: "Model", width: "28%", render: (r) => <RichCell text={r.model} /> },
  {
    label: "All staff (default)",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateModelAcces}
        params={{ id: r.id }}
        field="staffDefault"
        value={r.staffDefault}
        label={"All staff (default)"}
      />
    ),
  },
  {
    label: "Commercial-CO",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateModelAcces}
        params={{ id: r.id }}
        field="commercialCo"
        value={r.commercialCo}
        label={"Commercial-CO"}
      />
    ),
  },
  {
    label: "HR-CO",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck ep={api.updateModelAcces} params={{ id: r.id }} field="hrCo" value={r.hrCo} label={"HR-CO"} />
    ),
  },
  {
    label: "O&M-Field",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateModelAcces}
        params={{ id: r.id }}
        field="oMField"
        value={r.oMField}
        label={"O&M-Field"}
      />
    ),
  },
  {
    label: "CC-Agents",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateModelAcces}
        params={{ id: r.id }}
        field="ccAgents"
        value={r.ccAgents}
        label={"CC-Agents"}
      />
    ),
  },
  {
    label: "IT-Platform",
    width: "12%",
    align: "right",
    render: (r) => (
      <SettingCheck
        ep={api.updateModelAcces}
        params={{ id: r.id }}
        field="platform"
        value={r.platform}
        label={"IT-Platform"}
      />
    ),
  },
];

export default function AccessFeaturesPage() {
  const qFeatures = useApiQuery(api.listFeatures);
  const qModelAccess = useApiQuery(api.listModelAccess);
  return (
    <Section>
      <PageHeader
        title={"Feature permissions"}
        subtitle={
          "What each group can do in the workspace. Permissions add up: a person gets everything any of their groups allows."
        }
        actions={
          <>
            <ActionButton ep={api.previewPersonAccess} label={"Preview a person’s access"} />
            <ActionButton ep={api.save} label={"Save"} variant="primary" />
          </>
        }
      />
      <DataTable query={qFeatures} columns={colsFeatures} />
      <Heading>{"Model access"}</Heading>
      <DataTable query={qModelAccess} columns={colsModelAccess} />
      <Callout>
        <Text>
          {
            "Assistants that staff build stay private until an assistant moderator approves publishing. Write actions always need the person’s own approval, whatever their group."
          }
        </Text>
      </Callout>
    </Section>
  );
}
