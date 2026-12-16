// Testing & release › Playground (/quality/playground).
// Data: quality.getPlaygroundSummary, quality.updatePlaygroundSettings, quality.listLeaderboardBlindVotes30, quality.runBoth.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/quality";
import { useApiQuery } from "../../api/hooks";
import type { LeaderboardBlindVotes30Row } from "../../api/types/quality";
import type { Column } from "../../components";
import {
  ActionButton,
  Columns,
  DataTable,
  Field,
  Heading,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  SettingCheck,
  SettingInput,
  SettingRow,
  SettingSelect,
} from "../../components";

const colsLeaderboardBlindVotes30: Column<LeaderboardBlindVotes30Row>[] = [
  { label: "Configuration", width: "50%", render: (r) => <RichCell text={r.configuration} bold /> },
  { label: "Votes", width: "15%", align: "right", render: (r) => <RichCell text={r.votes} /> },
  { label: "Win rate", width: "35%", render: (r) => <RichCell note={r.winRate} pct={r.winRatePct} /> },
];

export default function QualityPlaygroundPage() {
  const summary = useApiQuery(api.getPlaygroundSummary);
  const qLeaderboardBlindVotes30 = useApiQuery(api.listLeaderboardBlindVotes30);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Playground"}
              subtitle={
                "Try a question against two models or two instruction versions side by side. Blind votes build a leaderboard."
              }
            />
            <Panel>
              <Field label={"Question"}>
                <SettingInput
                  ep={api.updatePlaygroundSettings}
                  field="question"
                  value={d.settings.question}
                  label={"Question"}
                />
              </Field>
              <Columns cols={2}>
                <Field label={"A"}>
                  <SettingSelect
                    ep={api.updatePlaygroundSettings}
                    field="a"
                    value={d.settings.a}
                    label={"A"}
                    options={[
                      "Reason v2.3 · Regulatory v1.4",
                      "Reason v2.4-rc · Regulatory v1.4",
                      "Swift v1.9 · Regulatory v1.4",
                    ]}
                  />
                </Field>
                <Field label={"B"}>
                  <SettingSelect
                    ep={api.updatePlaygroundSettings}
                    field="b"
                    value={d.settings.b}
                    label={"B"}
                    options={[
                      "Reason v2.4-rc · Regulatory v1.4",
                      "Reason v2.3 · Regulatory v1.5-draft",
                      "Swift v1.9 · Regulatory v1.4",
                    ]}
                  />
                </Field>
              </Columns>
              <SettingRow label={"Blind (hide which is which)"}>
                <SettingCheck
                  ep={api.updatePlaygroundSettings}
                  field="blindHideWhichWhich"
                  value={d.settings.blindHideWhichWhich}
                  label={"Blind (hide which is which)"}
                />
                <ActionButton ep={api.runBoth} label={"Run both"} variant="primary" />
              </SettingRow>
            </Panel>
            <Heading>{"Leaderboard (blind votes, 30 days)"}</Heading>
            <DataTable query={qLeaderboardBlindVotes30} columns={colsLeaderboardBlindVotes30} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
