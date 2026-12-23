import { Checkbox, FormControlLabel, Stack } from "@mui/material";
import Inline from "./Inline";
import type { BlockCtx, CheckBlockData } from "./types";

const CheckBlock = ({ block, ctx }: { block: CheckBlockData; ctx?: BlockCtx }): JSX.Element => (
  <Stack spacing={0.5}>
    {block.items.map((it, i) => (
      <FormControlLabel
        key={i}
        control={<Checkbox size="small" checked={it.checked} disabled />}
        label={
          <span
            style={{
              textDecoration: it.checked ? "line-through" : "none",
              color: it.checked ? "var(--color-text3)" : "var(--color-text)",
              fontSize: 14,
            }}
          >
            <Inline text={it.label} ctx={ctx} />
          </span>
        }
      />
    ))}
  </Stack>
);

export default CheckBlock;
