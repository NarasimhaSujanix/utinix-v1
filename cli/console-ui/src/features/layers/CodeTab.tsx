// A layer's Code and History tabs: how much code there is, where it is, and who last changed it.
import { Check, Minus } from "lucide-react";
import type { LayerDetail } from "@/api/types";
import { ago, dateTime, num } from "@/lib/format";
import { Empty, Meter, Mono, Panel, rowClass, Stat, Table, Td, Th, Tooltip } from "@/ui";

function Present({ present }: { present: boolean }) {
  const Icon = present ? Check : Minus;
  return (
    <span className="inline-flex items-center gap-2">
      <Icon
        className={present ? "size-4 text-ink" : "size-4 text-ink-4"}
        strokeWidth={1.75}
        aria-hidden
      />
      <span className={present ? "" : "text-ink-3"}>{present ? "Yes" : "No"}</span>
    </span>
  );
}

export function CodeTab({ layer }: { layer: LayerDetail }) {
  const { code, files } = layer;
  const largest = files.reduce((max, file) => Math.max(max, file.lines), 0);
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-5 rounded-lg border border-line bg-surface">
        {[
          <Stat key="files" label="Files" value={num(code.files)} />,
          <Stat key="lines" label="Lines" value={num(code.lines)} />,
          <Stat
            key="tests"
            label="Tests"
            value={num(code.tests)}
            hint="Test functions that target this layer"
          />,
          <Stat
            key="ports"
            label="ports.py"
            value={<Present present={code.has_ports} />}
            hint="Protocols other layers call"
          />,
          <Stat
            key="fakes"
            label="fakes.py"
            value={<Present present={code.has_fakes} />}
            hint="What unit tests use instead"
          />,
        ].map((stat) => (
          <div key={stat.key} className="min-w-0 border-l border-line px-4 py-3 first:border-l-0">
            {stat}
          </div>
        ))}
      </div>
      <Panel
        flush
        title="Largest files"
        hint={
          files.length === 0
            ? "By line count"
            : `The ${num(files.length)} largest of ${num(code.files)}, by line count`
        }
      >
        {files.length === 0 ? (
          <Empty title="No files yet">
            Nothing has been written in{" "}
            {code.paths.length > 0 ? <Mono>{code.paths.join(", ")}</Mono> : "this layer's folders"}.
          </Empty>
        ) : (
          <ul>
            {files.map((file) => {
              const slash = file.path.lastIndexOf("/");
              return (
                <li
                  key={file.path}
                  className="grid h-8 grid-cols-[minmax(0,1fr)_minmax(6rem,16rem)_4rem] items-center gap-4 border-b border-line px-4 last:border-b-0"
                >
                  <span className="mono truncate text-xs" title={file.path}>
                    <span className="text-ink-3">{file.path.slice(0, slash + 1)}</span>
                    <span className="text-ink">{file.path.slice(slash + 1)}</span>
                  </span>
                  <Meter label={`Lines in ${file.path}`} value={file.lines} max={largest} />
                  <span className="tnum text-right text-xs text-ink-2">{num(file.lines)}</span>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
    </div>
  );
}

export function HistoryTab({ layer }: { layer: LayerDetail }) {
  if (layer.commits.length === 0) {
    return (
      <Panel>
        <Empty title="No commits yet">No commit has touched this layer's folders.</Empty>
      </Panel>
    );
  }
  return (
    <Panel
      flush
      title="Recent commits"
      hint={`The last ${num(layer.commits.length)} that touched this layer's folders, newest first`}
    >
      <Table>
        <thead>
          <tr>
            <Th>Commit</Th>
            <Th>Subject</Th>
            <Th>Author</Th>
            <Th className="text-right">When</Th>
          </tr>
        </thead>
        <tbody>
          {layer.commits.map((commit) => (
            <tr key={commit.sha} className={rowClass}>
              <Td>
                <span className="mono text-xs text-ink">{commit.sha}</span>
              </Td>
              <Td className="w-full max-w-0">
                <span className="block truncate text-ink" title={commit.subject}>
                  {commit.subject}
                </span>
              </Td>
              <Td className="whitespace-nowrap text-ink-2">{commit.author}</Td>
              <Td className="tnum text-right whitespace-nowrap text-ink-3">
                <Tooltip label={`${dateTime(commit.date)} IST`}>
                  <span>{ago(commit.date)}</span>
                </Tooltip>
              </Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </Panel>
  );
}
