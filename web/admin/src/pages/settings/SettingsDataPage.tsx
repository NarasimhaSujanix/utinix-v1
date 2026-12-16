// Settings › Data & privacy (/settings/data).
// Data: settings.getDataSummary, settings.updateDataSettings, settings.listRetention, settings.updateRetention, settings.listLegalHolds, settings.listPersonalDataRequestsDpdp, settings.createHold, settings.requestSearch, settings.erasePersonData.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/settings";
import { useApiQuery } from "../../api/hooks";
import type { LegalHoldsRow, PersonalDataRequestsDpdpRow, RetentionRow } from "../../api/types/settings";
import type { Column } from "../../components";
import {
  ActionButton,
  Columns,
  DataTable,
  Field,
  Heading,
  Inline,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  SettingInput,
  SettingSelect,
  StatusChip,
  Text,
} from "../../components";

const colsRetention: Column<RetentionRow>[] = [
  { label: "Data", width: "34%", render: (r) => <RichCell text={r.data} bold /> },
  {
    label: "Keep for",
    width: "22%",
    render: (r) => (
      <SettingSelect
        ep={api.updateRetention}
        params={{ id: r.id }}
        field="keep"
        value={r.keep}
        label={"Keep for"}
        options={["Archive after 90 days", "30 days", "1 year"]}
      />
    ),
  },
  { label: "Why", width: "44%", render: (r) => <RichCell note={r.why} /> },
];

const colsLegalHolds: Column<LegalHoldsRow>[] = [
  { label: "Hold", width: "36%", render: (r) => <RichCell text={r.hold} bold /> },
  { label: "Covers", width: "22%", render: (r) => <RichCell text={r.covers} /> },
  { label: "Since", width: "18%", render: (r) => <RichCell text={r.since} /> },
  { label: "Requested by", width: "24%", render: (r) => <RichCell text={r.requested} /> },
];

const colsPersonalDataRequestsDpdp: Column<PersonalDataRequestsDpdpRow>[] = [
  { label: "Request", width: "14%", render: (r) => <RichCell text={r.request} code /> },
  { label: "Type", width: "12%", render: (r) => <RichCell text={r.type} /> },
  { label: "From", width: "30%", render: (r) => <RichCell text={r.from} /> },
  { label: "Received", width: "14%", render: (r) => <RichCell text={r.received} /> },
  { label: "Due", width: "14%", render: (r) => <RichCell text={r.due} /> },
  { label: "Status", width: "16%", render: (r) => <RichCell status={r.status} /> },
];

export default function SettingsDataPage() {
  const summary = useApiQuery(api.getDataSummary);
  const qRetention = useApiQuery(api.listRetention);
  const qLegalHolds = useApiQuery(api.listLegalHolds);
  const qPersonalDataRequestsDpdp = useApiQuery(api.listPersonalDataRequestsDpdp);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Data and privacy"}
              subtitle={"Retention, legal holds, eDiscovery and DPDP requests. All data stays in India."}
              actions={
                <>
                  <StatusChip label={"Data in India only"} />
                </>
              }
            />
            <Heading>{"Retention"}</Heading>
            <DataTable query={qRetention} columns={colsRetention} />
            <Heading
              aside={
                <>
                  <ActionButton ep={api.createHold} label={"New hold"} />
                </>
              }
            >
              {"Legal holds"}
            </Heading>
            <DataTable query={qLegalHolds} columns={colsLegalHolds} />
            <Panel title={"eDiscovery search"}>
              <Columns cols={3}>
                <Field label={"People or group"}>
                  <SettingInput
                    ep={api.updateDataSettings}
                    field="peopleGroup"
                    value={d.settings.peopleGroup}
                    label={"People or group"}
                    placeholder={"e.g. Procurement-CO"}
                  />
                </Field>
                <Field label={"Keywords"}>
                  <SettingInput
                    ep={api.updateDataSettings}
                    field="keywords"
                    value={d.settings.keywords}
                    label={"Keywords"}
                    placeholder={"e.g. TD-77"}
                  />
                </Field>
                <Field label={"Dates"}>
                  <SettingSelect
                    ep={api.updateDataSettings}
                    field="dates"
                    value={d.settings.dates}
                    label={"Dates"}
                    options={["Last 90 days", "Last 180 days"]}
                  />
                </Field>
              </Columns>
              <Inline>
                <Text muted>
                  {"Searches chats, files and tool calls. Needs two approvers; every search is logged."}
                </Text>
                <ActionButton ep={api.requestSearch} label={"Request search"} variant="primary" />
              </Inline>
            </Panel>
            <Heading>{"Personal data requests (DPDP)"}</Heading>
            <DataTable query={qPersonalDataRequestsDpdp} columns={colsPersonalDataRequestsDpdp} />
            <ActionButton ep={api.erasePersonData} label={"Erase a person’s data"} variant="danger" />
          </>
        )}
      </Loadable>
    </Section>
  );
}
