import Inline from "./Inline";
import type { BlockCtx, ListBlockData } from "./types";

const ListBlock = ({ block, ctx }: { block: ListBlockData; ctx?: BlockCtx }): JSX.Element => {
  const Tag: "ol" | "ul" = block.ordered ? "ol" : "ul";
  return (
    <Tag style={{ margin: 0, paddingLeft: 22, lineHeight: 1.65, color: "var(--color-text)" }}>
      {block.items.map((it, i) => (
        <li key={i} style={{ marginTop: i === 0 ? 0 : 4 }}>
          <Inline text={it} ctx={ctx} />
        </li>
      ))}
    </Tag>
  );
};

export default ListBlock;
