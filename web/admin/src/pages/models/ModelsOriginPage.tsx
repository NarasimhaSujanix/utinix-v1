// Models & GPUs › Origin policy (/models/origin).
// Data: models.getOriginSummary, models.updateOriginSettings, models.listPublisherOrigins.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/models";
import { useApiQuery } from "../../api/hooks";
import type { PublisherOriginsRow } from "../../api/types/models";
import type { Column } from "../../components";
import {
  DataTable,
  Heading,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  SettingRow,
  SettingSwitch,
} from "../../components";

const colsPublisherOrigins: Column<PublisherOriginsRow>[] = [
  { label: "Origin", width: "40%", render: (r) => <RichCell text={r.origin} /> },
  { label: "Policy", width: "30%", render: (r) => <RichCell status={r.policy} /> },
  { label: "Models in register", width: "30%", align: "right", render: (r) => <RichCell text={r.modelsRegister} /> },
];

export default function ModelsOriginPage() {
  const summary = useApiQuery(api.getOriginSummary);
  const qPublisherOrigins = useApiQuery(api.listPublisherOrigins);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Origin policy"}
              subtitle={"Exclude models by publisher country in one setting. Only approved origins can be registered."}
            />
            <Panel>
              <SettingRow
                label={"Only allow models from approved origins"}
                note={"Models from excluded countries cannot be added to the register"}
              >
                <SettingSwitch
                  ep={api.updateOriginSettings}
                  field="onlyAllowModelsApproved"
                  value={d.settings.onlyAllowModelsApproved}
                  label={"Only allow models from approved origins"}
                />
              </SettingRow>
              <SettingRow
                label={"Require a signed package and malware scan"}
                note={"Before any model reaches the mirror"}
              >
                <SettingSwitch
                  ep={api.updateOriginSettings}
                  field="requireSignedPackageMalware"
                  value={d.settings.requireSignedPackageMalware}
                  label={"Require a signed package and malware scan"}
                />
              </SettingRow>
              <SettingRow
                label={"Re-test after every model upgrade"}
                note={"Upgrades are a configuration change followed by a Proof run"}
              >
                <SettingSwitch
                  ep={api.updateOriginSettings}
                  field="reTestAfterEvery"
                  value={d.settings.reTestAfterEvery}
                  label={"Re-test after every model upgrade"}
                />
              </SettingRow>
            </Panel>
            <Heading>{"Publisher origins"}</Heading>
            <DataTable query={qPublisherOrigins} columns={colsPublisherOrigins} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
