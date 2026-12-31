import Stack from "@mui/material/Stack";
import EmptyState from "components/common/EmptyState";
import ReviewCard from "components/sections/knowledge/ReviewCard";
import type { KnowledgeDocItem } from "services/api/knowledge";

export interface KnowledgeReviewProps {
  items: KnowledgeDocItem[];
  onDecide: (id: string, decision: "approve" | "reject") => Promise<void> | void;
  onOpen: (doc: KnowledgeDocItem) => Promise<void>;
}

const KnowledgeReview = ({ items, onDecide, onOpen }: KnowledgeReviewProps): JSX.Element => (
  <Stack spacing={1.5}>
    {items.map((it) => (
      <ReviewCard key={it.id} doc={it} onDecide={(d) => onDecide(it.id, d)} onOpen={() => onOpen(it)} />
    ))}
    {items.length === 0 && (
      <EmptyState title="Nothing waiting." icon="material-symbols:check-circle-outline-rounded" compact />
    )}
  </Stack>
);

export default KnowledgeReview;
