// Guardrails › Maturity (/guardrails/maturity): five levels, a self-assessment that updates the
// indicative level as you tick, and the steps to the next level.
// Data: guardrails.getMaturity, guardrails.answerMaturity.
import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { Callout, Loadable, MaturityLevels, NavButton, PageHeader, Panel, Section, Split, Text } from "../../components";

export default function GuardrailsMaturityPage() {
  const q = useApiQuery(api.getMaturity);
  const send = useApiSend(api.answerMaturity);
  return (
    <Section>
      <PageHeader title="Guardrail maturity" subtitle="Five levels from absent to adaptive. A utility should not put AI in front of staff or consumers below level 3." />
      <Loadable query={q}>
        {(d) => (
          <>
            <MaturityLevels levels={d.levels} />
            <Split>
              <Panel title="Self-assessment" outlined>
                <Text muted>Tick what is true today. Updated live.</Text>
                {d.answers.map((a, index) => (
                  <FormControlLabel key={a.text} label={<Box sx={{ fontSize: 13 }}>{a.text}</Box>} control={<Checkbox size="small" checked={a.on} onChange={(e) => { send.send({ index, on: e.target.checked }); }} />} />
                ))}
                <Callout>Indicative level: <b>{d.indicative}</b></Callout>
              </Panel>
              <Panel title="To reach Level 4">
                <Box component="ol" sx={{ m: 0, pl: 2.5, fontSize: 13, color: "text.secondary" }}>{d.next.map((n) => <li key={n}>{n}</li>)}</Box>
                <Box><NavButton to="/quality/gates" label="Open release gates" /></Box>
              </Panel>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
