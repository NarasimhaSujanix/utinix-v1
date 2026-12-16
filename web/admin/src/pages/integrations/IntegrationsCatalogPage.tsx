// Integrations › Catalog (149) (/integrations/catalog).
// Data: integrations.getCatalogSummary.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/integrations";
import { useApiQuery } from "../../api/hooks";
import {
  Columns,
  FilterSelect,
  Heading,
  Inline,
  ItemList,
  Loadable,
  NavButton,
  PageHeader,
  Panel,
  SearchBox,
  Section,
  Text,
} from "../../components";

export default function IntegrationsCatalogPage() {
  const summary = useApiQuery(api.getCatalogSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Connector catalog"}
              subtitle={
                "149 connectors in 17 categories – sign-in, files, email, chat, ITSM, HR, ERP, CRM, data, security and utility systems."
              }
              actions={
                <>
                  <NavButton to={"/integrations/custom"} label={"Build a custom connector"} />
                </>
              }
            />
            <Inline>
              <SearchBox placeholder={"Search 149 connectors"} />
              <FilterSelect
                label={"Category"}
                options={[
                  "All",
                  "Identity and access",
                  "Files and storage",
                  "Document and records management",
                  "Email and calendar",
                  "Chat, meetings and collaboration",
                  "IT service and support",
                  "HR and payroll",
                  "ERP and finance",
                  "Procurement, contracts and signatures",
                  "CRM and contact centre",
                  "Utility operations and billing",
                  "Databases and analytics",
                  "Engineering and code",
                  "Security and monitoring",
                  "Messaging and notifications",
                  "Payments and public digital services",
                  "Cloud platforms",
                ]}
              />
            </Inline>
            <ItemList items={d.items} />
            <Heading
              aside={
                <>
                  <Text muted>
                    {"Sign in with the accounts staff already have, and keep users and groups in step."}
                  </Text>
                </>
              }
            >
              {"Identity and access 11"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.identityAccess11Items} />
                <Text bold>{"Microsoft Active Directory"}</Text>
                <ItemList items={d.identityAccess11Items2} />
              </Panel>
              <Panel>
                <ItemList items={d.identityAccess11Items3} />
                <Text bold>{"Microsoft Entra ID"}</Text>
                <ItemList items={d.identityAccess11Items4} />
              </Panel>
              <Panel>
                <ItemList items={d.identityAccess11Items5} />
                <Text bold>{"Any LDAP directory"}</Text>
                <ItemList items={d.identityAccess11Items6} />
              </Panel>
              <Panel>
                <ItemList items={d.identityAccess11Items7} />
                <Text bold>{"Google Workspace"}</Text>
                <ItemList items={d.identityAccess11Items8} />
              </Panel>
              <Panel>
                <ItemList items={d.identityAccess11Items9} />
                <Text bold>{"Okta"}</Text>
                <ItemList items={d.identityAccess11Items10} />
              </Panel>
              <Panel>
                <ItemList items={d.identityAccess11Items11} />
                <Text bold>{"Ping Identity"}</Text>
                <ItemList items={d.identityAccess11Items12} />
              </Panel>
              <Panel>
                <ItemList items={d.identityAccess11Items13} />
                <Text bold>{"OneLogin"}</Text>
                <ItemList items={d.identityAccess11Items14} />
              </Panel>
              <Panel>
                <ItemList items={d.identityAccess11Items15} />
                <Text bold>{"Any SAML 2.0 provider"}</Text>
                <ItemList items={d.identityAccess11Items16} />
              </Panel>
              <Panel>
                <ItemList items={d.identityAccess11Items17} />
                <Text bold>{"Any OpenID Connect provider"}</Text>
                <ItemList items={d.identityAccess11Items18} />
              </Panel>
              <Panel>
                <ItemList items={d.identityAccess11Items19} />
                <Text bold>{"SCIM 2.0 provisioning"}</Text>
                <ItemList items={d.identityAccess11Items20} />
              </Panel>
              <Panel>
                <ItemList items={d.identityAccess11Items21} />
                <Text bold>{"CyberArk"}</Text>
                <ItemList items={d.identityAccess11Items22} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Policies, manuals, circulars and scans wherever they live today."}</Text>
                </>
              }
            >
              {"Files and storage 13"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.filesStorage13Items} />
                <Text bold>{"SharePoint Online"}</Text>
                <ItemList items={d.filesStorage13Items2} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items3} />
                <Text bold>{"SharePoint Server"}</Text>
                <ItemList items={d.filesStorage13Items4} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items5} />
                <Text bold>{"OneDrive"}</Text>
                <ItemList items={d.filesStorage13Items6} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items7} />
                <Text bold>{"Google Drive"}</Text>
                <ItemList items={d.filesStorage13Items8} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items9} />
                <Text bold>{"Box"}</Text>
                <ItemList items={d.filesStorage13Items10} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items11} />
                <Text bold>{"Dropbox"}</Text>
                <ItemList items={d.filesStorage13Items12} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items13} />
                <Text bold>{"Windows file shares"}</Text>
                <ItemList items={d.filesStorage13Items14} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items15} />
                <Text bold>{"Network file shares"}</Text>
                <ItemList items={d.filesStorage13Items16} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items17} />
                <Text bold>{"Amazon S3"}</Text>
                <ItemList items={d.filesStorage13Items18} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items19} />
                <Text bold>{"Azure Blob Storage"}</Text>
                <ItemList items={d.filesStorage13Items20} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items21} />
                <Text bold>{"Google Cloud Storage"}</Text>
                <ItemList items={d.filesStorage13Items22} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items23} />
                <Text bold>{"S3-compatible object stores"}</Text>
                <ItemList items={d.filesStorage13Items24} />
              </Panel>
              <Panel>
                <ItemList items={d.filesStorage13Items25} />
                <Text bold>{"SFTP servers"}</Text>
                <ItemList items={d.filesStorage13Items26} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Controlled documents with their versions and access rules intact."}</Text>
                </>
              }
            >
              {"Document and records management 8"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.documentRecordsManagement8} />
                <Text bold>{"OpenText Documentum"}</Text>
                <ItemList items={d.documentRecordsManagement82} />
              </Panel>
              <Panel>
                <ItemList items={d.documentRecordsManagement83} />
                <Text bold>{"OpenText Content Server"}</Text>
                <ItemList items={d.documentRecordsManagement84} />
              </Panel>
              <Panel>
                <ItemList items={d.documentRecordsManagement85} />
                <Text bold>{"IBM FileNet"}</Text>
                <ItemList items={d.documentRecordsManagement86} />
              </Panel>
              <Panel>
                <ItemList items={d.documentRecordsManagement87} />
                <Text bold>{"M-Files"}</Text>
                <ItemList items={d.documentRecordsManagement88} />
              </Panel>
              <Panel>
                <ItemList items={d.documentRecordsManagement89} />
                <Text bold>{"Laserfiche"}</Text>
                <ItemList items={d.documentRecordsManagement810} />
              </Panel>
              <Panel>
                <ItemList items={d.documentRecordsManagement811} />
                <Text bold>{"Hyland OnBase"}</Text>
                <ItemList items={d.documentRecordsManagement812} />
              </Panel>
              <Panel>
                <ItemList items={d.documentRecordsManagement813} />
                <Text bold>{"Newgen OmniDocs"}</Text>
                <ItemList items={d.documentRecordsManagement814} />
              </Panel>
              <Panel>
                <ItemList items={d.documentRecordsManagement815} />
                <Text bold>{"NIC e-Office"}</Text>
                <ItemList items={d.documentRecordsManagement816} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Find what was agreed by mail, and see who is free."}</Text>
                </>
              }
            >
              {"Email and calendar 8"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.emailCalendar8Items} />
                <Text bold>{"Microsoft Outlook and Exchange Online"}</Text>
                <ItemList items={d.emailCalendar8Items2} />
              </Panel>
              <Panel>
                <ItemList items={d.emailCalendar8Items3} />
                <Text bold>{"Microsoft Exchange Server"}</Text>
                <ItemList items={d.emailCalendar8Items4} />
              </Panel>
              <Panel>
                <ItemList items={d.emailCalendar8Items5} />
                <Text bold>{"Gmail"}</Text>
                <ItemList items={d.emailCalendar8Items6} />
              </Panel>
              <Panel>
                <ItemList items={d.emailCalendar8Items7} />
                <Text bold>{"Google Calendar"}</Text>
                <ItemList items={d.emailCalendar8Items8} />
              </Panel>
              <Panel>
                <ItemList items={d.emailCalendar8Items9} />
                <Text bold>{"Outlook Calendar"}</Text>
                <ItemList items={d.emailCalendar8Items10} />
              </Panel>
              <Panel>
                <ItemList items={d.emailCalendar8Items11} />
                <Text bold>{"Zimbra mail"}</Text>
                <ItemList items={d.emailCalendar8Items12} />
              </Panel>
              <Panel>
                <ItemList items={d.emailCalendar8Items13} />
                <Text bold>{"Mail archives (IMAP and PST)"}</Text>
                <ItemList items={d.emailCalendar8Items14} />
              </Panel>
              <Panel>
                <ItemList items={d.emailCalendar8Items15} />
                <Text bold>{"SMTP email"}</Text>
                <ItemList items={d.emailCalendar8Items16} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Use the assistant where people already talk, and turn meetings into minutes."}</Text>
                </>
              }
            >
              {"Chat, meetings and collaboration 13"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration13} />
                <Text bold>{"Microsoft Teams"}</Text>
                <ItemList items={d.chatMeetingsCollaboration132} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration133} />
                <Text bold>{"Slack"}</Text>
                <ItemList items={d.chatMeetingsCollaboration134} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration135} />
                <Text bold>{"Google Chat"}</Text>
                <ItemList items={d.chatMeetingsCollaboration136} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration137} />
                <Text bold>{"Webex"}</Text>
                <ItemList items={d.chatMeetingsCollaboration138} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration139} />
                <Text bold>{"Zoom"}</Text>
                <ItemList items={d.chatMeetingsCollaboration1310} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration1311} />
                <Text bold>{"Teams meeting recordings"}</Text>
                <ItemList items={d.chatMeetingsCollaboration1312} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration1313} />
                <Text bold>{"Google Meet recordings"}</Text>
                <ItemList items={d.chatMeetingsCollaboration1314} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration1315} />
                <Text bold>{"Confluence"}</Text>
                <ItemList items={d.chatMeetingsCollaboration1316} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration1317} />
                <Text bold>{"Notion"}</Text>
                <ItemList items={d.chatMeetingsCollaboration1318} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration1319} />
                <Text bold>{"Asana"}</Text>
                <ItemList items={d.chatMeetingsCollaboration1320} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration1321} />
                <Text bold>{"Trello"}</Text>
                <ItemList items={d.chatMeetingsCollaboration1322} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration1323} />
                <Text bold>{"Monday.com"}</Text>
                <ItemList items={d.chatMeetingsCollaboration1324} />
              </Panel>
              <Panel>
                <ItemList items={d.chatMeetingsCollaboration1325} />
                <Text bold>{"Smartsheet"}</Text>
                <ItemList items={d.chatMeetingsCollaboration1326} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Answer how-to questions, check status and raise tickets."}</Text>
                </>
              }
            >
              {"IT service and support 8"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.serviceSupport8Items} />
                <Text bold>{"ServiceNow"}</Text>
                <ItemList items={d.serviceSupport8Items2} />
              </Panel>
              <Panel>
                <ItemList items={d.serviceSupport8Items3} />
                <Text bold>{"Jira Service Management"}</Text>
                <ItemList items={d.serviceSupport8Items4} />
              </Panel>
              <Panel>
                <ItemList items={d.serviceSupport8Items5} />
                <Text bold>{"BMC Helix"}</Text>
                <ItemList items={d.serviceSupport8Items6} />
              </Panel>
              <Panel>
                <ItemList items={d.serviceSupport8Items7} />
                <Text bold>{"ManageEngine ServiceDesk Plus"}</Text>
                <ItemList items={d.serviceSupport8Items8} />
              </Panel>
              <Panel>
                <ItemList items={d.serviceSupport8Items9} />
                <Text bold>{"Freshservice"}</Text>
                <ItemList items={d.serviceSupport8Items10} />
              </Panel>
              <Panel>
                <ItemList items={d.serviceSupport8Items11} />
                <Text bold>{"Zendesk"}</Text>
                <ItemList items={d.serviceSupport8Items12} />
              </Panel>
              <Panel>
                <ItemList items={d.serviceSupport8Items13} />
                <Text bold>{"Freshdesk"}</Text>
                <ItemList items={d.serviceSupport8Items14} />
              </Panel>
              <Panel>
                <ItemList items={d.serviceSupport8Items15} />
                <Text bold>{"Salesforce Service Cloud"}</Text>
                <ItemList items={d.serviceSupport8Items16} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Leave balances, pay slips, policies and applications."}</Text>
                </>
              }
            >
              {"HR and payroll 9"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.hrPayroll9Items} />
                <Text bold>{"SAP SuccessFactors"}</Text>
                <ItemList items={d.hrPayroll9Items2} />
              </Panel>
              <Panel>
                <ItemList items={d.hrPayroll9Items3} />
                <Text bold>{"SAP HCM"}</Text>
                <ItemList items={d.hrPayroll9Items4} />
              </Panel>
              <Panel>
                <ItemList items={d.hrPayroll9Items5} />
                <Text bold>{"Oracle HCM Cloud"}</Text>
                <ItemList items={d.hrPayroll9Items6} />
              </Panel>
              <Panel>
                <ItemList items={d.hrPayroll9Items7} />
                <Text bold>{"Workday"}</Text>
                <ItemList items={d.hrPayroll9Items8} />
              </Panel>
              <Panel>
                <ItemList items={d.hrPayroll9Items9} />
                <Text bold>{"Darwinbox"}</Text>
                <ItemList items={d.hrPayroll9Items10} />
              </Panel>
              <Panel>
                <ItemList items={d.hrPayroll9Items11} />
                <Text bold>{"Keka"}</Text>
                <ItemList items={d.hrPayroll9Items12} />
              </Panel>
              <Panel>
                <ItemList items={d.hrPayroll9Items13} />
                <Text bold>{"greytHR"}</Text>
                <ItemList items={d.hrPayroll9Items14} />
              </Panel>
              <Panel>
                <ItemList items={d.hrPayroll9Items15} />
                <Text bold>{"Zoho People"}</Text>
                <ItemList items={d.hrPayroll9Items16} />
              </Panel>
              <Panel>
                <ItemList items={d.hrPayroll9Items17} />
                <Text bold>{"ADP"}</Text>
                <ItemList items={d.hrPayroll9Items18} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Purchase orders, invoices, payments and budgets, read safely."}</Text>
                </>
              }
            >
              {"ERP and finance 8"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.erpFinance8Items} />
                <Text bold>{"SAP S/4HANA"}</Text>
                <ItemList items={d.erpFinance8Items2} />
              </Panel>
              <Panel>
                <ItemList items={d.erpFinance8Items3} />
                <Text bold>{"SAP ECC"}</Text>
                <ItemList items={d.erpFinance8Items4} />
              </Panel>
              <Panel>
                <ItemList items={d.erpFinance8Items5} />
                <Text bold>{"Oracle E-Business Suite"}</Text>
                <ItemList items={d.erpFinance8Items6} />
              </Panel>
              <Panel>
                <ItemList items={d.erpFinance8Items7} />
                <Text bold>{"Oracle Fusion Cloud ERP"}</Text>
                <ItemList items={d.erpFinance8Items8} />
              </Panel>
              <Panel>
                <ItemList items={d.erpFinance8Items9} />
                <Text bold>{"Microsoft Dynamics 365 Finance"}</Text>
                <ItemList items={d.erpFinance8Items10} />
              </Panel>
              <Panel>
                <ItemList items={d.erpFinance8Items11} />
                <Text bold>{"Infor"}</Text>
                <ItemList items={d.erpFinance8Items12} />
              </Panel>
              <Panel>
                <ItemList items={d.erpFinance8Items13} />
                <Text bold>{"Tally Prime"}</Text>
                <ItemList items={d.erpFinance8Items14} />
              </Panel>
              <Panel>
                <ItemList items={d.erpFinance8Items15} />
                <Text bold>{"Zoho Books"}</Text>
                <ItemList items={d.erpFinance8Items16} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Tenders, bids, contracts and signed documents."}</Text>
                </>
              }
            >
              {"Procurement, contracts and signatures 7"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.procurementContractsSignatures7} />
                <Text bold>{"SAP Ariba"}</Text>
                <ItemList items={d.procurementContractsSignatures72} />
              </Panel>
              <Panel>
                <ItemList items={d.procurementContractsSignatures73} />
                <Text bold>{"Coupa"}</Text>
                <ItemList items={d.procurementContractsSignatures74} />
              </Panel>
              <Panel>
                <ItemList items={d.procurementContractsSignatures75} />
                <Text bold>{"Government e-Marketplace (GeM)"}</Text>
                <ItemList items={d.procurementContractsSignatures76} />
              </Panel>
              <Panel>
                <ItemList items={d.procurementContractsSignatures77} />
                <Text bold>{"Central and state e-procurement portals"}</Text>
                <ItemList items={d.procurementContractsSignatures78} />
              </Panel>
              <Panel>
                <ItemList items={d.procurementContractsSignatures79} />
                <Text bold>{"DocuSign"}</Text>
                <ItemList items={d.procurementContractsSignatures710} />
              </Panel>
              <Panel>
                <ItemList items={d.procurementContractsSignatures711} />
                <Text bold>{"Aadhaar-based eSign providers"}</Text>
                <ItemList items={d.procurementContractsSignatures712} />
              </Panel>
              <Panel>
                <ItemList items={d.procurementContractsSignatures713} />
                <Text bold>{"Contract repositories"}</Text>
                <ItemList items={d.procurementContractsSignatures714} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Consumer and customer context for every answer."}</Text>
                </>
              }
            >
              {"CRM and contact centre 8"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.crmContactCentre8} />
                <Text bold>{"Salesforce"}</Text>
                <ItemList items={d.crmContactCentre82} />
              </Panel>
              <Panel>
                <ItemList items={d.crmContactCentre83} />
                <Text bold>{"Microsoft Dynamics 365 Customer Service"}</Text>
                <ItemList items={d.crmContactCentre84} />
              </Panel>
              <Panel>
                <ItemList items={d.crmContactCentre85} />
                <Text bold>{"Zoho CRM"}</Text>
                <ItemList items={d.crmContactCentre86} />
              </Panel>
              <Panel>
                <ItemList items={d.crmContactCentre87} />
                <Text bold>{"HubSpot"}</Text>
                <ItemList items={d.crmContactCentre88} />
              </Panel>
              <Panel>
                <ItemList items={d.crmContactCentre89} />
                <Text bold>{"LeadSquared"}</Text>
                <ItemList items={d.crmContactCentre810} />
              </Panel>
              <Panel>
                <ItemList items={d.crmContactCentre811} />
                <Text bold>{"Genesys"}</Text>
                <ItemList items={d.crmContactCentre812} />
              </Panel>
              <Panel>
                <ItemList items={d.crmContactCentre813} />
                <Text bold>{"Avaya"}</Text>
                <ItemList items={d.crmContactCentre814} />
              </Panel>
              <Panel>
                <ItemList items={d.crmContactCentre815} />
                <Text bold>{"Ameyo"}</Text>
                <ItemList items={d.crmContactCentre816} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"The systems a distribution utility runs on, connected read-only first."}</Text>
                </>
              }
            >
              {"Utility operations and billing 12"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.utilityOperationsBilling12} />
                <Text bold>{"SAP IS-U"}</Text>
                <ItemList items={d.utilityOperationsBilling122} />
              </Panel>
              <Panel>
                <ItemList items={d.utilityOperationsBilling123} />
                <Text bold>{"Oracle Utilities Customer Care and Billing"}</Text>
                <ItemList items={d.utilityOperationsBilling124} />
              </Panel>
              <Panel>
                <ItemList items={d.utilityOperationsBilling125} />
                <Text bold>{"Meter data management systems"}</Text>
                <ItemList items={d.utilityOperationsBilling126} />
              </Panel>
              <Panel>
                <ItemList items={d.utilityOperationsBilling127} />
                <Text bold>{"AMI head-end systems (read-only copy)"}</Text>
                <ItemList items={d.utilityOperationsBilling128} />
              </Panel>
              <Panel>
                <ItemList items={d.utilityOperationsBilling129} />
                <Text bold>{"Spot billing applications"}</Text>
                <ItemList items={d.utilityOperationsBilling1210} />
              </Panel>
              <Panel>
                <ItemList items={d.utilityOperationsBilling1211} />
                <Text bold>{"Prepaid metering platforms"}</Text>
                <ItemList items={d.utilityOperationsBilling1212} />
              </Panel>
              <Panel>
                <ItemList items={d.utilityOperationsBilling1213} />
                <Text bold>{"Esri ArcGIS"}</Text>
                <ItemList items={d.utilityOperationsBilling1214} />
              </Panel>
              <Panel>
                <ItemList items={d.utilityOperationsBilling1215} />
                <Text bold>{"Outage management systems"}</Text>
                <ItemList items={d.utilityOperationsBilling1216} />
              </Panel>
              <Panel>
                <ItemList items={d.utilityOperationsBilling1217} />
                <Text bold>{"Plant historians (read-only copy)"}</Text>
                <ItemList items={d.utilityOperationsBilling1218} />
              </Panel>
              <Panel>
                <ItemList items={d.utilityOperationsBilling1219} />
                <Text bold>{"IBM Maximo"}</Text>
                <ItemList items={d.utilityOperationsBilling1220} />
              </Panel>
              <Panel>
                <ItemList items={d.utilityOperationsBilling1221} />
                <Text bold>{"SAP Plant Maintenance"}</Text>
                <ItemList items={d.utilityOperationsBilling1222} />
              </Panel>
              <Panel>
                <ItemList items={d.utilityOperationsBilling1223} />
                <Text bold>{"Energy accounting systems"}</Text>
                <ItemList items={d.utilityOperationsBilling1224} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Ask questions of your data in plain words, read-only, with the query shown."}</Text>
                </>
              }
            >
              {"Databases and analytics 13"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items} />
                <Text bold>{"Oracle Database"}</Text>
                <ItemList items={d.databasesAnalytics13Items2} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items3} />
                <Text bold>{"Microsoft SQL Server"}</Text>
                <ItemList items={d.databasesAnalytics13Items4} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items5} />
                <Text bold>{"PostgreSQL"}</Text>
                <ItemList items={d.databasesAnalytics13Items6} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items7} />
                <Text bold>{"MySQL"}</Text>
                <ItemList items={d.databasesAnalytics13Items8} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items9} />
                <Text bold>{"IBM Db2"}</Text>
                <ItemList items={d.databasesAnalytics13Items10} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items11} />
                <Text bold>{"SAP HANA"}</Text>
                <ItemList items={d.databasesAnalytics13Items12} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items13} />
                <Text bold>{"SAP BW"}</Text>
                <ItemList items={d.databasesAnalytics13Items14} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items15} />
                <Text bold>{"Snowflake"}</Text>
                <ItemList items={d.databasesAnalytics13Items16} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items17} />
                <Text bold>{"Databricks"}</Text>
                <ItemList items={d.databasesAnalytics13Items18} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items19} />
                <Text bold>{"Google BigQuery"}</Text>
                <ItemList items={d.databasesAnalytics13Items20} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items21} />
                <Text bold>{"Amazon Redshift"}</Text>
                <ItemList items={d.databasesAnalytics13Items22} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items23} />
                <Text bold>{"Microsoft Power BI"}</Text>
                <ItemList items={d.databasesAnalytics13Items24} />
              </Panel>
              <Panel>
                <ItemList items={d.databasesAnalytics13Items25} />
                <Text bold>{"Tableau"}</Text>
                <ItemList items={d.databasesAnalytics13Items26} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"For in-house developers, with code kept inside."}</Text>
                </>
              }
            >
              {"Engineering and code 7"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.engineeringCode7Items} />
                <Text bold>{"GitHub"}</Text>
                <ItemList items={d.engineeringCode7Items2} />
              </Panel>
              <Panel>
                <ItemList items={d.engineeringCode7Items3} />
                <Text bold>{"GitHub Enterprise Server"}</Text>
                <ItemList items={d.engineeringCode7Items4} />
              </Panel>
              <Panel>
                <ItemList items={d.engineeringCode7Items5} />
                <Text bold>{"GitLab"}</Text>
                <ItemList items={d.engineeringCode7Items6} />
              </Panel>
              <Panel>
                <ItemList items={d.engineeringCode7Items7} />
                <Text bold>{"Bitbucket"}</Text>
                <ItemList items={d.engineeringCode7Items8} />
              </Panel>
              <Panel>
                <ItemList items={d.engineeringCode7Items9} />
                <Text bold>{"Azure DevOps"}</Text>
                <ItemList items={d.engineeringCode7Items10} />
              </Panel>
              <Panel>
                <ItemList items={d.engineeringCode7Items11} />
                <Text bold>{"Jira Software"}</Text>
                <ItemList items={d.engineeringCode7Items12} />
              </Panel>
              <Panel>
                <ItemList items={d.engineeringCode7Items13} />
                <Text bold>{"Jenkins"}</Text>
                <ItemList items={d.engineeringCode7Items14} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Every answer and action, visible to your security team."}</Text>
                </>
              }
            >
              {"Security and monitoring 7"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.securityMonitoring7Items} />
                <Text bold>{"Splunk"}</Text>
                <ItemList items={d.securityMonitoring7Items2} />
              </Panel>
              <Panel>
                <ItemList items={d.securityMonitoring7Items3} />
                <Text bold>{"IBM QRadar"}</Text>
                <ItemList items={d.securityMonitoring7Items4} />
              </Panel>
              <Panel>
                <ItemList items={d.securityMonitoring7Items5} />
                <Text bold>{"Microsoft Sentinel"}</Text>
                <ItemList items={d.securityMonitoring7Items6} />
              </Panel>
              <Panel>
                <ItemList items={d.securityMonitoring7Items7} />
                <Text bold>{"ArcSight"}</Text>
                <ItemList items={d.securityMonitoring7Items8} />
              </Panel>
              <Panel>
                <ItemList items={d.securityMonitoring7Items9} />
                <Text bold>{"Any syslog receiver"}</Text>
                <ItemList items={d.securityMonitoring7Items10} />
              </Panel>
              <Panel>
                <ItemList items={d.securityMonitoring7Items11} />
                <Text bold>{"Datadog"}</Text>
                <ItemList items={d.securityMonitoring7Items12} />
              </Panel>
              <Panel>
                <ItemList items={d.securityMonitoring7Items13} />
                <Text bold>{"Prometheus-compatible monitoring"}</Text>
                <ItemList items={d.securityMonitoring7Items14} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Reach staff and consumers on the channels they use."}</Text>
                </>
              }
            >
              {"Messaging and notifications 5"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.messagingNotifications5Items} />
                <Text bold>{"WhatsApp Business Platform"}</Text>
                <ItemList items={d.messagingNotifications5Items2} />
              </Panel>
              <Panel>
                <ItemList items={d.messagingNotifications5Items3} />
                <Text bold>{"SMS gateways"}</Text>
                <ItemList items={d.messagingNotifications5Items4} />
              </Panel>
              <Panel>
                <ItemList items={d.messagingNotifications5Items5} />
                <Text bold>{"Email notifications"}</Text>
                <ItemList items={d.messagingNotifications5Items6} />
              </Panel>
              <Panel>
                <ItemList items={d.messagingNotifications5Items7} />
                <Text bold>{"Mobile push notifications"}</Text>
                <ItemList items={d.messagingNotifications5Items8} />
              </Panel>
              <Panel>
                <ItemList items={d.messagingNotifications5Items9} />
                <Text bold>{"IVR and voice platforms"}</Text>
                <ItemList items={d.messagingNotifications5Items10} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"India’s shared digital infrastructure, where your processes touch it."}</Text>
                </>
              }
            >
              {"Payments and public digital services 7"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.paymentsPublicDigitalServices} />
                <Text bold>{"Bharat Bill Payment System"}</Text>
                <ItemList items={d.paymentsPublicDigitalServices2} />
              </Panel>
              <Panel>
                <ItemList items={d.paymentsPublicDigitalServices3} />
                <Text bold>{"UPI payment service providers"}</Text>
                <ItemList items={d.paymentsPublicDigitalServices4} />
              </Panel>
              <Panel>
                <ItemList items={d.paymentsPublicDigitalServices5} />
                <Text bold>{"Payment gateways"}</Text>
                <ItemList items={d.paymentsPublicDigitalServices6} />
              </Panel>
              <Panel>
                <ItemList items={d.paymentsPublicDigitalServices7} />
                <Text bold>{"DigiLocker"}</Text>
                <ItemList items={d.paymentsPublicDigitalServices8} />
              </Panel>
              <Panel>
                <ItemList items={d.paymentsPublicDigitalServices9} />
                <Text bold>{"UMANG"}</Text>
                <ItemList items={d.paymentsPublicDigitalServices10} />
              </Panel>
              <Panel>
                <ItemList items={d.paymentsPublicDigitalServices11} />
                <Text bold>{"Gazette and regulator websites"}</Text>
                <ItemList items={d.paymentsPublicDigitalServices12} />
              </Panel>
              <Panel>
                <ItemList items={d.paymentsPublicDigitalServices13} />
                <Text bold>{"Public websites and RSS feeds"}</Text>
                <ItemList items={d.paymentsPublicDigitalServices14} />
              </Panel>
            </Columns>
            <Heading
              aside={
                <>
                  <Text muted>{"Run Utinix, or read from storage, on the cloud you already use."}</Text>
                </>
              }
            >
              {"Cloud platforms 5"}
            </Heading>
            <Columns cols={4}>
              <Panel>
                <ItemList items={d.cloudPlatforms5Items} />
                <Text bold>{"Amazon Web Services"}</Text>
                <ItemList items={d.cloudPlatforms5Items2} />
              </Panel>
              <Panel>
                <ItemList items={d.cloudPlatforms5Items3} />
                <Text bold>{"Microsoft Azure"}</Text>
                <ItemList items={d.cloudPlatforms5Items4} />
              </Panel>
              <Panel>
                <ItemList items={d.cloudPlatforms5Items5} />
                <Text bold>{"Google Cloud"}</Text>
                <ItemList items={d.cloudPlatforms5Items6} />
              </Panel>
              <Panel>
                <ItemList items={d.cloudPlatforms5Items7} />
                <Text bold>{"MeitY-empanelled Indian clouds"}</Text>
                <ItemList items={d.cloudPlatforms5Items8} />
              </Panel>
              <Panel>
                <ItemList items={d.cloudPlatforms5Items9} />
                <Text bold>{"NIC MeghRaj"}</Text>
                <ItemList items={d.cloudPlatforms5Items10} />
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
