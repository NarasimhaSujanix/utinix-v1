// Read-only data displays: figures, charts, lists, chips and people.
import Avatar from "@mui/material/Avatar";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import LinearProgress from "@mui/material/LinearProgress";
import Link from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import type { ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import type { BreakdownItem, KeyValue, ListItem, MaturityLevel, Notice, PipelineStep, Series, Stat, TraceSpan } from "../api/types/common";
import type { Tone } from "../theme";
import { swatches, toneColors } from "../theme";
import { Icon } from "./Icon";
import { Inline } from "./layout";
import { statusTones } from "./statusTones";

export function toneFor(label: string): Tone {
  return statusTones[label] ?? "mut";
}

export function StatusChip({ label, tone }: { label: string; tone?: Tone }) {
  const theme = useTheme();
  const [bg, fg] = toneColors(theme.palette.mode, tone ?? toneFor(label));
  return <Chip size="small" label={label} sx={{ bgcolor: bg, color: fg, height: 22, fontSize: 12 }} />;
}

export function Tags({ items }: { items: string[] }) {
  return <Inline>{items.map((t) => <StatusChip key={t} label={t} />)}</Inline>;
}

const avatarColours: [string, string][] = [["#CAA174", "#402C18"], ["#4FBAB1", "#17403E"], ["#BC5252", "#FDFBFB"], ["#DCDADA", "#3F3B3B"], ["#BAAF50", "#403C17"], ["#C97499", "#40182A"], ["#9F6F3C", "#F1E9DE"], ["#3A9E96", "#DAEDEA"]];

export function PersonAvatar({ name, size = 26 }: { name: string; size?: number }) {
  const initials = name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  let h = 0;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  const [bg, fg] = avatarColours[h % avatarColours.length] ?? ["#DCDADA", "#272424"];
  return <Avatar title={name} sx={{ width: size, height: size, fontSize: Math.round(size * 0.38), bgcolor: bg, color: fg }}>{initials}</Avatar>;
}

export function HealthDot({ tone }: { tone: Tone }) {
  const theme = useTheme();
  const [, fg] = toneColors(theme.palette.mode, tone);
  return <Box component="span" aria-hidden sx={{ width: 8, height: 8, borderRadius: "50%", bgcolor: fg, display: "inline-block", flex: "none" }} />;
}

export function Meter({ pct }: { pct: number }) {
  return <LinearProgress variant="determinate" value={pct} sx={{ flex: 1, minWidth: 60, height: 6, borderRadius: 3 }} aria-label={`${String(pct)}%`} />;
}

export function LevelLadder({ level, of = 5 }: { level: number; of?: number }) {
  return (
    <Box sx={{ display: "flex", gap: 0.4 }} role="img" aria-label={`Level ${String(level)} of ${String(of)}`}>
      {Array.from({ length: of }, (_, i) => <Box key={i} sx={{ width: 10, height: 10, borderRadius: 0.5, bgcolor: i < level ? "primary.main" : "action.disabledBackground" }} />)}
    </Box>
  );
}

export function Trend({ dir }: { dir: "up" | "down" }) {
  return <Box component="span" aria-label={dir === "up" ? "Rising" : "Falling"} sx={{ color: dir === "up" ? "success.main" : "error.main", fontWeight: 700 }}>{dir === "up" ? "▲" : "▼"}</Box>;
}

const statIcon: Record<Stat["tone"], string> = { ok: "check", warn: "alert", err: "x", pri: "act", sec: "bar", mut: "info" };

export function StatGrid({ stats }: { stats: Stat[] | undefined }) {
  const theme = useTheme();
  if (!stats?.length) return null;
  return (
    <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: "repeat(auto-fit, minmax(min(180px, 100%), 1fr))" }}>
      {stats.map((k) => {
        const [bg, fg] = toneColors(theme.palette.mode, k.tone);
        return (
          <Card key={k.label}>
            <CardContent sx={{ display: "flex", gap: 1.75, alignItems: "center" }}>
              <Box sx={{ width: 44, height: 44, borderRadius: "50%", bgcolor: bg, color: fg, display: "grid", placeItems: "center", flex: "none" }}>
                <Icon name={k.icon ?? statIcon[k.tone]} />
              </Box>
              <Box sx={{ minWidth: 0 }}>
                <Typography sx={{ fontSize: 24, fontWeight: 700, lineHeight: 1.2 }}>{k.value}</Typography>
                <Typography variant="caption" color="text.secondary" sx={{ display: "block", fontSize: 12.5 }}>{k.label}</Typography>
                {k.note ? <Typography variant="caption" color="text.secondary">{k.note}</Typography> : null}
              </Box>
            </CardContent>
          </Card>
        );
      })}
    </Box>
  );
}

export function BarChart({ series }: { series: Series | undefined }) {
  const theme = useTheme();
  if (!series) return null;
  const c = swatches(theme.palette.mode);
  const { values, labels } = series;
  const max = Math.max(1, ...values);
  return (
    <Box role="img" aria-label={`Bar chart, ${String(values.length)} values, latest ${String(values.at(-1) ?? 0)}${series.unit ? ` ${series.unit}` : ""}`}>
      <Box sx={{ display: "flex", alignItems: "flex-end", gap: 0.75, height: 180 }}>
        {values.map((v, i) => (
          <Tooltip key={i} title={`${labels[i] || `#${String(i + 1)}`}: ${String(v)}`}>
            <Box sx={{ flex: 1, height: `${String((v / max) * 100)}%`, minHeight: 2, borderRadius: "3px 3px 0 0", bgcolor: i === values.length - 1 ? c.pri : c.secM }} />
          </Tooltip>
        ))}
      </Box>
      <Box sx={{ display: "flex", gap: 0.5, mt: 0.5 }}>
        {values.map((_, i) => <Typography key={i} variant="caption" color="text.secondary" sx={{ flex: 1, whiteSpace: "nowrap" }}>{labels[i] ?? ""}</Typography>)}
      </Box>
    </Box>
  );
}

export function Breakdown({ items }: { items: BreakdownItem[] | undefined }) {
  return (
    <Stack spacing={1.25}>
      {(items ?? []).map((b) => (
        <Box key={b.label}>
          <Stack direction="row" sx={{ mb: 0.5 }}>
            <Typography variant="body2" sx={{ flex: 1 }}>{b.label}</Typography>
            <Typography variant="body2" sx={{ fontWeight: 700 }}>{b.value}</Typography>
          </Stack>
          <LinearProgress variant="determinate" value={b.pct} sx={{ height: 6, borderRadius: 3 }} aria-label={b.label} />
        </Box>
      ))}
    </Stack>
  );
}

/** Label and value pairs (.kv). Values may be text or small elements such as links. */
export function KeyValues({ items }: { items: (KeyValue | { label: string; value: ReactNode })[] | undefined }) {
  return (
    <Box component="dl" sx={{ display: "grid", gridTemplateColumns: "minmax(120px, auto) 1fr", columnGap: 2, rowGap: 1, m: 0 }}>
      {(items ?? []).map((kv) => (
        <Box key={kv.label} sx={{ display: "contents" }}>
          <Typography component="dt" variant="body2" color="text.secondary">{kv.label}</Typography>
          <Typography component="dd" variant="body2" sx={{ m: 0 }}>{kv.value}</Typography>
        </Box>
      ))}
    </Box>
  );
}

export function ItemList({ items }: { items: ListItem[] | undefined }) {
  return (
    <Stack spacing={1}>
      {(items ?? []).map((it, i) => {
        const label: ReactNode = it.to ? <Link component={RouterLink} to={it.to} underline="hover">{it.label}</Link> : it.label;
        return (
          <Stack key={i} direction="row" spacing={1} sx={{ alignItems: "center", fontSize: 14 }}>
            {it.health ? <HealthDot tone={it.health} /> : null}
            {it.person ? <PersonAvatar name={it.person} size={24} /> : null}
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Box component="span" sx={{ display: "block" }}>{label}</Box>
              {it.note ? <Typography variant="caption" color="text.secondary">{it.note}</Typography> : null}
            </Box>
            {it.value ? <Typography variant="body2" color="text.secondary">{it.value}</Typography> : null}
            {it.status ? <StatusChip label={it.status} /> : null}
          </Stack>
        );
      })}
    </Stack>
  );
}

export function Pipeline({ steps }: { steps: PipelineStep[] | undefined }) {
  return (
    <Box component="ol" sx={{ display: "flex", flexWrap: "wrap", m: 0, p: 0, listStyle: "none" }}>
      {(steps ?? []).map((s) => (
        <Box
          component="li"
          key={s.label}
          sx={{
            flex: "1 1 110px", minWidth: 110, p: 1.5, display: "flex", flexDirection: "column", gap: 0.5,
            bgcolor: "background.paper", border: 1, borderColor: "divider",
            "& + &": { borderLeft: 0 },
            "&:first-of-type": { borderRadius: "12px 0 0 12px" },
            "&:last-of-type": { borderRadius: "0 12px 12px 0" },
          }}
        >
          <Typography variant="caption" color="text.secondary">{s.label}</Typography>
          <Typography sx={{ fontWeight: 700, fontSize: 20, lineHeight: 1.2 }}>{s.value}</Typography>
          <Typography variant="caption" color="text.secondary">{s.note}</Typography>
        </Box>
      ))}
    </Box>
  );
}

export function MaturityLevels({ levels }: { levels: MaturityLevel[] | undefined }) {
  return (
    <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" }}>
      {(levels ?? []).map((l) => (
        <Paper key={l.level} variant="outlined" sx={{ p: 1.5, borderColor: l.current ? "primary.main" : "divider", borderWidth: l.current ? 2 : 1 }}>
          <Typography sx={{ fontWeight: 700, fontSize: 22, color: "primary.main" }}>{l.level}</Typography>
          <Typography sx={{ fontWeight: 700 }}>{l.title}</Typography>
          <Typography variant="body2" color="text.secondary">{l.description}</Typography>
        </Paper>
      ))}
    </Box>
  );
}

export function TraceWaterfall({ spans }: { spans: TraceSpan[] | undefined }) {
  return (
    <Stack spacing={1}>
      {(spans ?? []).map((r, i) => (
        <Box key={i} sx={{ display: "grid", gridTemplateColumns: "140px 1fr 70px", gap: 1, alignItems: "center" }}>
          <Typography variant="body2" sx={{ fontWeight: 700 }}>{r.label}</Typography>
          <Box sx={{ position: "relative", height: 10, bgcolor: "action.hover", borderRadius: 1 }}>
            <Box sx={{ position: "absolute", left: `${String(r.start)}%`, width: `${String(Math.max(r.width, 0.5))}%`, top: 0, bottom: 0, bgcolor: "primary.main", borderRadius: 1 }} />
          </Box>
          <Typography variant="caption" color="text.secondary" sx={{ textAlign: "right" }}>{r.duration}</Typography>
          {r.note ? <Typography variant="caption" color="text.secondary" sx={{ gridColumn: "2 / 4", mt: -0.5 }}>{r.note}</Typography> : null}
        </Box>
      ))}
    </Stack>
  );
}

export function NoticeBanner({ notice, actions }: { notice: Notice | undefined; actions?: ReactNode }) {
  const theme = useTheme();
  if (!notice) return null;
  const [bg, fg] = toneColors(theme.palette.mode, "sec");
  return (
    <Paper elevation={0} sx={{ p: 2, bgcolor: bg, color: fg, display: "flex", gap: 2, alignItems: "center", flexWrap: "wrap" }}>
      <Icon name="shield" sx={{ fontSize: 36 }} />
      <Box sx={{ flex: "1 1 280px" }}>
        <Typography sx={{ fontWeight: 700, fontSize: 17 }}>{notice.title}</Typography>
        <Typography variant="body2">{notice.text}</Typography>
      </Box>
      {actions}
    </Paper>
  );
}

/** Short lines of text, one per row. */
export function Lines({ items }: { items: string[] | undefined }) {
  return <Stack spacing={0.75}>{(items ?? []).map((t, i) => <Typography key={i} variant="body2">{t}</Typography>)}</Stack>;
}
