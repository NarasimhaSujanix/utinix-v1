import { Icon } from "@iconify/react";
import { Box, Button } from "@mui/material";
import Inline from "./Inline";
import type { BlockCtx, TableBlockData } from "./types";

const plain = (s: string): string => s.replace(/\*\*/g, "").replace(/\[cite ref=\d+\]/g, "");

function toCsv(head: string[], rows: string[][], foot?: string[]): string {
  const esc = (s: string): string => {
    const t = plain(s);
    return /[",\n]/.test(t) ? `"${t.replaceAll('"', '""')}"` : t;
  };
  const lines = [head.map(esc).join(","), ...rows.map((r) => r.map(esc).join(","))];
  if (foot) lines.push(foot.map(esc).join(","));
  return lines.join("\n");
}

function download(filename: string, csv: string): void {
  const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

const cell = {
  p: "11px 14px",
  borderBottom: "1px solid var(--color-line)",
  fontSize: 14,
  textAlign: "left" as const,
  verticalAlign: "middle" as const,
};

const TableBlock = ({ block, ctx }: { block: TableBlockData; ctx?: BlockCtx }): JSX.Element => {
  const tools = (
    <Box sx={{ display: "flex", justifyContent: "flex-end", gap: "2px", mb: "-6px" }}>
      <Button
        size="small"
        startIcon={<Icon icon="material-symbols:content-copy-outline-rounded" width={14} />}
        onClick={() => {
          void navigator.clipboard.writeText([block.head, ...block.rows, ...(block.foot ? [block.foot] : [])].map((r) => r.map(plain).join("\t")).join("\n")).catch(() => undefined);
        }}
        sx={{ height: 32, color: "var(--color-text)", fontSize: 13, fontWeight: 500 }}
      >
        Copy
      </Button>
      <Button
        size="small"
        startIcon={<Icon icon="material-symbols:download-rounded" width={14} />}
        onClick={() => {
          download("table.csv", toCsv(block.head, block.rows, block.foot));
        }}
        sx={{ height: 32, color: "var(--color-text)", fontSize: 13, fontWeight: 500 }}
      >
        CSV
      </Button>
    </Box>
  );
  const right = (i: number): "right" | "left" => (i > 0 ? "right" : "left");
  return (
    <Box>
      {tools}
      <Box sx={{ overflowX: "auto", border: "1px solid var(--color-line)", borderRadius: "12px" }}>
        <Box component="table" sx={{ width: "100%", borderCollapse: "separate", borderSpacing: 0, fontSize: 14 }}>
          <thead>
            <tr>
              {block.head.map((h, i) => (
                <Box
                  key={i}
                  component="th"
                  scope="col"
                  sx={{ ...cell, textAlign: right(i), bgcolor: "var(--color-bg2)", fontWeight: 600, fontSize: 13, color: "var(--color-text2)", whiteSpace: "nowrap" }}
                >
                  {h}
                </Box>
              ))}
            </tr>
          </thead>
          <tbody>
            {block.rows.map((row, r) => (
              <tr key={r}>
                {row.map((c, i) => (
                  <Box
                    key={i}
                    component={i === 0 ? "th" : "td"}
                    {...(i === 0 ? { scope: "row" } : {})}
                    sx={{ ...cell, textAlign: right(i), fontWeight: i === 0 ? 500 : 400, ...(r === block.rows.length - 1 && !block.foot ? { borderBottom: 0 } : {}) }}
                  >
                    <Inline text={c} ctx={ctx} boldColor="var(--color-primary)" />
                  </Box>
                ))}
              </tr>
            ))}
          </tbody>
          {block.foot ? (
            <tfoot>
              <tr>
                {block.foot.map((c, i) => (
                  <Box key={i} component="td" sx={{ ...cell, textAlign: right(i), fontWeight: 700, borderTop: "1px solid var(--color-line)", borderBottom: 0, bgcolor: "var(--color-bg2)" }}>
                    {c}
                  </Box>
                ))}
              </tr>
            </tfoot>
          ) : null}
        </Box>
      </Box>
    </Box>
  );
};

export default TableBlock;
