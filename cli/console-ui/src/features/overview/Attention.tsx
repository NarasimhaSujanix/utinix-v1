// "Needs attention": the short list of things someone should act on, most urgent first.
// Every row is a link to where the action is; a service row also carries its controls.
import { ChevronRight, CircleCheck } from "lucide-react";
import { Link } from "react-router";
import type { Overview, Service } from "@/api/types";
import { inPathOrder, layerHref } from "@/features/layers/parts";
import { ServiceControls } from "@/features/services/ServiceControls";
import { gib } from "@/lib/format";
import { SERVICE_LABEL } from "@/lib/layers";
import { Empty, Panel, StatusDot, type Tone } from "@/ui";

interface Item {
  key: string;
  tone: Tone;
  title: string;
  detail: string;
  to: string;
  service?: Service;
}

export function attentionItems(overview: Overview): Item[] {
  const { host, layers, services } = overview;
  const layerName = new Map(layers.map((layer) => [layer.id, layer.name]));
  const items: Item[] = [];

  for (const service of services) {
    if (!service.required || service.state === "up") continue;
    const layer = layerName.get(service.layer) ?? service.layer;
    items.push({
      key: `service:${service.id}`,
      tone: service.state === "down" ? "down" : "warn",
      title: service.name,
      detail:
        service.state === "down"
          ? `Required by ${layer}, not answering`
          : `Required by ${layer}, ${SERVICE_LABEL[service.state].toLowerCase()}`,
      to: "/services",
      service,
    });
  }
  // Urgent first: a required service that is down outranks one that is only paused or starting.
  items.sort((a, b) => Number(b.tone === "down") - Number(a.tone === "down"));

  const { available_gib: free, floor_gib: floor } = host.memory;
  if (free < floor) {
    items.push({
      key: "memory",
      tone: "down",
      title: "Memory is under the floor",
      detail: `${gib(free)} GiB free, ${gib(floor - free)} GiB short of the ${gib(floor)} GiB that must stay free`,
      to: "/models",
    });
  }

  for (const service of services) {
    if (service.required || service.state !== "paused") continue;
    items.push({
      key: `service:${service.id}`,
      tone: "warn",
      title: service.name,
      detail: "Paused: it keeps its memory and its port but answers nothing",
      to: "/services",
      service,
    });
  }

  for (const layer of inPathOrder(layers)) {
    if (layer.build !== "stub") continue;
    items.push({
      key: `layer:${layer.id}`,
      tone: "off",
      title: `${layer.name} is not started`,
      detail: layer.owners.length > 0 ? `Owner: ${layer.owners.join(", ")}` : "No owner named",
      to: layerHref(layer.id),
    });
  }
  return items;
}

export function Attention({ overview }: { overview: Overview }) {
  const items = attentionItems(overview);
  const urgent = items.filter((item) => item.tone === "down" || item.tone === "warn").length;
  const waiting = items.length - urgent;
  const summary = [
    urgent > 0 ? `${urgent} to fix now` : "",
    waiting > 0 ? `${waiting} ${waiting === 1 ? "layer" : "layers"} not started` : "",
  ].filter((part) => part !== "");
  return (
    <Panel
      flush
      title="Needs attention"
      hint={summary.length > 0 ? summary.join(", ") : "Required services, memory, unbuilt layers"}
    >
      {items.length === 0 ? (
        <Empty icon={CircleCheck} title="Nothing needs attention">
          Every required service answers, memory is above the floor and every layer has code.
        </Empty>
      ) : (
        <ul>
          {items.map((item) => (
            <li
              key={item.key}
              className="flex min-h-12 items-center gap-2 border-b border-line pr-2 pl-4 transition-colors last:border-b-0 hover:bg-hover"
            >
              <Link to={item.to} className="flex min-w-0 flex-1 items-center gap-3 py-1.5">
                <StatusDot tone={item.tone} pulse={item.tone === "down"} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm text-ink">{item.title}</span>
                  <span className="block truncate text-xs text-ink-3">{item.detail}</span>
                </span>
              </Link>
              {item.service ? (
                <ServiceControls service={item.service} />
              ) : (
                <ChevronRight
                  className="mr-1.5 size-4 shrink-0 text-ink-4"
                  strokeWidth={1.75}
                  aria-hidden
                />
              )}
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
