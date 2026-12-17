// The reader's default page: the invariants I-1 to I-11, and which layers enforce each.
import { Link } from "react-router";
import type { Invariant, LayerSummary } from "@/api/types";
import { inPathOrder, layerHref, layerMeta } from "@/features/layers/parts";
import { Badge, cn, Empty, Panel, rowClass, Table, Td, Th } from "@/ui";

export function InvariantsTable({
  invariants,
  layers,
  focused,
}: {
  invariants: readonly Invariant[];
  /** Undefined while the overview is loading or if it failed: the column shows a dash. */
  layers: readonly LayerSummary[] | undefined;
  /** The invariant id named in the address, shown marked. */
  focused: string;
}) {
  const ordered = layers ? inPathOrder(layers) : [];
  return (
    <Panel
      flush
      title="Invariants"
      hint="Each has an automated test. A failing invariant test blocks merge in every phase."
    >
      {invariants.length === 0 ? (
        <Empty title="No invariants found">
          The console API read no invariant table from AGENTS.md.
        </Empty>
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>ID</Th>
              <Th>Invariant</Th>
              <Th>Enforced by</Th>
            </tr>
          </thead>
          <tbody>
            {invariants.map((invariant) => {
              const enforcers = ordered.filter((layer) => layer.invariants.includes(invariant.id));
              return (
                <tr
                  key={invariant.id}
                  id={invariant.id}
                  className={cn(rowClass, "scroll-mt-4", focused === invariant.id && "bg-hover")}
                >
                  <Td>
                    <Badge tone={focused === invariant.id ? "solid" : "neutral"} className="mono">
                      {invariant.id}
                    </Badge>
                  </Td>
                  <Td className="w-full py-2.5 text-ink">{invariant.text}</Td>
                  <Td className="py-2.5">
                    {enforcers.length === 0 ? (
                      <span className="block w-56 text-ink-4">{layers ? "No layer named" : "—"}</span>
                    ) : (
                      <ul className="flex w-56 flex-wrap gap-x-3 gap-y-1">
                        {enforcers.map((layer) => {
                          const meta = layerMeta(layer.id);
                          return (
                            <li key={layer.id}>
                              <Link
                                to={layerHref(layer.id)}
                                className="inline-flex items-center gap-1.5 whitespace-nowrap text-ink-2 transition-colors hover:text-ink"
                              >
                                <meta.icon
                                  className="size-4 text-ink-3"
                                  strokeWidth={1.75}
                                  aria-hidden
                                />
                                {layer.name}
                              </Link>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </Td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      )}
    </Panel>
  );
}
