import { useCallback, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ExploreTab } from "../../features/explore/ExploreTab";
import { LibraryTab } from "../../features/library/LibraryTab";
import { ReviewTab } from "../../features/review/ReviewTab";

/** Study Packs: creation (ingestion jobs), outputs and downloads. */
export function LibraryPage() {
  const navigate = useNavigate();
  return <LibraryTab onOpenReview={(packId) => navigate(`/app/review?pack=${packId}`)} />;
}

/** Review questions grouped by Study Pack, with answering and sharing. */
export function ReviewPage() {
  const [params, setParams] = useSearchParams();
  const raw = params.get("pack");
  const initialPackId = raw && /^\d+$/.test(raw) ? Number(raw) : null;
  const clearInitial = useCallback(() => {
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete("pack");
        return next;
      },
      { replace: true },
    );
  }, [setParams]);
  return (
    <ReviewTab initialPackId={initialPackId} onConsumedInitial={clearInitial} />
  );
}

/** The continuous cursor-paginated Explore feed. */
export function ExplorePage() {
  // Awards land in the server-side ledger; the page itself has no balance to
  // refresh, so the callback is an explicit no-op rather than a hidden fetch.
  const [, setRewardTick] = useState(0);
  return <ExploreTab onReward={() => setRewardTick((tick) => tick + 1)} />;
}
