// "Running now": every service that answers, with where, how fast and for how long.
import { Link } from "react-router";
import type { Service } from "@/api/types";
import { ServiceControls, ServiceState } from "@/features/services/ServiceControls";
import { ms, uptime } from "@/lib/format";
import { layerMeta } from "@/features/layers/parts";
import { Empty, Panel, Tooltip } from "@/ui";

const HEAD = "eyebrow h-8 border-b border-line px-2 font-medium whitespace-nowrap";
const CELL = "h-10 border-b border-line px-2 align-middle whitespace-nowrap";

export function RunningNow({ services }: { services: readonly Service[] }) {
  const running = services.filter((service) => service.state === "up");
  return (
    <Panel
      flush
      title="Running now"
      hint={`${running.length} of ${services.length} services answer`}
      className="@container"
      actions={
        <Link
          to="/services"
          className="text-xs text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink"
        >
          All services
        </Link>
      }
    >
      {running.length === 0 ? (
        <Empty title="Nothing is running">
          No service answers its health check. Start them from the Services page.
        </Empty>
      ) : (
        <table className="w-full table-fixed border-collapse text-left text-sm">
          <thead>
            <tr>
              <th scope="col" className={`${HEAD} pl-4`}>
                Service
              </th>
              <th scope="col" className={`${HEAD} w-16`}>
                State
              </th>
              <th scope="col" className={`${HEAD} w-16 text-right`}>
                Port
              </th>
              <th scope="col" className={`${HEAD} w-20 text-right`}>
                Latency
              </th>
              <th scope="col" className={`${HEAD} hidden w-24 text-right @lg:table-cell`}>
                Up for
              </th>
              <th scope="col" className={`${HEAD} w-28 pr-2`}>
                <span className="sr-only">Controls</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {running.map((service) => (
              <tr key={service.id} className="transition-colors hover:bg-hover [&:last-child>td]:border-b-0">
                <td className={`${CELL} pl-4`}>
                  <Tooltip label={service.what}>
                    <span className="flex min-w-0 items-baseline gap-2">
                      <span className="truncate text-ink">{service.name}</span>
                      <span className="hidden shrink-0 text-xs text-ink-3 @2xl:inline">
                        {layerMeta(service.layer).short}
                      </span>
                    </span>
                  </Tooltip>
                </td>
                <td className={CELL}>
                  <ServiceState service={service} />
                </td>
                <td className={`${CELL} mono tnum text-right text-xs text-ink-2`}>
                  {service.port ?? <span className="text-ink-4">—</span>}
                </td>
                <td className={`${CELL} tnum text-right text-ink-2`}>
                  {service.latency_ms === null ? (
                    <span className="text-ink-4">—</span>
                  ) : (
                    ms(service.latency_ms)
                  )}
                </td>
                <td className={`${CELL} tnum hidden text-right text-ink-2 @lg:table-cell`}>
                  {service.since === null ? (
                    <span className="text-ink-4">—</span>
                  ) : (
                    uptime(service.since)
                  )}
                </td>
                <td className={`${CELL} pr-2`}>
                  <div className="flex justify-end">
                    <ServiceControls service={service} />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  );
}
