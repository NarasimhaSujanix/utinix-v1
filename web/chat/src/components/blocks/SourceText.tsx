import { Box, Typography } from "@mui/material";
import Inline from "./Inline";
import { sourceParts } from "./sourceParts";

const cell = {
  p: "6px 10px",
  borderBottom: "1px solid var(--color-line)",
  fontSize: 13,
  textAlign: "left" as const,
  verticalAlign: "top" as const,
};

/** A cited passage drawn as the document lays it out: tables, lists and paragraphs. */
const SourceText = ({ text }: { text: string }): JSX.Element => (
  <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
    {sourceParts(text).map((part, i) => {
      switch (part.kind) {
        case "table":
          return (
            <Box key={i} sx={{ overflowX: "auto", border: "1px solid var(--color-line)", borderRadius: "8px" }}>
              <Box component="table" sx={{ borderCollapse: "collapse", width: "100%", fontStyle: "normal" }}>
                {part.head ? (
                  <Box component="thead">
                    <Box component="tr" sx={{ bgcolor: "var(--color-surface2, rgba(0,0,0,0.03))" }}>
                      {part.head.map((h, j) => (
                        <Box key={j} component="th" scope="col" sx={{ ...cell, fontWeight: 600 }}>
                          <Inline text={h} />
                        </Box>
                      ))}
                    </Box>
                  </Box>
                ) : null}
                <Box component="tbody">
                  {part.rows.map((row, r) => (
                    <Box key={r} component="tr" sx={{ "&:last-of-type td": { borderBottom: 0 } }}>
                      {row.map((c, j) => (
                        <Box key={j} component="td" sx={cell}>
                          <Inline text={c} />
                        </Box>
                      ))}
                    </Box>
                  ))}
                </Box>
              </Box>
            </Box>
          );
        case "list": {
          const Tag = part.ordered ? "ol" : "ul";
          return (
            <Box key={i} component={Tag} sx={{ m: 0, pl: 2.5, display: "flex", flexDirection: "column", gap: 0.5 }}>
              {part.items.map((item, j) => (
                <Typography key={j} component="li" variant="body2">
                  <Inline text={item} />
                </Typography>
              ))}
            </Box>
          );
        }
        case "heading":
          return (
            <Typography key={i} variant="body2" sx={{ fontWeight: 700, fontStyle: "normal" }}>
              <Inline text={part.text} />
            </Typography>
          );
        default:
          return (
            <Typography key={i} variant="body2">
              <Inline text={part.text} />
            </Typography>
          );
      }
    })}
  </Box>
);

export default SourceText;
