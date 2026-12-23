import type { Block, BlockCtx } from "./types";
import ParagraphBlock from "./ParagraphBlock";
import ListBlock from "./ListBlock";
import HeadingBlock from "./HeadingBlock";
import TableBlock from "./TableBlock";
import CodeBlock from "./CodeBlock";
import CalloutBlock from "./CalloutBlock";
import DraftBlock from "./DraftBlock";
import ArtBlock from "./ArtBlock";
import SourceChipsBlock from "./SourceChipsBlock";
import ActionBlock from "./ActionBlock";
import ChartBlock from "./ChartBlock";
import KpisBlock from "./KpisBlock";
import FileBlock from "./FileBlock";
import CheckBlock from "./CheckBlock";
import QuoteBlock from "./QuoteBlock";
import CompareBlock from "./CompareBlock";
import TimelineBlock from "./TimelineBlock";
import AskBlock from "./AskBlock";
import KvBlock from "./KvBlock";
import TransBlock from "./TransBlock";
import EmailBlock from "./EmailBlock";
import DiffBlock from "./DiffBlock";
import MathBlock from "./MathBlock";
import DetailsBlock from "./DetailsBlock";
import RunBlock from "./RunBlock";
import NoticeBlock from "./NoticeBlock";
import PhotoBlock from "./PhotoBlock";
import FlowBlock from "./FlowBlock";
import AgentplanBlock from "./AgentplanBlock";
import FollowupsBlock from "./FollowupsBlock";
import UnknownBlockFallback from "./UnknownBlockFallback";

interface Props {
  block: Block;
  ctx: BlockCtx;
  index: number;
}

const BlockRenderer = ({ block, ctx, index }: Props): JSX.Element => {
  switch (block.type) {
    case "paragraph":
      return <ParagraphBlock block={block} ctx={ctx} />;
    case "list":
      return <ListBlock block={block} ctx={ctx} />;
    case "heading":
      return <HeadingBlock block={block} />;
    case "table":
      return <TableBlock block={block} ctx={ctx} />;
    case "code":
      return <CodeBlock block={block} />;
    case "callout":
      return <CalloutBlock block={block} ctx={ctx} />;
    case "draft":
      return <DraftBlock block={block} />;
    case "art":
      return <ArtBlock block={block} />;
    case "source-chips":
      return <SourceChipsBlock block={block} />;
    case "action":
      return <ActionBlock block={block} ctx={ctx} index={index} />;
    case "chart":
      return <ChartBlock block={block} />;
    case "kpis":
      return <KpisBlock block={block} />;
    case "file":
      return <FileBlock block={block} />;
    case "check":
      return <CheckBlock block={block} ctx={ctx} />;
    case "quote":
      return <QuoteBlock block={block} />;
    case "compare":
      return <CompareBlock block={block} />;
    case "timeline":
      return <TimelineBlock block={block} />;
    case "ask":
      return <AskBlock block={block} />;
    case "kv":
      return <KvBlock block={block} ctx={ctx} />;
    case "trans":
      return <TransBlock block={block} />;
    case "email":
      return <EmailBlock block={block} />;
    case "diff":
      return <DiffBlock block={block} />;
    case "math":
      return <MathBlock block={block} />;
    case "details":
      return <DetailsBlock block={block} ctx={ctx} />;
    case "run":
      return <RunBlock block={block} />;
    case "notice":
      return <NoticeBlock block={block} ctx={ctx} />;
    case "photo":
      return <PhotoBlock block={block} />;
    case "flow":
      return <FlowBlock block={block} />;
    case "agentplan":
      return <AgentplanBlock block={block} />;
    case "followups":
      return <FollowupsBlock block={block} />;
    default: {
      const anyBlock = block as { type?: string };
      return <UnknownBlockFallback typeHint={anyBlock.type ?? "unknown"} />;
    }
  }
};

export default BlockRenderer;
