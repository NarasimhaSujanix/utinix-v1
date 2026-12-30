// AI gateway › Policies (/gateway/policies): limits and rules on every call, whichever app sends it.
// Sovereign mode is shown locked: changing it needs two security admins, not this page.
// Data: gateway.getGatewayPolicies, gateway.updateGatewayPolicies.
import * as api from "../../api/endpoints/gateway";
import { useApiQuery } from "../../api/hooks";
import { Loadable, PageHeader, Panel, Section, SettingInput, SettingRow, SettingSelect, SettingSwitch, StatusChip } from "../../components";

export default function GatewayPoliciesPage() {
  const q = useApiQuery(api.getGatewayPolicies);
  const p = { ep: api.updateGatewayPolicies };
  return (
    <Section>
      <PageHeader title="Gateway policies" subtitle="Limits and rules applied to every call, whichever app sends it." />
      <Loadable query={q}>
        {(d) => (
          <Panel outlined>
            {d.outsideModels?.length ? (
              <SettingRow label="Sovereign mode" note={`Off: outside models allowed (${d.outsideModels.join(", ")}) for the interim, ADR 0030. Switched by the lead on the server.`}><StatusChip label="Off" tone="warn" /></SettingRow>
            ) : (
              <SettingRow label="Sovereign mode" note="External AI providers are disabled. Changing this needs two security admins."><StatusChip label="Locked on" tone="sec" /></SettingRow>
            )}
            <SettingRow label="Per-user rate limit" note="Requests per minute"><SettingInput {...p} field="perUserRate" label="Per-user rate limit" value={String(d.perUserRate)} /></SettingRow>
            <SettingRow label="Maximum tokens per request"><SettingInput {...p} field="maxTokens" label="Maximum tokens" value={String(d.maxTokens)} /></SettingRow>
            <SettingRow label="Store prompts in the request log" note="Masked by Shield before storage"><SettingSelect {...p} field="storePrompts" label="Store prompts" value={d.storePrompts} options={["Masked", "Metadata only", "Off"]} /></SettingRow>
            <SettingRow label="Keep request log for" note="CERT-In requires at least 180 days"><SettingSelect {...p} field="retention" label="Retention" value={d.retention} options={["180 days", "1 year", "2 years"]} /></SettingRow>
            {d.blockUnknownApps === undefined ? null : <SettingRow label="Block requests from unknown apps" note="Only apps with a key may call the gateway"><SettingSwitch {...p} field="blockUnknownApps" label="Block unknown apps" value={d.blockUnknownApps} /></SettingRow>}
            {d.ipAllowlist === undefined ? null : <SettingRow label="IP allowlist" note="Only these internal ranges may reach the gateway"><SettingInput {...p} field="ipAllowlist" label="IP allowlist" value={d.ipAllowlist} /></SettingRow>}
            <SettingRow label="Maximum request size" note="Protects the gateway from runaway payloads"><SettingSelect {...p} field="maxRequestSize" label="Maximum request size" value={d.maxRequestSize} options={["10 MB", "25 MB", "50 MB"]} /></SettingRow>
            {d.defaultProfile === undefined ? null : <SettingRow label="Default guardrail profile for API apps" note="Apps can be given a stricter profile on their key"><SettingSelect {...p} field="defaultProfile" label="Default profile" value={d.defaultProfile} options={["Standard (staff)", "Strict (consumer-facing)"]} /></SettingRow>}
          </Panel>
        )}
      </Loadable>
    </Section>
  );
}
