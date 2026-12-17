// A Python method signature set in mono with quiet syntax: the name is the one bright thing,
// parameter names are mid-grey, keywords, types and punctuation recede. No colour.
import type { ReactNode } from "react";

interface Parsed {
  isAsync: boolean;
  name: string;
  params: string[];
  returns: string | null;
}

const DEF = /^\s*(async\s+)?def\s+([A-Za-z_]\w*)\s*\(([\s\S]*)\)\s*(?:->\s*([\s\S]+?))?\s*:?\s*$/;

/** Split on commas that are not inside brackets or quotes. */
function splitParams(source: string): string[] {
  const parts: string[] = [];
  let depth = 0;
  let quote: string | null = null;
  let current = "";
  for (const char of source) {
    if (quote !== null) {
      if (char === quote) quote = null;
    } else if (char === '"' || char === "'") {
      quote = char;
    } else if (char === "(" || char === "[" || char === "{") {
      depth += 1;
    } else if (char === ")" || char === "]" || char === "}") {
      depth -= 1;
    } else if (char === "," && depth === 0) {
      parts.push(current.trim());
      current = "";
      continue;
    }
    current += char;
  }
  if (current.trim() !== "") parts.push(current.trim());
  return parts.map((part) => part.replace(/\s+/g, " "));
}

function parse(signature: string): Parsed | null {
  const match = DEF.exec(signature);
  if (match === null) return null;
  const [, asyncWord, name, params, returns] = match;
  if (name === undefined) return null;
  return {
    isAsync: asyncWord !== undefined,
    name,
    params: splitParams(params ?? ""),
    returns: returns === undefined ? null : returns.replace(/\s+/g, " "),
  };
}

function Param({ source }: { source: string }) {
  // "name: type = default", "name=default", "*", "**kwargs", "self".
  const cut = source.search(/[:=]/);
  const name = cut < 0 ? source : source.slice(0, cut);
  const rest = cut < 0 ? "" : source.slice(cut);
  const receiver = name === "self" || name === "cls";
  return (
    <>
      <span className={receiver ? "text-ink-4" : "text-ink-2"}>{name}</span>
      {rest !== "" && <span className="text-ink-3">{rest}</span>}
    </>
  );
}

export function Signature({ signature }: { signature: string }) {
  const parsed = parse(signature);
  const frame = "mono block text-xs leading-5 break-words whitespace-pre-wrap";
  if (parsed === null) return <code className={`${frame} text-ink-2`}>{signature}</code>;

  const real = parsed.params.filter((param) => param !== "self" && param !== "cls");
  const stacked = real.length > 2 || signature.length > 88;
  const params: ReactNode[] = parsed.params.map((param, index) => (
    <span key={`${index}:${param}`}>
      {stacked && "\n    "}
      <Param source={param} />
      {(stacked || index < parsed.params.length - 1) && <span className="text-ink-4">,</span>}
      {!stacked && index < parsed.params.length - 1 && " "}
    </span>
  ));

  return (
    <code className={`${frame} text-ink-3`}>
      {parsed.isAsync && "async "}
      {"def "}
      <span className="font-medium text-ink">{parsed.name}</span>
      {"("}
      {params}
      {stacked && parsed.params.length > 0 && "\n"}
      {")"}
      {parsed.returns !== null && (
        <>
          {" -> "}
          <span className="text-ink-2">{parsed.returns}</span>
        </>
      )}
    </code>
  );
}
