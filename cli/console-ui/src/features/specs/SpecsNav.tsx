// The reader's left column: everything written down about the system, grouped and searchable.
import { Check, Search, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import type { Specs } from "@/api/types";
import { docHref } from "@/ui/Markdown";
import { Badge, cn, StatusDot } from "@/ui";
import { StatusBadge } from "./DocKind";

interface Entry {
  key: string;
  title: string;
  /** Shown as the browser tooltip: the path, or the full text. */
  detail: string;
  /** Lower-case text the search box matches against. */
  haystack: string;
  /** Where it opens. Entries without one are listed, not opened. */
  to?: string;
  /** A short identifier set in mono before the title: "I-5". */
  lead?: string;
  mono?: boolean;
  trailing?: ReactNode;
}

interface Group {
  id: string;
  title: string;
  note?: string;
  empty: string;
  entries: Entry[];
}

const CONTRACT_KIND: Record<Specs["contracts"][number]["kind"], string> = {
  openapi: "OpenAPI",
  sse: "SSE",
  blocks: "Blocks",
  policy: "Policy",
};

function fileName(path: string): string {
  return path.slice(path.lastIndexOf("/") + 1);
}

function buildGroups(specs: Specs, searching: boolean): Group[] {
  const { invariants } = specs;
  const first = invariants[0];
  const last = invariants[invariants.length - 1];
  const docEntry = (doc: Specs["docs"][number]): Entry => ({
    key: doc.path,
    title: doc.title !== "" ? doc.title : fileName(doc.path),
    detail: doc.path,
    haystack: `${doc.title} ${doc.path} ${doc.status ?? ""}`.toLowerCase(),
    to: docHref(doc.path),
    ...(doc.status !== undefined && doc.status !== ""
      ? { trailing: <StatusBadge status={doc.status} /> }
      : {}),
  });

  return [
    {
      id: "invariants",
      title: "Invariants",
      empty: "None found in AGENTS.md",
      // One entry for the whole table; a search lists the invariants it matches one by one.
      entries:
        searching || first === undefined || last === undefined
          ? invariants.map((invariant) => ({
              key: invariant.id,
              title: invariant.text,
              lead: invariant.id,
              detail: invariant.text,
              haystack: `${invariant.id} ${invariant.text}`.toLowerCase(),
              to: `/specs#${encodeURIComponent(invariant.id)}`,
            }))
          : [
              {
                key: "invariants",
                title: `${first.id} to ${last.id}`,
                detail: "The rules every layer must keep",
                haystack: "",
                to: "/specs",
                trailing: <span className="tnum text-xs text-ink-3">{invariants.length}</span>,
              },
            ],
    },
    {
      id: "adrs",
      title: "Decisions",
      empty: "No ADRs yet",
      entries: specs.adrs.map(docEntry),
    },
    {
      id: "guides",
      title: "Guides and runbooks",
      empty: "None yet",
      entries: specs.docs.filter((doc) => doc.kind !== "readme").map(docEntry),
    },
    {
      id: "readmes",
      title: "Layer READMEs",
      empty: "No layer has a README yet",
      entries: specs.docs.filter((doc) => doc.kind === "readme").map(docEntry),
    },
    {
      id: "contracts",
      title: "Contracts",
      empty: "No contract files yet",
      entries: specs.contracts.map((contract) => ({
        key: contract.path,
        title: contract.path.replace(/^contracts\//, ""),
        detail: contract.path,
        haystack: `${contract.path} ${contract.kind}`.toLowerCase(),
        to: docHref(contract.path),
        mono: true,
        trailing: (
          <span className="tnum text-xs whitespace-nowrap text-ink-3">
            {CONTRACT_KIND[contract.kind]}
            {contract.operations > 0 &&
              `, ${contract.operations} ${contract.operations === 1 ? "operation" : "operations"}`}
          </span>
        ),
      })),
    },
    {
      id: "plans",
      title: "Plans",
      note: "PDFs: listed, not shown here",
      empty: "No plans",
      entries: specs.plans.map((plan) => ({
        key: plan.path,
        title: plan.title !== "" ? plan.title : fileName(plan.path),
        detail: plan.path,
        haystack: `${plan.title} ${plan.path}`.toLowerCase(),
        trailing: <Badge tone="ghost">PDF</Badge>,
      })),
    },
    {
      id: "walls",
      title: "Module walls",
      note: "import-linter contracts",
      empty: "No import-linter contracts",
      entries: specs.walls.map((wall) => ({
        key: wall.name,
        title: wall.name,
        detail:
          wall.kept === null
            ? "import-linter has not been run"
            : wall.kept
              ? "No import crosses this wall"
              : "An import crosses this wall",
        haystack: `${wall.name} ${wall.kept === null ? "not run" : wall.kept ? "kept" : "broken"}`,
        mono: true,
        trailing:
          wall.kept === null ? (
            <span className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap text-ink-3">
              <StatusDot tone="off" />
              not run
            </span>
          ) : wall.kept ? (
            <span className="inline-flex items-center gap-1 text-xs whitespace-nowrap text-ink-2">
              <Check className="size-3.5" strokeWidth={1.75} aria-hidden />
              kept
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 text-xs whitespace-nowrap text-down">
              <StatusDot tone="down" />
              broken
            </span>
          ),
      })),
    },
  ];
}

const ROW = "flex min-h-8 items-center gap-2 rounded-md px-2 py-1 text-sm";

function EntryRow({ entry, selected }: { entry: Entry; selected: boolean }) {
  const body = (
    <>
      {entry.lead !== undefined && (
        <span className="mono shrink-0 text-xs text-ink-3">{entry.lead}</span>
      )}
      <span className={cn("min-w-0 flex-1 truncate", entry.mono === true && "mono text-xs")}>
        {entry.title}
      </span>
      {entry.trailing}
    </>
  );
  if (entry.to === undefined) {
    return (
      <div title={entry.detail} className={cn(ROW, "text-ink-2")}>
        {body}
      </div>
    );
  }
  return (
    <Link
      to={entry.to}
      title={entry.detail}
      aria-current={selected ? "page" : undefined}
      className={cn(
        ROW,
        "transition-colors",
        selected ? "bg-hover text-ink" : "text-ink-2 hover:bg-hover hover:text-ink",
      )}
    >
      {body}
    </Link>
  );
}

export function SpecsNav({
  specs,
  selected,
}: {
  specs: Specs;
  /** The address of the open document, as `docHref` writes it; "/specs" for the default page. */
  selected: string;
}) {
  const [query, setQuery] = useState("");
  const terms = query.toLowerCase().split(/\s+/).filter((term) => term !== "");
  const searching = terms.length > 0;
  const groups = buildGroups(specs, searching).map((group) => ({
    ...group,
    matches: searching
      ? group.entries.filter((entry) => terms.every((term) => entry.haystack.includes(term)))
      : group.entries,
  }));
  const visible = searching ? groups.filter((group) => group.matches.length > 0) : groups;

  return (
    <nav aria-label="Documents" className="flex max-h-[calc(100dvh-6rem)] flex-col rounded-lg border border-line bg-surface">
      <div className="relative shrink-0 border-b border-line">
        <Search
          className="pointer-events-none absolute top-3 left-3.5 size-4 text-ink-3"
          strokeWidth={1.75}
          aria-hidden
        />
        <input
          type="search"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") setQuery("");
          }}
          placeholder="Search specs"
          aria-label="Search specs"
          autoComplete="off"
          spellCheck={false}
          className="h-10 w-full rounded-t-lg bg-transparent pr-9 pl-10 text-sm text-ink placeholder:text-ink-3 focus-visible:-outline-offset-2 [&::-webkit-search-cancel-button]:hidden"
        />
        {searching && (
          <button
            type="button"
            aria-label="Clear the search"
            onClick={() => {
              setQuery("");
            }}
            className="absolute top-2 right-2 inline-flex size-6 items-center justify-center rounded-md text-ink-3 transition-colors hover:bg-hover hover:text-ink"
          >
            <X className="size-4" strokeWidth={1.75} aria-hidden />
          </button>
        )}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-2">
        {visible.length === 0 ? (
          <p className="px-2 py-6 text-center text-sm text-ink-3">
            Nothing matches <span className="text-ink-2">{query.trim()}</span>.
          </p>
        ) : (
          visible.map((group) => (
            <section key={group.id} aria-labelledby={`specs-group-${group.id}`} className="pb-3 last:pb-0">
              <h2
                id={`specs-group-${group.id}`}
                className="eyebrow flex items-baseline gap-2 px-2 pt-1.5 pb-1"
              >
                <span>{group.title}</span>
                {group.id !== "invariants" && group.matches.length > 0 && (
                  <span className="tnum text-ink-4">{group.matches.length}</span>
                )}
                {group.note !== undefined && !searching && (
                  <span className="ml-auto truncate tracking-normal text-ink-4 normal-case">
                    {group.note}
                  </span>
                )}
              </h2>
              {group.matches.length === 0 ? (
                <p className="px-2 py-1 text-sm text-ink-4">{group.empty}</p>
              ) : (
                <ul>
                  {group.matches.map((entry) => (
                    <li key={entry.key}>
                      <EntryRow
                        entry={entry}
                        selected={
                          entry.to === selected ||
                          (entry.to === "/specs" && selected.startsWith("/specs#"))
                        }
                      />
                    </li>
                  ))}
                </ul>
              )}
            </section>
          ))
        )}
      </div>
    </nav>
  );
}
