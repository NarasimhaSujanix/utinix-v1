// Users & access › Access reviews (/access/reviews).
// Data: access.listReviews, access.scheduleReview, access.remind.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { ReviewsRow } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  DataTable,
  Inline,
  PageHeader,
  Panel,
  PersonAvatar,
  RichCell,
  Section,
  Text,
} from "../../components";

const colsReviews: Column<ReviewsRow>[] = [
  { label: "Review", width: "26%", render: (r) => <RichCell text={r.review} bold /> },
  { label: "Status", width: "12%", render: (r) => <RichCell status={r.status} /> },
  { label: "Window", width: "18%", render: (r) => <RichCell text={r.window} /> },
  { label: "Progress", width: "20%", render: (r) => <RichCell note={r.progress} pct={r.progressPct} /> },
  { label: "Reviewers", width: "10%", align: "right", render: (r) => <RichCell text={r.reviewers} /> },
  { label: "Outcome", width: "14%", render: (r) => <RichCell text={r.outcome} /> },
];

export default function AccessReviewsPage() {
  const qReviews = useApiQuery(api.listReviews);
  return (
    <Section>
      <PageHeader
        title={"Access reviews"}
        subtitle={"Quarterly reviews where managers confirm who should keep access. The report is audit evidence."}
        actions={
          <>
            <ActionButton ep={api.scheduleReview} label={"Schedule review"} variant="primary" />
          </>
        }
      />
      <DataTable query={qReviews} columns={colsReviews} />
      <Panel title={"Q4 review: waiting on"}>
        <Inline>
          <PersonAvatar name={"Priya Sen"} />
          <Text>{"Commercial – Division heads"}</Text>
          <Text muted>{"4 reviewers pending"}</Text>
          <ActionButton ep={api.remind} label={"Remind"} />
        </Inline>
        <Inline>
          <PersonAvatar name={"Tapas Dutta"} />
          <Text>{"O&M – Circle 2"}</Text>
          <Text muted>{"3 reviewers pending"}</Text>
          <ActionButton ep={api.remind} label={"Remind"} />
        </Inline>
        <Inline>
          <PersonAvatar name={"Vikram Rao"} />
          <Text>{"Finance – Corporate office"}</Text>
          <Text muted>{"1 reviewers pending"}</Text>
          <ActionButton ep={api.remind} label={"Remind"} />
        </Inline>
      </Panel>
    </Section>
  );
}
