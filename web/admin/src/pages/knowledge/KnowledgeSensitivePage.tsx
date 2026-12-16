// Knowledge › Sensitive content (/knowledge/sensitive).
// Data: knowledge.getSensitiveSummary, knowledge.updateSensitiveSettings, knowledge.listSensitive, knowledge.scanNow.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/knowledge";
import { useApiQuery } from "../../api/hooks";
import type { SensitiveRow } from "../../api/types/knowledge";
import type { Column } from "../../components";
import {
  ActionButton,
  DataTable,
  Heading,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  SettingRow,
  SettingSwitch,
  StatGrid,
} from "../../components";

const colsSensitive: Column<SensitiveRow>[] = [
  { label: "Document", width: "26%", render: (r) => <RichCell text={r.document} bold /> },
  { label: "Collection", width: "17%", render: (r) => <RichCell text={r.collection} /> },
  { label: "What was found", width: "20%", render: (r) => <RichCell text={r.wasFound} /> },
  { label: "Shared with", width: "13%", render: (r) => <RichCell text={r.shared} /> },
  { label: "Risk", width: "8%", render: (r) => <RichCell status={r.risk} /> },
  { label: "Status", width: "16%", render: (r) => <RichCell status={r.status} /> },
];

export default function KnowledgeSensitivePage() {
  const summary = useApiQuery(api.getSensitiveSummary);
  const qSensitive = useApiQuery(api.listSensitive);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Sensitive content"}
              subtitle={
                "Finds documents that hold personal or confidential data and are shared too widely – and hides them from answers until the owner fixes the source."
              }
              actions={
                <>
                  <ActionButton ep={api.scanNow} label={"Scan now"} />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qSensitive} columns={colsSensitive} />
            <Heading>{"Policies"}</Heading>
            <Panel>
              <SettingRow
                label={"Aadhaar or PAN in documents shared with more than one department"}
                note={"Auto-hide on detection"}
              >
                <SettingSwitch
                  ep={api.updateSensitiveSettings}
                  field="aadhaarPanDocumentsShared"
                  value={d.settings.aadhaarPanDocumentsShared}
                  label={"Aadhaar or PAN in documents shared with more than one department"}
                />
              </SettingRow>
              <SettingRow label={"Salary or pay data outside HR collections"} note={"Auto-hide on detection"}>
                <SettingSwitch
                  ep={api.updateSensitiveSettings}
                  field="salaryPayDataOutside"
                  value={d.settings.salaryPayDataOutside}
                  label={"Salary or pay data outside HR collections"}
                />
              </SettingRow>
              <SettingRow label={"Board papers outside the Secretariat"} note={"Auto-hide on detection"}>
                <SettingSwitch
                  ep={api.updateSensitiveSettings}
                  field="boardPapersOutsideSecretariat"
                  value={d.settings.boardPapersOutsideSecretariat}
                  label={"Board papers outside the Secretariat"}
                />
              </SettingRow>
              <SettingRow label={"Bulk consumer data (more than 100 consumer numbers)"} note={"Auto-hide on detection"}>
                <SettingSwitch
                  ep={api.updateSensitiveSettings}
                  field="bulkConsumerDataMore"
                  value={d.settings.bulkConsumerDataMore}
                  label={"Bulk consumer data (more than 100 consumer numbers)"}
                />
              </SettingRow>
              <SettingRow label={"Bank details in vendor documents"} note={"Auto-hide on detection"}>
                <SettingSwitch
                  ep={api.updateSensitiveSettings}
                  field="bankDetailsVendorDocuments"
                  value={d.settings.bankDetailsVendorDocuments}
                  label={"Bank details in vendor documents"}
                />
              </SettingRow>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
