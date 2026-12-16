// Settings › Edition & support (/settings/edition).
// Data: settings.getEditionSummary, settings.contactSupport, settings.askAboutSovereign.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/settings";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Columns,
  Inline,
  KeyValues,
  Loadable,
  PageHeader,
  Panel,
  Section,
  StatusChip,
  Text,
} from "../../components";

export default function SettingsEditionPage() {
  const summary = useApiQuery(api.getEditionSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Edition and support"}
              subtitle={
                "No per-user, per-question or per-GPU licence fee. You pay for implementation and an annual support subscription."
              }
            />
            <Columns cols={3}>
              <Panel title={"Launch"}>
                <Text muted>{"For a 90-day pilot"}</Text>
                <KeyValues items={d.launchDetails} />
              </Panel>
              <Panel
                title={"Enterprise"}
                aside={
                  <>
                    <StatusChip label={d.enterpriseBadge} />
                  </>
                }
              >
                <Text muted>{"Organisation-wide rollout"}</Text>
                <KeyValues items={d.enterpriseDetails} />
              </Panel>
              <Panel title={"Sovereign"}>
                <Text muted>{"Air-gapped and regulated sites"}</Text>
                <KeyValues items={d.sovereignDetails} />
              </Panel>
            </Columns>
            <Panel>
              <KeyValues items={d.detailsDetails} />
              <Inline>
                <ActionButton ep={api.contactSupport} label={"Contact support"} />
                <ActionButton ep={api.askAboutSovereign} label={"Ask about Sovereign"} />
              </Inline>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
