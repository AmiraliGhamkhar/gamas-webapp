import { useCallback, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { BookletEditor } from "../../features/editor/BookletEditor";
import { ExploreTab } from "../../features/explore/ExploreTab";
import { LibraryTab } from "../../features/library/LibraryTab";
import { ReviewTab } from "../../features/review/ReviewTab";

/** Study Packs: creation (ingestion jobs), outputs and downloads. */
export function LibraryPage() {
  const navigate = useNavigate();
  return (
    <LibraryTab
      onOpenReview={(packId) => navigate(`/app/review?pack=${packId}`)}
      onOpenEditor={(packId) => navigate(`/app/booklets/${packId}/edit`)}
    />
  );
}

/** Booklet section editor and question generator/editor for one owned pack. */
export function BookletEditorPage() {
  const { packId } = useParams();
  const id = packId && /^\d{1,15}$/.test(packId) ? Number(packId) : null;
  if (id === null) return <p className="text-sm text-muted">جزوه یافت نشد.</p>;
  return <BookletEditor packId={id} />;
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
