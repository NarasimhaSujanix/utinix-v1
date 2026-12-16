// AI gateway › Gateway policies (/gateway/policies).
// Data: gateway.getPoliciesSummary, gateway.updatePoliciesSettings.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/gateway";
import { useApiQuery } from "../../api/hooks";
import {
  ItemList,
  Loadable,
  PageHeader,
  Panel,
  Section,
  SettingInput,
  SettingRow,
  SettingSelect,
  SettingSwitch,
} from "../../components";

export default function GatewayPoliciesPage() {
  const summary = useApiQuery(api.getPoliciesSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Gateway policies"}
              subtitle={"Limits and rules applied to every call, whichever app sends it."}
            />
            <Panel>
              <ItemList items={d.items} />
              <SettingRow label={"Per-user rate limit"} note={"Requests per minute"}>
                <SettingInput
                  ep={api.updatePoliciesSettings}
                  field="perUserRateLimit"
                  value={d.settings.perUserRateLimit}
                  label={"Per-user rate limit"}
                />
              </SettingRow>
              <SettingRow label={"Maximum tokens per request"}>
                <SettingInput
                  ep={api.updatePoliciesSettings}
                  field="maximumTokensPerRequest"
                  value={d.settings.maximumTokensPerRequest}
                  label={"Maximum tokens per request"}
                />
              </SettingRow>
              <SettingRow label={"Store prompts in the request log"} note={"Masked by Shield before storage"}>
                <SettingSelect
                  ep={api.updatePoliciesSettings}
                  field="storePromptsRequestLog"
                  value={d.settings.storePromptsRequestLog}
                  label={"Store prompts in the request log"}
                  options={["Masked", "Metadata only", "Off"]}
                />
              </SettingRow>
              <SettingRow label={"Keep request log for"} note={"CERT-In requires at least 180 days"}>
                <SettingSelect
                  ep={api.updatePoliciesSettings}
                  field="keepRequestLog"
                  value={d.settings.keepRequestLog}
                  label={"Keep request log for"}
                  options={["180 days", "1 year", "2 years"]}
                />
              </SettingRow>
              <SettingRow label={"Block requests from unknown apps"} note={"Only apps with a key may call the gateway"}>
                <SettingSwitch
                  ep={api.updatePoliciesSettings}
                  field="blockRequestsUnknownApps"
                  value={d.settings.blockRequestsUnknownApps}
                  label={"Block requests from unknown apps"}
                />
              </SettingRow>
              <SettingRow label={"IP allowlist"} note={"Only these internal ranges may reach the gateway"}>
                <SettingInput
                  ep={api.updatePoliciesSettings}
                  field="ipAllowlist"
                  value={d.settings.ipAllowlist}
                  label={"IP allowlist"}
                />
              </SettingRow>
              <SettingRow label={"Maximum request size"} note={"Protects the gateway from runaway payloads"}>
                <SettingSelect
                  ep={api.updatePoliciesSettings}
                  field="maximumRequestSize"
                  value={d.settings.maximumRequestSize}
                  label={"Maximum request size"}
                  options={["10 MB", "25 MB", "50 MB"]}
                />
              </SettingRow>
              <SettingRow
                label={"Default guardrail profile for API apps"}
                note={"Apps can be given a stricter profile on their key"}
              >
                <SettingSelect
                  ep={api.updatePoliciesSettings}
                  field="defaultGuardrailProfileApi"
                  value={d.settings.defaultGuardrailProfileApi}
                  label={"Default guardrail profile for API apps"}
                  options={["Standard (staff)", "Strict (consumer-facing)"]}
                />
              </SettingRow>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
