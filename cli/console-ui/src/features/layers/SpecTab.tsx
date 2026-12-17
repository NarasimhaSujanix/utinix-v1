// A layer's Spec tab: its README, and the decisions, runbooks and contracts that concern it.
import { ArrowUpRight, FileText } from "lucide-react";
import { Link } from "react-router";
import type { LayerDetail } from "@/api/types";
import { KIND_LABEL, StatusBadge } from "@/features/specs/DocKind";
import { docHref, isReadableDoc, Markdown } from "@/ui/Markdown";
import { Badge, Empty, Mono, Panel } from "@/ui";

export function SpecTab({ layer, readmePath }: { layer: LayerDetail; readmePath: string }) {
  const related = layer.docs.filter((doc) => doc.path !== readmePath);
  return (
    <div className="grid grid-cols-3 items-start gap-4">
      <Panel
        className="col-span-2 min-w-0"
        title="README"
        hint={<Mono>{readmePath}</Mono>}
        actions={
          layer.readme !== "" && (
            <Link
              to={docHref(readmePath)}
              className="inline-flex items-center gap-1 text-xs whitespace-nowrap text-ink-2 hover:text-ink"
            >
              Open in Specs
              <ArrowUpRight className="size-3.5" strokeWidth={1.75} aria-hidden />
            </Link>
          )
        }
      >
        {layer.readme === "" ? (
          <Empty icon={FileText} title="No README yet">
            Each layer folder should have a README with its scope, its ports and its first tasks.
            This one has none, so there is no written spec to show.
          </Empty>
        ) : (
          <Markdown text={layer.readme} basePath={readmePath} className="max-w-3xl" />
        )}
      </Panel>
      <Panel
        flush
        className="min-w-0"
        title="Related documents"
        hint="Decisions, runbooks and contracts that name this layer"
      >
        {related.length === 0 ? (
          <p className="px-4 py-3 text-sm text-ink-3">No other document refers to this layer yet.</p>
        ) : (
          <ul>
            {related.map((doc) => {
              const body = (
                <>
                  <span className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate text-sm text-ink">{doc.title}</span>
                    {doc.status !== undefined && doc.status !== "" && (
                      <StatusBadge status={doc.status} />
                    )}
                    <Badge tone="ghost">{KIND_LABEL[doc.kind]}</Badge>
                  </span>
                  <span className="mono block truncate text-2xs text-ink-3">{doc.path}</span>
                </>
              );
              return (
                <li key={doc.path} className="border-b border-line last:border-b-0">
                  {isReadableDoc(doc.path) ? (
                    <Link
                      to={docHref(doc.path)}
                      className="block px-4 py-2 transition-colors hover:bg-hover"
                    >
                      {body}
                    </Link>
                  ) : (
                    // PDFs are listed, not rendered.
                    <div className="px-4 py-2">{body}</div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
    </div>
  );
}
