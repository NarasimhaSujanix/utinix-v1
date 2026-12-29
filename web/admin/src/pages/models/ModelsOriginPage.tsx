// Models & GPUs › Origin policy (/models/origin): only approved publisher origins reach the register.
// View only: the security team changes the policy through the change process with two approvers.
// Data: models.getOriginPolicy.
import * as api from "../../api/endpoints/models";
import { useApiQuery } from "../../api/hooks";
import { Heading, Loadable, PageHeader, Panel, RowTable, Section, SettingRow, StatusChip, ViewOnly } from "../../components";

const OnOff = ({ on }: { on: boolean }) => <StatusChip label={on ? "On" : "Off"} tone={on ? "ok" : "mut"} />;

export default function ModelsOriginPage() {
  const q = useApiQuery(api.getOriginPolicy);
  return (
    <Section>
      <PageHeader title="Origin policy" subtitle="Models are allowed by publisher country. Only approved origins can reach the register." />
      <ViewOnly>View only. The origin policy is set by your security team and changed only through the change process with two approvers.</ViewOnly>
      <Loadable query={q}>
        {(d) => (
          <>
            <Panel outlined>
              <SettingRow label="Only models from approved origins" note="Models from excluded countries cannot be added to the register"><OnOff on={d.approvedOnly} /></SettingRow>
              <SettingRow label="Signed package and malware scan" note="Before any model reaches your internal mirror"><OnOff on={d.signedPackages} /></SettingRow>
              <SettingRow label="Re-test after every model upgrade" note="An upgrade is a configuration change followed by a Proof run"><OnOff on={d.retestOnUpgrade} /></SettingRow>
            </Panel>
            <Heading>Publisher origins</Heading>
            <RowTable
              rows={d.origins}
              columns={[
                { label: "Origin", width: "40%", render: (o) => o.origin },
                { label: "Policy", width: "30%", render: (o) => <StatusChip label={o.policy} tone={o.policy === "Allow" ? "ok" : "err"} /> },
                { label: "Models in register", width: "30%", align: "right", render: (o) => o.models },
              ]}
            />
          </>
        )}
      </Loadable>
    </Section>
  );
}
