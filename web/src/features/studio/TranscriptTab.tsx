import { useEffect, useMemo, useRef, useState } from "react";
import { toFa } from "../../lib/format";
import { describeError } from "../../lib/useAsync";
import { api, saveBlob, type StudioTranscript, type StudyAsset, type TranscriptSegment } from "../../services/api";
import { Icon } from "../../ui/Icon";
import { Button, Segmented } from "../../ui/primitives";
import { EmptyState, InlineNote } from "../../ui/states";

function serializeSegments(segments: TranscriptSegment[]): string {
  return segments
    .map((seg) => `[${seg.timestamp}] ${seg.speaker}: ${seg.text.trim()}`)
    .join("\n");
}

export function TranscriptTab({
  packId,
  transcript,
  audioAsset,
  focusSegmentId,
  onTranscriptUpdated,
}: {
  packId: number;
  transcript: StudioTranscript;
  audioAsset?: StudyAsset;
  focusSegmentId?: string | null;
  onTranscriptUpdated: (next: StudioTranscript) => void;
}) {
  const [viewMode, setViewMode] = useState<"full" | "segments">("segments");
  const [query, setQuery] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [fullDraft, setFullDraft] = useState(transcript.text);
  const [editingFull, setEditingFull] = useState(false);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [activeSegId, setActiveSegId] = useState<string | null>(focusSegmentId ?? null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    setFullDraft(transcript.text);
  }, [transcript.text]);

  useEffect(() => {
    if (focusSegmentId) {
      setViewMode("segments");
      setActiveSegId(focusSegmentId);
      const el = document.getElementById(`studio-${focusSegmentId}`);
      el?.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [focusSegmentId]);

  useEffect(() => {
    return () => {
      if (audioUrl) URL.revokeObjectURL(audioUrl);
    };
  }, [audioUrl]);

  const segments = transcript.segments;
  const filteredSegments = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return segments;
    return segments.filter(
      (seg) =>
        seg.text.toLowerCase().includes(q) ||
        seg.speaker.toLowerCase().includes(q) ||
        seg.timestamp.includes(q),
    );
  }, [segments, query]);

  const saveRawText = async (nextText: string) => {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await api.saveTranscript(packId, nextText);
      onTranscriptUpdated(updated);
      setEditingId(null);
      setEditingFull(false);
      setNotice("اصلاح متن کلاس ذخیره شد.");
      setTimeout(() => setNotice(null), 2500);
    } catch (err) {
      setError(describeError(err) || "ذخیرهٔ اصلاح متن انجام نشد.");
    } finally {
      setSaving(false);
    }
  };

  const saveSegmentEdit = (segId: string) => {
    const nextSegments = segments.map((seg) =>
      seg.id === segId ? { ...seg, text: draftText.trim() || seg.text } : seg,
    );
    void saveRawText(serializeSegments(nextSegments));
  };

  const playAt = async (seg: TranscriptSegment) => {
    setActiveSegId(seg.id);
    if (!audioAsset) return;
    try {
      let url = audioUrl;
      if (!url) {
        const res = await api.downloadAsset(packId, audioAsset.asset_id);
        url = URL.createObjectURL(res.blob);
        setAudioUrl(url);
      }
      setTimeout(() => {
        if (audioRef.current) {
          audioRef.current.currentTime = Math.max(0, seg.seconds);
          void audioRef.current.play().catch(() => { /* autoplay blocked */ });
        }
      }, 60);
    } catch {
      /* ignore audio load errors */
    }
  };

  const downloadTranscript = async () => {
    try {
      const res = await api.downloadStudioFile(packId, "txt", "full");
      saveBlob(res.blob, res.filename || `transcript-${packId}.txt`);
    } catch (err) {
      setError(describeError(err) || "دانلود متن کلاس انجام نشد.");
    }
  };

  if (!transcript.text.trim()) {
    return (
      <EmptyState
        emblem="book"
        title="متن کلاس هنوز ثبت نشده است"
        description="برای جلساتی که از صوت، ویدیو یا متن خام ساخته می‌شوند، متن کامل کلاس اینجا قابل جست‌وجو و ویرایش مستقیم است."
      />
    );
  }

  return (
    <div className="space-y-4" dir="rtl">
      {/* Search + Mode Toggle + Download */}
      <div className="flex flex-wrap items-center gap-2.5">
        <label className="relative min-w-[200px] flex-1">
          <span className="sr-only">جست‌وجو در متن کلاس</span>
          <Icon
            name="search"
            size={16}
            className="pointer-events-none absolute end-3 top-1/2 -translate-y-1/2 text-faint"
          />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="جست‌وجو در متن کلاس…"
            className="min-h-[42px] w-full rounded-field border border-line bg-surface pe-9 ps-3 text-sm text-text placeholder:text-faint focus:border-brand/50 focus:outline-none"
          />
        </label>
        <Segmented<"segments" | "full">
          ariaLabel="حالت نمایش متن کلاس"
          value={viewMode}
          onChange={setViewMode}
          options={[
            { value: "segments", label: "بخش‌ها" },
            { value: "full", label: "متن کامل" },
          ]}
        />
        <Button variant="ghost" icon="download" onClick={() => void downloadTranscript()}>
          متن کلاس
        </Button>
      </div>

      {/* Inline edit helper banner (matches & upgrades competitor UX) */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-card border border-line bg-surface2/60 px-3.5 py-2 text-xs text-muted">
        <span>
          {transcript.editable
            ? "هر جای متن غلط بود، روش بزن و همون‌جا درستش کن."
            : "نمای خواندنی متن کلاس"}
        </span>
        {query.trim() && (
          <span className="nums font-medium text-brand">
            {toFa(filteredSegments.length)} بخش مرتبط
          </span>
        )}
      </div>

      {audioUrl && (
        <div className="rounded-card border border-line bg-surface p-3">
          <audio ref={audioRef} src={audioUrl} controls className="w-full" />
        </div>
      )}

      {notice && <InlineNote>{notice}</InlineNote>}
      {error && (
        <p className="text-xs text-bad" role="alert">
          {error}
        </p>
      )}

      {viewMode === "full" ? (
        <div className="rounded-2xl border border-line bg-surface p-4 sm:p-5">
          {editingFull ? (
            <div className="space-y-3">
              <textarea
                rows={14}
                value={fullDraft}
                onChange={(e) => setFullDraft(e.target.value)}
                className="w-full rounded-field border border-brand/50 bg-surface2 p-3 text-sm leading-8 text-text focus:outline-none"
              />
              <div className="flex items-center gap-2">
                <Button variant="primary" disabled={saving} onClick={() => void saveRawText(fullDraft)}>
                  {saving ? "در حال ذخیره…" : "ذخیرهٔ اصلاحات"}
                </Button>
                <Button variant="ghost" onClick={() => { setEditingFull(false); setFullDraft(transcript.text); }}>
                  انصراف
                </Button>
              </div>
            </div>
          ) : (
            <div
              onClick={() => { if (transcript.editable) setEditingFull(true); }}
              className={`whitespace-pre-wrap text-sm leading-8 text-text ${transcript.editable ? "cursor-text rounded-xl p-1 hover:bg-surface2/50" : ""}`}
              title={transcript.editable ? "برای ویرایش کلیک کنید" : undefined}
            >
              {transcript.text}
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-3">
          {filteredSegments.map((seg) => {
            const isEditing = editingId === seg.id;
            const isFocused = activeSegId === seg.id;
            return (
              <div
                id={`studio-${seg.id}`}
                key={seg.id}
                className={`rounded-2xl border p-4 transition ${
                  isFocused
                    ? "border-brand bg-brand/5 shadow-sm"
                    : "border-line bg-surface"
                }`}
              >
                <div className="mb-2 flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-muted">{seg.speaker}</span>
                  <button
                    type="button"
                    onClick={() => void playAt(seg)}
                    className="nums inline-flex items-center gap-1.5 rounded-full bg-brand/10 px-3 py-1 text-xs font-semibold text-brand transition hover:bg-brand hover:text-white dark:bg-cyan-900/30 dark:text-cyan-200"
                    title={audioAsset ? "پخش صوت از همین لحظه" : "زمان گفتار در جلسه"}
                  >
                    <span>▶</span>
                    <span>{seg.timestamp}</span>
                  </button>
                </div>

                {isEditing ? (
                  <div className="space-y-2.5">
                    <textarea
                      rows={4}
                      value={draftText}
                      onChange={(e) => setDraftText(e.target.value)}
                      autoFocus
                      className="w-full rounded-field border border-brand/50 bg-surface2 p-2.5 text-sm leading-7 text-text focus:outline-none"
                    />
                    <div className="flex items-center gap-2">
                      <Button variant="primary" disabled={saving} onClick={() => saveSegmentEdit(seg.id)}>
                        {saving ? "در حال ذخیره…" : "ذخیره"}
                      </Button>
                      <Button variant="ghost" onClick={() => setEditingId(null)}>
                        انصراف
                      </Button>
                    </div>
                  </div>
                ) : (
                  <p
                    onClick={() => {
                      if (!transcript.editable) return;
                      setEditingId(seg.id);
                      setDraftText(seg.text);
                    }}
                    className={`text-sm leading-8 text-text ${
                      transcript.editable ? "cursor-text rounded-lg p-1 -m-1 hover:bg-surface2/60" : ""
                    }`}
                    title={transcript.editable ? "برای اصلاح همین بخش کلیک کنید" : undefined}
                  >
                    {seg.text}
                  </p>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
