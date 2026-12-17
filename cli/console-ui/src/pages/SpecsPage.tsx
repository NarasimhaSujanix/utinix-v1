// The reader: every written rule, decision, contract and runbook of the system in one place.
// The list on the left selects; the document on the right is rendered from the repo as it is.
import { Copy, FileQuestion } from "lucide-react";
import { useEffect } from "react";
import { useLocation, useParams } from "react-router";
import { toast } from "sonner";
import { useDoc, useOverview, useSpecs } from "@/api/hooks";
import type { Doc } from "@/api/types";
import { InvariantsTable } from "@/features/specs/InvariantsTable";
import { Source } from "@/features/specs/Source";
import { SpecsNav } from "@/features/specs/SpecsNav";
import { num } from "@/lib/format";
import { docHref, isReadableDoc, Markdown } from "@/ui/Markdown";
import { Badge, Empty, ErrorNote, IconButton, Mono, PageHeader, Panel, Skeleton } from "@/ui";

function fragmentOf(hash: string): string {
  const raw = hash.startsWith("#") ? hash.slice(1) : hash;
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw; // A stray "%" in the address: use it as written.
  }
}

/** After a document is on the page, bring the heading or row named in the address into view. */
function useScrollToFragment(fragment: string, ready: boolean) {
  useEffect(() => {
    if (!ready || fragment === "") return;
    // One frame later, so this runs after the shell's own scroll to the top of a new page.
    const frame = requestAnimationFrame(() => {
      document.getElementById(fragment)?.scrollIntoView({ block: "start" });
    });
    return () => {
      cancelAnimationFrame(frame);
    };
  }, [fragment, ready]);
}

async function copyPath(path: string) {
  try {
    await navigator.clipboard.writeText(path);
    toast("Path copied");
  } catch (error) {
    toast.error("Could not copy the path", {
      description: error instanceof Error ? error.message : "The browser refused clipboard access.",
    });
  }
}

function Document({ doc }: { doc: Doc }) {
  const lines = doc.text === "" ? 0 : doc.text.replace(/\n$/, "").split("\n").length;
  return (
    <Panel
      flush
      title={doc.title !== "" ? doc.title : doc.path}
      hint={<Mono>{doc.path}</Mono>}
      actions={
        <>
          <span className="tnum text-xs whitespace-nowrap text-ink-3">{num(lines)} lines</span>
          <Badge>{doc.format === "yaml" ? "YAML" : "Markdown"}</Badge>
          <IconButton
            icon={Copy}
            label="Copy the path"
            onClick={() => {
              void copyPath(doc.path);
            }}
          />
        </>
      }
    >
      {doc.text.trim() === "" ? (
        <Empty title="This file is empty">
          <Mono>{doc.path}</Mono> exists but has nothing in it.
        </Empty>
      ) : doc.format === "yaml" ? (
        <Source text={doc.text} label={doc.path} yaml />
      ) : (
        <div className="px-6 py-5">
          <Markdown text={doc.text} basePath={doc.path} className="max-w-3xl" />
        </div>
      )}
    </Panel>
  );
}

function Reader({ path, fragment }: { path: string; fragment: string }) {
  const readable = isReadableDoc(path);
  const doc = useDoc(readable ? path : undefined);
  useScrollToFragment(fragment, doc.data !== undefined);

  if (!readable) {
    return (
      <Panel>
        <Empty icon={FileQuestion} title="Not readable here">
          <Mono>{path}</Mono> is not markdown or YAML. The console shows only those; open the file
          in the repo instead.
        </Empty>
      </Panel>
    );
  }
  if (doc.data) return <Document doc={doc.data} />;
  if (doc.error !== null) {
    return (
      <div className="space-y-3">
        <ErrorNote error={doc.error} what={path} />
        <p className="max-w-2xl text-sm text-ink-3">
          The console serves markdown and YAML from <Mono>docs/</Mono>, <Mono>contracts/</Mono>, the
          layer READMEs and the <Mono>AGENTS.md</Mono> files, and nothing else.
        </p>
      </div>
    );
  }
  return (
    <Panel title={<Skeleton className="h-4 w-56" />} hint={<Mono>{path}</Mono>}>
      <div className="max-w-3xl space-y-3" aria-busy="true" aria-label="Loading the document">
        <Skeleton className="h-6 w-1/2" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-11/12" />
        <Skeleton className="h-4 w-4/5" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-2/3" />
      </div>
    </Panel>
  );
}

function NavLoading() {
  return (
    <div
      className="space-y-3 rounded-lg border border-line bg-surface p-4"
      aria-busy="true"
      aria-label="Loading the list of documents"
    >
      {["w-24", "w-48", "w-40", "w-24", "w-44", "w-36", "w-48", "w-28", "w-40"].map((width, index) => (
        <Skeleton key={index} className={`h-4 ${width}`} />
      ))}
    </div>
  );
}

export default function SpecsPage() {
  const params = useParams();
  const location = useLocation();
  const path = params["*"] ?? "";
  const fragment = fragmentOf(location.hash);
  const specs = useSpecs();
  const overview = useOverview();
  useScrollToFragment(fragment, path === "" && specs.data !== undefined);

  return (
    <>
      <PageHeader
        title="Specs"
        subtitle="The invariants, decisions, contracts, guides and runbooks, read straight from the repo."
      />
      <div className="grid grid-cols-[18rem_minmax(0,1fr)] items-start gap-5 min-[1500px]:grid-cols-[20rem_minmax(0,1fr)]">
        <div className="sticky top-6">
          {specs.data ? (
            <SpecsNav
              specs={specs.data}
              selected={path === "" ? `/specs${location.hash}` : docHref(path)}
            />
          ) : specs.error !== null ? (
            <ErrorNote error={specs.error} what="the list of documents" />
          ) : (
            <NavLoading />
          )}
        </div>
        <div className="min-w-0">
          {path !== "" ? (
            <Reader key={path} path={path} fragment={fragment} />
          ) : specs.data ? (
            <InvariantsTable
              invariants={specs.data.invariants}
              layers={overview.data?.layers}
              focused={fragment}
            />
          ) : specs.error !== null ? (
            <Panel>
              <Empty title="The invariants could not be loaded">
                They are the table in <Mono>AGENTS.md</Mono> at the root of the repo.
              </Empty>
            </Panel>
          ) : (
            <Panel title="Invariants">
              <div className="space-y-3" aria-busy="true" aria-label="Loading the invariants">
                {["w-11/12", "w-4/5", "w-full", "w-3/4", "w-5/6", "w-2/3"].map((width, index) => (
                  <Skeleton key={index} className={`h-4 ${width}`} />
                ))}
              </div>
            </Panel>
          )}
        </div>
      </div>
    </>
  );
}
