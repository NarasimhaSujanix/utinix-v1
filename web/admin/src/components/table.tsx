// Tables for list endpoints: client-side search and paging over { items } responses.
import Box from "@mui/material/Box";
import InputAdornment from "@mui/material/InputAdornment";
import Link from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TablePagination from "@mui/material/TablePagination";
import TableRow from "@mui/material/TableRow";
import TextField from "@mui/material/TextField";
import type { UseQueryResult } from "@tanstack/react-query";
import { useMemo, useState, type KeyboardEvent, type ReactNode } from "react";
import { Link as RouterLink } from "react-router";
import type { ListResponse } from "../api/types/common";
import { LevelLadder, Meter, PersonAvatar, StatusChip, Tags, Trend } from "./data";
import { Icon } from "./Icon";
import { LoadError, Loading } from "./layout";

export interface Column<T> {
  label: string;
  width?: string;
  align?: "right";
  render: (row: T) => ReactNode;
}

function flatText(v: unknown): string {
  if (typeof v === "string" || typeof v === "number") return String(v);
  if (Array.isArray(v)) return v.map(flatText).join(" ");
  if (v && typeof v === "object") return Object.values(v).map(flatText).join(" ");
  return "";
}

/** A table over a list query. With onRowClick, each row opens something (a side panel, usually) by click or Enter. */
/** As in the design, a table shows every row; `paged` adds a search box and pages of 10 for long lists. */
export function DataTable<T extends { id: string }>({ query, ...rest }: { query: UseQueryResult<ListResponse<T>> } & Omit<RowTableProps<T>, "rows">) {
  if (query.isPending) return <Loading />;
  if (query.isError) return <LoadError error={query.error} />;
  return <RowTable rows={query.data.items} {...rest} />;
}

interface RowTableProps<T> {
  rows: T[];
  columns: Column<T>[];
  onRowClick?: (row: T) => void;
  rowLabel?: (row: T) => string;
  paged?: boolean;
  /** Shown when there are no rows. */
  empty?: string;
}

/** The same table over rows the page already has (filtered or derived on the page). */
export function RowTable<T extends { id: string }>({ rows, columns, onRowClick, rowLabel, paged: pagedOpt = false, empty = "Nothing to show" }: RowTableProps<T>) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [perPage, setPerPage] = useState(10);
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return q ? rows.filter((r) => flatText(r).toLowerCase().includes(q)) : rows;
  }, [rows, search]);
  const paged = pagedOpt && rows.length > 10;
  const shown = paged ? filtered.slice(page * perPage, page * perPage + perPage) : filtered;
  return (
    <Paper variant="outlined" sx={{ overflow: "hidden" }}>
      {pagedOpt && rows.length > 8 ? (
        <Box sx={{ p: 1.5, borderBottom: 1, borderColor: "divider" }}>
          <TextField
            size="small"
            placeholder="Search this table"
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(0); }}
            sx={{ width: { xs: "100%", sm: 320 } }}
            slotProps={{ input: { startAdornment: <InputAdornment position="start"><Icon name="search" fontSize="small" /></InputAdornment> }, htmlInput: { "aria-label": "Search this table" } }}
          />
        </Box>
      ) : null}
      <TableContainer>
        <Table size="small">
          <TableHead>
            <TableRow>
              {columns.map((c, i) => <TableCell key={i} align={c.align ?? "left"} sx={{ width: c.width, whiteSpace: "nowrap" }}>{c.label}</TableCell>)}
            </TableRow>
          </TableHead>
          <TableBody>
            {shown.map((r) => (
              <TableRow
                key={r.id}
                hover
                {...(onRowClick
                  ? {
                      tabIndex: 0,
                      role: "button",
                      "aria-label": rowLabel?.(r),
                      onClick: () => { onRowClick(r); },
                      onKeyDown: (e: KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onRowClick(r); } },
                      sx: { cursor: "pointer" },
                    }
                  : {})}
              >
                {columns.map((c, j) => (
                  <TableCell key={j} component={j === 0 ? "th" : "td"} scope={j === 0 ? "row" : undefined} align={c.align ?? "left"}>{c.render(r)}</TableCell>
                ))}
              </TableRow>
            ))}
            {shown.length === 0 ? <TableRow><TableCell colSpan={columns.length} align="center" sx={{ color: "text.secondary", py: 4 }}>{empty}</TableCell></TableRow> : null}
          </TableBody>
        </Table>
      </TableContainer>
      {paged ? (
        <TablePagination
          component="div"
          count={filtered.length}
          page={page}
          rowsPerPage={perPage}
          rowsPerPageOptions={[10, 25, 50]}
          onPageChange={(_, p) => { setPage(p); }}
          onRowsPerPageChange={(e) => { setPerPage(Number(e.target.value)); setPage(0); }}
        />
      ) : null}
    </Paper>
  );
}

export interface RichCellProps {
  text?: string | undefined;
  note?: string | undefined;
  status?: string | undefined;
  tags?: string[] | undefined;
  person?: string | undefined;
  to?: string | undefined;
  pct?: number | undefined;
  level?: number | undefined;
  trend?: "up" | "down" | undefined;
  bold?: boolean;
  code?: boolean;
}

/** One table cell: text with an optional note, chip, tags, avatar, link, meter, level or trend. */
export function RichCell({ text, note, status, tags, person, to, pct, level, trend, bold = false, code = false }: RichCellProps) {
  const main = text === undefined || text === "" ? null : to
    ? <Link component={RouterLink} to={to} underline="hover" sx={{ fontWeight: bold ? 700 : undefined }}>{text}</Link>
    : <Box component={code ? "code" : "span"} sx={{ fontWeight: bold ? 700 : undefined, ...(code ? { fontFamily: "ui-monospace, monospace", fontSize: 12.5 } : {}) }}>{text}</Box>;
  return (
    <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap", minWidth: 0 }}>
      {person ? <PersonAvatar name={person} /> : null}
      {main || note ? (
        <Box sx={{ display: "flex", flexDirection: "column", minWidth: 0 }}>
          {main}
          {note ? <Box component="span" sx={{ color: "text.secondary", fontSize: 12.5 }}>{note}</Box> : null}
        </Box>
      ) : null}
      {trend ? <Trend dir={trend} /> : null}
      {status ? <StatusChip label={status} /> : null}
      {tags?.length ? <Tags items={tags} /> : null}
      {pct !== undefined ? <Meter pct={pct} /> : null}
      {level !== undefined ? <LevelLadder level={level} /> : null}
    </Box>
  );
}
