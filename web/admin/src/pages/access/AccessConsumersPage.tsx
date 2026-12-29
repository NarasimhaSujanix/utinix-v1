// Users & access › Consumer channels (/access/consumers).
// Data: access.getConsumersSummary, access.updateConsumersSettings, access.updateConsumerChannel.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { ConsumerChannel } from "../../api/types/access";
import type { ListItem } from "../../api/types/common";
import {
  Icon,
  IconBox,
  KeyValues,
  Modal,
  StatusChip,
  Callout,
  Columns,
  Heading,
  Inline,
  ItemList,
  Loadable,
  NavButton,
  PageHeader,
  Panel,
  Section,
  SettingInput,
  SettingRow,
  SettingSelect,
  SettingSwitch,
  StatGrid,
  Text,
} from "../../components";

function CanDo({ title, items, never = false }: { title: string; items: ListItem[]; never?: boolean }) {
  return (
    <Card variant="outlined" sx={{ p: 2, display: "flex", flexDirection: "column", gap: 0.75, borderColor: never ? "error.light" : undefined }}>
      <Box component="b" sx={{ fontSize: 13 }}>{title}</Box>
      {items.map((x) => (
        <Box key={x.label} sx={{ display: "flex", gap: 1, fontSize: 13 }}>
          <Box component="span" sx={{ display: "inline-flex", color: never ? "error.main" : "success.main" }}><Icon name={never ? "x" : "check"} fontSize="small" /></Box>
          {x.label}
        </Box>
      ))}
    </Card>
  );
}

function ChannelSettings({ c, onClose }: { c: ConsumerChannel; onClose: () => void }) {
  const [greeting, setGreeting] = useState(c.greeting);
  const [showOn, setShowOn] = useState(c.showOn ?? "");
  const [maintenance, setMaintenance] = useState(c.maintenance);
  const save = useApiSend(api.updateConsumerChannel);
  const body = { greeting, maintenance, ...(c.showOn === null ? {} : { showOn }) };
  return (
    <Modal
      open
      onClose={onClose}
      title={`${c.name} settings`}
      footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={save.pending} onClick={() => { save.send(body, { params: { channelId: c.id }, done: () => "Channel saved", then: onClose }); }}>Save</Button></>}
    >
      {c.details.length ? <KeyValues items={c.details} /> : null}
      {c.showOn === null ? null : <TextField label="Show on" value={showOn} onChange={(e) => { setShowOn(e.target.value); }} />}
      <TextField label="Greeting" value={greeting} onChange={(e) => { setGreeting(e.target.value); }} />
      <SettingRow label="Turn off for maintenance" note="Show a message and the helpline instead">
        <Switch checked={maintenance} onChange={(_, on) => { setMaintenance(on); }} slotProps={{ input: { "aria-label": "Maintenance" } }} />
      </SettingRow>
    </Modal>
  );
}

export default function AccessConsumersPage() {
  const summary = useApiQuery(api.getConsumersSummary);
  const [channel, setChannel] = useState<string | null>(null);
  const open = summary.data?.channels.find((c) => c.id === channel);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Consumer channels"}
              subtitle={
                "Consumers never get accounts in Utinix. They talk to one public assistant through your website, WhatsApp, the consumer app or the phone line, and can only see their own account after a one-time code."
              }
              actions={
                <>
                  <NavButton to="/access/external" label="Activity" icon="act" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))" }}>
              {d.channels.map((c) => (
                <Card key={c.id} variant="outlined" sx={{ p: 2, display: "flex", flexDirection: "column", gap: 1 }}>
                  <Box sx={{ display: "flex", alignItems: "center" }}>
                    <IconBox icon={c.icon} tone="sec" />
                    <Box sx={{ flex: 1 }} />
                    <StatusChip label={c.maintenance ? "Maintenance" : c.status} tone={c.maintenance ? "warn" : c.status === "Live" ? "ok" : c.status === "Pilot" ? "pri" : "mut"} />
                  </Box>
                  <b>{c.name}</b>
                  <Text muted>{c.conversations} conversations · Consumer Help Assistant</Text>
                  <Inline>
                    <Button size="small" onClick={() => { setChannel(c.id); }}>Settings</Button>
                    <SettingSwitch ep={api.updateConsumersSettings} field={c.setting} value={d.settings[c.setting]} label={`${c.name} on`} />
                  </Inline>
                </Card>
              ))}
            </Box>
            <Heading>{"What consumers can do"}</Heading>
            <Columns cols={3}>
              <CanDo title={"Without verifying"} items={d.consumersCanDoItems} />
              <CanDo title={"After a one-time code to the registered mobile"} items={d.consumersCanDoItems2} />
              <CanDo title={"Never"} items={d.consumersCanDoItems3} never />
            </Columns>
            <Columns cols={2}>
              <Panel title={"Verifying who they are"}>
                <ItemList items={d.verifyingTheyItems} />
                <SettingRow
                  label={"If the mobile isn’t registered"}
                  note={"Consumer number + last bill amount, read-only answers"}
                >
                  <SettingSwitch
                    ep={api.updateConsumersSettings}
                    field="ifMobileIsnT"
                    value={d.settings.ifMobileIsnT}
                    label={"If the mobile isn’t registered"}
                  />
                </SettingRow>
                <SettingRow label={"Verified session lasts"}>
                  <SettingSelect
                    ep={api.updateConsumersSettings}
                    field="verifiedSessionLasts"
                    value={d.settings.verifiedSessionLasts}
                    label={"Verified session lasts"}
                    options={["15 minutes", "30 minutes"]}
                  />
                </SettingRow>
                <SettingRow label={"Wrong codes before a 1-hour block"}>
                  <SettingInput
                    ep={api.updateConsumersSettings}
                    field="wrongCodesBefore1"
                    value={d.settings.wrongCodesBefore1}
                    label={"Wrong codes before a 1-hour block"}
                  />
                </SettingRow>
              </Panel>
              <Panel title={"Limits and handover"}>
                <Inline>
                  <Text bold>{"Answers from"}</Text>
                  <Text muted>{"Public consumer collection only"}</Text>
                  <NavButton to={"/knowledge/collections"} label={"Collection"} />
                </Inline>
                <SettingRow label={"Messages per number"} note={"Per day"}>
                  <SettingInput
                    ep={api.updateConsumersSettings}
                    field="messagesPerNumber"
                    value={d.settings.messagesPerNumber}
                    label={"Messages per number"}
                  />
                </SettingRow>
                <SettingRow label={"Hand over to a person"} note={"Call-centre agents, 8:00–20:00; otherwise a ticket"}>
                  <SettingSwitch
                    ep={api.updateConsumersSettings}
                    field="handOverPerson"
                    value={d.settings.handOverPerson}
                    label={"Hand over to a person"}
                  />
                </SettingRow>
                <ItemList items={d.limitsHandoverItems} />
                <Inline>
                  <Text bold>{"Keep conversations"}</Text>
                  <Text muted>{"Personal data masked in the log"}</Text>
                  <Text>{"30 days"}</Text>
                </Inline>
              </Panel>
            </Columns>
            <Callout>
              <Text>
                {
                  "The consumer assistant runs with stricter guardrails than staff assistants: no opinions or promises, abuse and threat detection, hidden-instruction checks on every message, and a fixed reply when it is unsure. It cannot use agents or any staff tool."
                }
              </Text>
            </Callout>
          </>
        )}
      </Loadable>
      {open ? <ChannelSettings c={open} onClose={() => { setChannel(null); }} /> : null}
    </Section>
  );
}
