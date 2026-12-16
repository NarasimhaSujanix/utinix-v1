// Assistants › Library (/assistants).
// Data: assistants.getLibrarySummary, assistants.updateLibrarySettings, assistants.listLibrary, assistants.createAssistant.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/assistants";
import { useApiQuery } from "../../api/hooks";
import type { LibraryRow } from "../../api/types/assistants";
import type { Column } from "../../components";
import {
  ActionButton,
  Columns,
  DataTable,
  HealthDot,
  Loadable,
  PageHeader,
  PageTabs,
  Panel,
  RichCell,
  Section,
  SettingInput,
  SettingRow,
  SettingSelect,
  Text,
} from "../../components";

const colsLibrary: Column<LibraryRow>[] = [
  {
    label: "Assistant",
    width: "30%",
    render: (r) => <RichCell text={r.assistant} note={r.assistantNote} to={r.to} bold />,
  },
  { label: "Department", width: "13%", render: (r) => <RichCell text={r.department} /> },
  { label: "Owner", width: "17%", render: (r) => <RichCell text={r.owner} person={r.owner} to={r.ownerLink} /> },
  { label: "Last changed", width: "12%", render: (r) => <RichCell text={r.lastChanged} /> },
  { label: "Users (30d)", width: "9%", align: "right", render: (r) => <RichCell text={r.users30d} /> },
  { label: "Test score", width: "9%", align: "right", render: (r) => <RichCell text={r.testScore} /> },
  { label: "Status", width: "10%", render: (r) => <RichCell status={r.status} /> },
];

export default function AssistantsLibraryPage() {
  const summary = useApiQuery(api.getLibrarySummary);
  const qLibrary = useApiQuery(api.listLibrary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Assistants"}
              subtitle={
                "Ready-made assistants by stage and department. Each has a named owner who keeps its knowledge up to date from the workspace."
              }
              actions={
                <>
                  <ActionButton ep={api.createAssistant} label={"New assistant"} variant="primary" />
                </>
              }
            />
            <PageTabs
              tabs={[
                { label: "Library", to: "/assistants" },
                { label: "Staff-built", to: "/assistants/staff", badge: "6" },
                { label: "Owner changes", to: "/assistants/owners", badge: "3" },
              ]}
            />
            <Columns cols={4}>
              <Panel
                title={"Live"}
                aside={
                  <>
                    <HealthDot tone="ok" />
                    <Text bold>{"8"}</Text>
                  </>
                }
              >
                <Text muted>{"In use by their audience"}</Text>
              </Panel>
              <Panel
                title={"Pilot"}
                aside={
                  <>
                    <HealthDot tone="sec" />
                    <Text bold>{"4"}</Text>
                  </>
                }
              >
                <Text muted>{"Open to a small group first"}</Text>
              </Panel>
              <Panel
                title={"In testing"}
                aside={
                  <>
                    <HealthDot tone="warn" />
                    <Text bold>{"5"}</Text>
                  </>
                }
              >
                <Text muted>{"Being checked against test sets"}</Text>
              </Panel>
              <Panel
                title={"Not started"}
                aside={
                  <>
                    <HealthDot tone="mut" />
                    <Text bold>{"3"}</Text>
                  </>
                }
              >
                <Text muted>{"Planned, not yet built"}</Text>
              </Panel>
            </Columns>
            <SettingRow label={"20 of 20"}>
              <SettingInput
                ep={api.updateLibrarySettings}
                field="n2020"
                value={d.settings.n2020}
                label={"20 of 20"}
                placeholder={"Search name, purpose or owner"}
              />
              <SettingSelect
                ep={api.updateLibrarySettings}
                field="n20202"
                value={d.settings.n20202}
                label={"20 of 20 2"}
                options={[
                  "All departments",
                  "Human Resources",
                  "Operations",
                  "Commercial",
                  "Legal",
                  "Customer Care",
                  "Administration",
                  "IT",
                  "Procurement",
                  "Finance",
                  "Safety",
                ]}
              />
            </SettingRow>
            <DataTable query={qLibrary} columns={colsLibrary} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
