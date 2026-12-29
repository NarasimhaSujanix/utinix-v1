// Users & access › Sign-in policies (/access/signin).
// Conditions on signing in (add, edit, delete, turn on and off), password and second-factor settings.
// Data: access.listSignInConditions, access.createSignInCondition, access.updateSignInCondition,
// access.deleteSignInCondition, access.getSigninSummary, access.updateSigninSettings.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import * as api from "../../api/endpoints/access";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { SignInCondition, SignInConditionsView } from "../../api/types/access";
import type { Column } from "../../components";
import {
  Columns,
  Icon,
  ItemList,
  Label,
  Loadable,
  Modal,
  PageHeader,
  Panel,
  RowTable,
  Section,
  SettingInput,
  SettingRow,
  SettingSelect,
  SettingSwitch,
  Text,
  useNotify,
} from "../../components";

/** Add (condition null) or edit a sign-in condition. Rules are matched loosely, as in the design. */
function ConditionEditor({ c, view, onClose }: { c: SignInCondition | null; view: SignInConditionsView; onClose: () => void }) {
  const has = (re: RegExp) => (c ? re.test(c.rule) : false);
  const initial = [/Office network/, /India/, /every session/, /security key/i, /Managed/, /no downloads/, /1 h idle/];
  const [who, setWho] = useState(c?.who ?? view.who[0] ?? "");
  const [where, setWhere] = useState(c?.where ?? "Workspace");
  const [rules, setRules] = useState(() => view.rules.filter((_, i) => { const re = initial[i]; return re ? has(re) : false; }));
  const create = useApiSend(api.createSignInCondition);
  const update = useApiSend(api.updateSignInCondition);
  const del = useApiSend(api.deleteSignInCondition);
  const whoOptions = c && !view.who.includes(c.who) ? [c.who, ...view.who] : view.who;
  const submit = () => {
    const body = { who, where, rules, on: c?.on ?? true };
    const done = () => `Condition ${c ? "saved" : "added"} for ${who} · recorded in the audit log`;
    if (c) update.send(body, { params: { conditionId: c.id }, done, then: onClose });
    else create.send(body, { done, then: onClose });
  };
  return (
    <Modal
      open
      onClose={onClose}
      title={c ? "Edit sign-in condition" : "Add a sign-in condition"}
      footer={
        <>
          {c ? <Button color="error" loading={del.pending} onClick={() => { del.send(undefined, { params: { conditionId: c.id }, done: (r) => r.message, then: onClose }); }}>Delete</Button> : null}
          <Box sx={{ flex: 1 }} />
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="contained" loading={create.pending || update.pending} onClick={submit}>{c ? "Save" : "Add"}</Button>
        </>
      }
    >
      <TextField select label="Who" value={who} onChange={(e) => { setWho(e.target.value); }}>
        {whoOptions.map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}
      </TextField>
      <TextField select label="Where" value={where} onChange={(e) => { setWhere(e.target.value); }}>
        {view.where.map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}
      </TextField>
      <Box sx={{ display: "flex", flexDirection: "column" }}>
        <Label>Rule</Label>
        {view.rules.map((r) => (
          <FormControlLabel key={r} control={<Checkbox size="small" checked={rules.includes(r)} onChange={(e) => { setRules((cur) => (e.target.checked ? [...cur, r] : cur.filter((x) => x !== r))); }} />} label={r} sx={{ "& .MuiFormControlLabel-label": { fontSize: 13 } }} />
        ))}
      </Box>
    </Modal>
  );
}

function Conditions({ view }: { view: SignInConditionsView }) {
  const [editing, setEditing] = useState<SignInCondition | "new" | null>(null);
  const toggle = useApiSend(api.updateSignInCondition);
  const columns: Column<SignInCondition>[] = [
    { label: "Who", width: "16%", render: (r) => <b>{r.who}</b> },
    { label: "Where", width: "16%", render: (r) => r.where },
    { label: "Rule", width: "54%", render: (r) => <Text>{r.rule}</Text> },
    {
      label: "",
      width: "14%",
      align: "right",
      render: (r) => (
        <Box sx={{ display: "inline-flex", alignItems: "center", gap: 0.75 }}>
          <Switch
            size="small"
            checked={r.on}
            slotProps={{ input: { "aria-label": `${r.who} rule` } }}
            onChange={(e) => { const on = e.target.checked; toggle.send({ who: r.who, where: r.where, on }, { params: { conditionId: r.id }, done: () => `${r.who} rule ${on ? "on" : "off"} · recorded in the audit log` }); }}
          />
          <IconButton size="small" aria-label={`Edit ${r.who} rule`} onClick={() => { setEditing(r); }}><Icon name="pencil" fontSize="small" /></IconButton>
        </Box>
      ),
    },
  ];
  return (
    <>
      <Box sx={{ display: "flex", alignItems: "center" }}>
        <Typography component="h2" sx={{ fontSize: 18, fontWeight: 600, flex: 1 }}>Conditions</Typography>
        <Button size="small" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setEditing("new"); }}>Add condition</Button>
      </Box>
      <RowTable rows={view.items} columns={columns} />
      {editing ? <ConditionEditor c={editing === "new" ? null : editing} view={view} onClose={() => { setEditing(null); }} /> : null}
    </>
  );
}

export default function AccessSigninPage() {
  const summary = useApiQuery(api.getSigninSummary);
  const qConditions = useApiQuery(api.listSignInConditions);
  const notify = useNotify();
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Sign-in policies"}
              subtitle={
                "How local accounts and external users prove who they are, and conditions that apply to everyone. Directory users follow your directory’s own policy as well."
              }
              actions={
                <>
                  <Button variant="contained" onClick={() => { notify("Policies saved · recorded in the audit log"); }}>Save</Button>
                </>
              }
            />
            <Loadable query={qConditions}>{(v) => <Conditions view={v} />}</Loadable>
            <Columns cols={2}>
              <Panel title={"Local account passwords"}>
                <SettingRow label={"Minimum length"}>
                  <SettingInput
                    ep={api.updateSigninSettings}
                    field="minimumLength"
                    value={d.settings.minimumLength}
                    label={"Minimum length"}
                  />
                </SettingRow>
                <SettingRow label={"Check against breached passwords"}>
                  <SettingSwitch
                    ep={api.updateSigninSettings}
                    field="checkAgainstBreachedPasswords"
                    value={d.settings.checkAgainstBreachedPasswords}
                    label={"Check against breached passwords"}
                  />
                </SettingRow>
                <SettingRow label={"Lock after failed attempts"} note={"15 minutes"}>
                  <SettingInput
                    ep={api.updateSigninSettings}
                    field="lockAfterFailedAttempts"
                    value={d.settings.lockAfterFailedAttempts}
                    label={"Lock after failed attempts"}
                  />
                </SettingRow>
                <ItemList items={d.localAccountPasswordsItems} />
              </Panel>
              <Panel title={"Second factor methods"}>
                <SettingRow label={"Authenticator app"} note={"Staff, local accounts, vendors"}>
                  <SettingSwitch
                    ep={api.updateSigninSettings}
                    field="authenticatorApp"
                    value={d.settings.authenticatorApp}
                    label={"Authenticator app"}
                  />
                </SettingRow>
                <SettingRow label={"Security key (FIDO2)"} note={"Required for admin roles"}>
                  <SettingSwitch
                    ep={api.updateSigninSettings}
                    field="securityKeyFido2"
                    value={d.settings.securityKeyFido2}
                    label={"Security key (FIDO2)"}
                  />
                </SettingRow>
                <SettingRow label={"SMS one-time code + PIN"} note={"Field staff on basic phones only"}>
                  <SettingSwitch
                    ep={api.updateSigninSettings}
                    field="smsOneTimeCode"
                    value={d.settings.smsOneTimeCode}
                    label={"SMS one-time code + PIN"}
                  />
                </SettingRow>
                <SettingRow label={"Email one-time code"} note={"Vendors with occasional use"}>
                  <SettingSwitch
                    ep={api.updateSigninSettings}
                    field="emailOneTimeCode"
                    value={d.settings.emailOneTimeCode}
                    label={"Email one-time code"}
                  />
                </SettingRow>
              </Panel>
            </Columns>
            <Panel title={"Linking accounts"}>
              <SettingRow
                label={"Link a local account when a directory account appears"}
                note={"Matched on employee ID, then email. History and ownership move across."}
              >
                <SettingSwitch
                  ep={api.updateSigninSettings}
                  field="linkLocalAccountWhen"
                  value={d.settings.linkLocalAccountWhen}
                  label={"Link a local account when a directory account appears"}
                />
              </SettingRow>
              <SettingRow label={"Activation links last"}>
                <SettingSelect
                  ep={api.updateSigninSettings}
                  field="activationLinksLast"
                  value={d.settings.activationLinksLast}
                  label={"Activation links last"}
                  options={["72 hours", "24 hours", "7 days"]}
                />
              </SettingRow>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
