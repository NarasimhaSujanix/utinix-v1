// Markdown in the console's own type and colours. react-markdown builds React elements, never
// HTML strings, and `skipHtml` drops any raw HTML in the source. Links to other documents in the
// repo open in the Specs reader; images are named, not fetched.
import { Check, ExternalLink } from "lucide-react";
import { Children, createContext, isValidElement, useContext, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import { Link } from "react-router";
import remarkGfm from "remark-gfm";
import { cn } from "./index";

// ───────────────────────────────────────────────────────────── paths

/** Documents the console API can serve: markdown and YAML. */
const READABLE = /\.(md|markdown|ya?ml)$/i;
const EXTERNAL = /^([a-z][a-z0-9+.-]*:|\/\/)/i;

/** The Specs reader's address for a repo-relative path, which may end in `#heading`. */
export function docHref(path: string): string {
  const hashAt = path.indexOf("#");
  const file = hashAt < 0 ? path : path.slice(0, hashAt);
  const hash = hashAt < 0 ? "" : path.slice(hashAt);
  const encoded = file
    .split("/")
    .filter((part) => part !== "")
    .map(encodeURIComponent)
    .join("/");
  return `/specs/doc/${encoded}${hash}`;
}

/** Whether the reader can show the file at this repo-relative path. */
export function isReadableDoc(path: string): boolean {
  const hashAt = path.indexOf("#");
  return READABLE.test(hashAt < 0 ? path : path.slice(0, hashAt));
}

function decode(value: string): string {
  try {
    return decodeURIComponent(value);
  } catch {
    return value; // A stray "%" in a link: use it as written.
  }
}

/** Resolve a relative link found in the document at `basePath` to a repo-relative path. The
 * `#heading` part is kept. Null when the link climbs out of the repo. */
export function resolveRepoPath(basePath: string, href: string): string | null {
  const hashAt = href.indexOf("#");
  const target = decode(hashAt < 0 ? href : href.slice(0, hashAt));
  const hash = hashAt < 0 ? "" : href.slice(hashAt);
  const parts = target.startsWith("/") ? [] : basePath.split("/").slice(0, -1);
  for (const part of target.split("/")) {
    if (part === "" || part === ".") continue;
    if (part === "..") {
      if (parts.length === 0) return null;
      parts.pop();
    } else {
      parts.push(part);
    }
  }
  return parts.length === 0 ? null : `${parts.join("/")}${hash}`;
}

// ───────────────────────────────────────────────────────────── elements

const BasePath = createContext<string>("");

function textOf(node: ReactNode): string {
  return Children.toArray(node)
    .map((child) => {
      if (typeof child === "string" || typeof child === "number") return String(child);
      if (isValidElement<{ children?: ReactNode }>(child)) return textOf(child.props.children);
      return "";
    })
    .join("");
}

/** The id GitHub gives a heading, so `#section` links written for GitHub work here too. */
function slug(node: ReactNode): string {
  return textOf(node)
    .toLowerCase()
    .trim()
    .replace(/[^\p{L}\p{N}\s_-]/gu, "")
    .replace(/\s/g, "-");
}

const LINK =
  "text-ink underline decoration-line-strong underline-offset-2 transition-colors hover:decoration-ink";

function DocLink({ href, children }: { href?: string | undefined; children?: ReactNode }) {
  const basePath = useContext(BasePath);
  if (href === undefined || href === "") return <span>{children}</span>;
  if (href.startsWith("#")) {
    return (
      <a href={href} className={LINK}>
        {children}
      </a>
    );
  }
  if (EXTERNAL.test(href)) {
    return (
      <a href={href} target="_blank" rel="noreferrer noopener" className={LINK}>
        {children}
        <ExternalLink
          className="ml-0.5 inline size-3 align-baseline text-ink-3"
          strokeWidth={1.75}
          aria-label="(opens in a new tab)"
        />
      </a>
    );
  }
  const target = resolveRepoPath(basePath, href);
  if (target !== null && isReadableDoc(target)) {
    return (
      <Link to={docHref(target)} className={LINK}>
        {children}
      </Link>
    );
  }
  // Code, folders and PDFs: the console does not serve them, so this is a name, not a link.
  return (
    <span
      className="underline decoration-line-strong decoration-dotted underline-offset-2"
      title={target === null ? "Outside the repository" : `${target}: not readable in the console`}
    >
      {children}
    </span>
  );
}

const HEADING = "scroll-mt-4 font-semibold tracking-tight text-ink";

const COMPONENTS: Components = {
  h1: ({ children }) => (
    <h1 id={slug(children)} className={cn(HEADING, "mt-8 mb-4 text-xl")}>
      {children}
    </h1>
  ),
  h2: ({ children }) => (
    <h2 id={slug(children)} className={cn(HEADING, "mt-8 mb-3 border-b border-line pb-2 text-lg")}>
      {children}
    </h2>
  ),
  h3: ({ children }) => (
    <h3 id={slug(children)} className={cn(HEADING, "mt-6 mb-2 text-base")}>
      {children}
    </h3>
  ),
  h4: ({ children }) => (
    <h4 id={slug(children)} className={cn(HEADING, "mt-5 mb-2 text-sm")}>
      {children}
    </h4>
  ),
  h5: ({ children }) => <h5 className="eyebrow mt-5 mb-2">{children}</h5>,
  h6: ({ children }) => <h6 className="eyebrow mt-5 mb-2">{children}</h6>,
  p: ({ children }) => <p className="my-3">{children}</p>,
  a: ({ href, children }) => <DocLink href={href}>{children}</DocLink>,
  strong: ({ children }) => <strong className="font-semibold text-ink">{children}</strong>,
  em: ({ children }) => <em className="italic">{children}</em>,
  del: ({ children }) => <del className="text-ink-3 line-through">{children}</del>,
  ul: ({ children }) => (
    <ul className="my-3 list-disc space-y-1 pl-5 marker:text-ink-4 [&_ol]:my-1 [&_ul]:my-1">
      {children}
    </ul>
  ),
  ol: ({ children, start }) => (
    <ol
      start={start}
      className="tnum my-3 list-decimal space-y-1 pl-5 marker:text-ink-3 [&_ol]:my-1 [&_ul]:my-1"
    >
      {children}
    </ol>
  ),
  li: ({ children, className }) => (
    <li
      className={cn(
        "pl-1 [&>p]:my-1",
        className?.includes("task-list-item") === true && "-ml-5 list-none",
      )}
    >
      {children}
    </li>
  ),
  // A task-list box. The list is a record, not a form: it cannot be ticked here.
  input: ({ checked }) => (
    <span
      role="img"
      aria-label={checked === true ? "Done:" : "To do:"}
      className={cn(
        "mr-2 inline-flex size-3.5 translate-y-0.5 items-center justify-center rounded-sm border",
        checked === true ? "border-ink bg-invert text-invert-ink" : "border-line-strong",
      )}
    >
      {checked === true && <Check className="size-3" strokeWidth={2.5} aria-hidden />}
    </span>
  ),
  blockquote: ({ children }) => (
    <blockquote className="my-4 border-l-2 border-line-strong pl-4 text-ink-2 [&>p]:my-2">
      {children}
    </blockquote>
  ),
  hr: () => <hr className="my-6 border-line" />,
  code: ({ children }) => (
    <code className="rounded-sm border border-line bg-raised px-1 py-px text-xs text-ink">
      {children}
    </code>
  ),
  pre: ({ children, node }) => {
    const first = node?.children[0];
    const classes =
      first?.type === "element" && Array.isArray(first.properties.className)
        ? first.properties.className
        : [];
    const language = classes
      .map(String)
      .find((name) => name.startsWith("language-"))
      ?.slice("language-".length);
    return (
      <div className="my-4 overflow-hidden rounded-md border border-line bg-bg">
        {language !== undefined && language !== "" && (
          <div className="eyebrow border-b border-line px-3 py-1">{language}</div>
        )}
        <pre
          tabIndex={0}
          className="overflow-x-auto px-3 py-2.5 text-xs leading-5 text-ink [&>code]:rounded-none [&>code]:border-0 [&>code]:bg-transparent [&>code]:p-0"
        >
          {children}
        </pre>
      </div>
    );
  },
  table: ({ children }) => (
    <div className="my-4 overflow-x-auto rounded-md border border-line">
      <table className="w-full border-collapse text-left text-sm">{children}</table>
    </div>
  ),
  thead: ({ children }) => <thead className="bg-raised">{children}</thead>,
  tr: ({ children }) => <tr className="[&:last-child>td]:border-b-0">{children}</tr>,
  th: ({ children, style }) => (
    <th
      scope="col"
      style={style}
      className="eyebrow border-b border-line px-3 py-2 font-medium whitespace-nowrap"
    >
      {children}
    </th>
  ),
  td: ({ children, style }) => (
    <td style={style} className="border-b border-line px-3 py-2 align-top">
      {children}
    </td>
  ),
  img: ({ alt }) => (
    <span className="text-ink-3">
      [image{alt !== undefined && alt !== "" ? `: ${alt}` : ""}, not shown in the console]
    </span>
  ),
};

const PLUGINS = [remarkGfm];

/** Render markdown text. `basePath` is the repo-relative path of the document the text came
 * from: relative links are resolved against it. */
export function Markdown({
  text,
  basePath = "",
  className,
}: {
  text: string;
  basePath?: string;
  className?: string;
}) {
  return (
    <BasePath value={basePath}>
      <div
        className={cn(
          "text-base break-words text-ink-2 [&>*:first-child]:mt-0 [&>*:last-child]:mb-0",
          className,
        )}
      >
        <ReactMarkdown remarkPlugins={PLUGINS} components={COMPONENTS} skipHtml>
          {text}
        </ReactMarkdown>
      </div>
    </BasePath>
  );
}
