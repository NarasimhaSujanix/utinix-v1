// A layer's Functions tab: the Protocols in its ports.py. These are the only way another layer
// may call it, so this is the layer's public surface.
import { Braces } from "lucide-react";
import type { LayerDetail, PortSpec } from "@/api/types";
import { Badge, Empty, Mono, Panel } from "@/ui";
import { Signature } from "./Signature";

function Port({ port }: { port: PortSpec }) {
  return (
    <Panel
      flush
      title={<span className="mono">{port.name}</span>}
      hint={port.doc !== "" ? port.doc : "No docstring"}
      actions={
        <>
          <span className="tnum text-xs whitespace-nowrap text-ink-3">
            {port.methods.length} {port.methods.length === 1 ? "method" : "methods"}
          </span>
          {port.has_fake ? <Badge>Fake in fakes.py</Badge> : <Badge tone="warn">No fake</Badge>}
        </>
      }
    >
      {port.methods.length === 0 ? (
        <p className="px-4 py-3 text-sm text-ink-3">This Protocol declares no methods.</p>
      ) : (
        <ul>
          {port.methods.map((method) => (
            <li key={method.name} className="border-b border-line px-4 py-3 last:border-b-0">
              <Signature signature={method.signature !== "" ? method.signature : method.name} />
              <p className={method.doc !== "" ? "pt-1.5 text-sm text-ink-2" : "pt-1.5 text-sm text-ink-4"}>
                {method.doc !== "" ? method.doc : "No docstring"}
              </p>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

export function FunctionsTab({ layer }: { layer: LayerDetail }) {
  if (layer.ports.length === 0) {
    return (
      <Panel>
        <Empty
          icon={Braces}
          title={layer.code.has_ports ? "ports.py defines no Protocol yet" : "No ports.py yet"}
        >
          {layer.code.has_ports ? (
            <>The file exists but declares no Protocol class, so the layer has no public functions.</>
          ) : (
            <>
              A layer publishes its functions as Protocols in <Mono>ports.py</Mono>, with a fake for
              each in <Mono>fakes.py</Mono>. Until this layer has one, other layers have nothing of
              it to call or to test against.
            </>
          )}
        </Empty>
      </Panel>
    );
  }
  const methods = layer.ports.reduce((sum, port) => sum + port.methods.length, 0);
  const faked = layer.ports.filter((port) => port.has_fake).length;
  return (
    <div className="space-y-4">
      <p className="tnum text-sm text-ink-2">
        {layer.ports.length} {layer.ports.length === 1 ? "Protocol" : "Protocols"}, {methods}{" "}
        {methods === 1 ? "method" : "methods"}. {faked} of {layer.ports.length} have a fake, which
        is what other layers' unit tests run against.
      </p>
      {layer.ports.map((port) => (
        <Port key={port.name} port={port} />
      ))}
    </div>
  );
}
