// Models & GPUs › Capacity planner (/models/capacity).
// Data: models.getCapacitySummary, models.updateCapacitySettings, models.sendInfrastructure.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/models";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  BarChart,
  Field,
  Inline,
  Loadable,
  PageHeader,
  Panel,
  Section,
  SettingSlider,
  Split,
  Text,
} from "../../components";

export default function ModelsCapacityPage() {
  const summary = useApiQuery(api.getCapacitySummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Capacity planner"}
              subtitle={
                "Warns before a server saturates. Sized profiles map users and model tier to a tested GPU setting."
              }
            />
            <Split>
              <Section dense>
                <Panel title={"Plan"}>
                  <Field label={"Active users at peak: 1,200"}>
                    <SettingSlider
                      ep={api.updateCapacitySettings}
                      field="activeUsersPeak1"
                      value={d.settings.activeUsersPeak1}
                      label={"Active users at peak: 1,200"}
                      min={100}
                      max={5000}
                    />
                  </Field>
                  <Field label={"Share using Reason: 60%"}>
                    <SettingSlider
                      ep={api.updateCapacitySettings}
                      field="shareUsingReason60"
                      value={d.settings.shareUsingReason60}
                      label={"Share using Reason: 60%"}
                      min={10}
                      max={100}
                    />
                  </Field>
                  <Field label={"Voice users: 150"}>
                    <SettingSlider
                      ep={api.updateCapacitySettings}
                      field="voiceUsers150"
                      value={d.settings.voiceUsers150}
                      label={"Voice users: 150"}
                      min={0}
                      max={1500}
                    />
                  </Field>
                </Panel>
              </Section>
              <Section dense>
                <Panel title={"Recommendation"}>
                  <Inline>
                    <Text muted>{"Profile"}</Text>
                    <Text>{"M"}</Text>
                    <Text muted>{"80 GB GPUs (Reason)"}</Text>
                    <Text>{"4"}</Text>
                    <Text muted>{"48 GB GPUs (Swift, search, voice)"}</Text>
                    <Text>{"4"}</Text>
                  </Inline>
                  <Text muted>
                    {"You have 4 × 80 GB and 4 × 48 GB serving now. Current pools cover this load with headroom."}
                  </Text>
                  <ActionButton ep={api.sendInfrastructure} label={"Send to infrastructure"} />
                </Panel>
              </Section>
            </Split>
            <Panel
              title={"Forecast peak load"}
              aside={
                <>
                  <Text muted>{"next 8 weeks · month-end billing spikes"}</Text>
                </>
              }
            >
              <BarChart series={d.forecastPeakLoadSeries} />
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
