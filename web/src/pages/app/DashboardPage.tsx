import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { wordCount } from "../../features/tinyasr/TranscriptEditor";
import { formatDate, formatNumber, packLabel, splitCredits, toFa } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import {
  api,
  type BookletJob,
  type BookletVariant,
  type MeResponse,
  type PlanSummaryResponse,
} from "../../services/api";
import { Icon, type IconName } from "../../ui/Icon";
import { Skeleton } from "../../components/ui/skeleton";
import { DashboardBentoSkeleton, ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

type QuickMode = "booklet" | "media" | "review";

const ACTIVE_STATUSES = ["queued", "running", "retry_wait"];

const JOB_STATUS_LABEL: Record<string, string> = {
  queued: "در صف",
  running: "در حال پردازش",
  retry_wait: "انتظار تلاش مجدد",
  completed: "تکمیل شد",
  failed: "ناموفق",
  cancelled: "لغو شد",
};

const QUICK_MODES: { id: QuickMode; label: string; icon: IconName }[] = [
  { id: "booklet", label: "هوش جزوه", icon: "spark" },
  { id: "media", label: "فایل و صوت", icon: "doc" },
  { id: "review", label: "آزمون و مرور", icon: "review" },
];

const QUICK_CHIPS: { to: string; label: string }[] = [
  { to: "/app/ai", label: "تولید جزوه از متن" },
  { to: "/app/ai?tab=media", label: "تبدیل PDF و صوت" },
  { to: "/app/ai?tab=review", label: "مرور و سؤال‌ها" },
  { to: "/app/ai?tab=tinyasr", label: "گفتار محلی آفلاین" },
  { to: "/app/explore", label: "اکسپلور دانشگاهی" },
];

/**
 * Obsidian Sculpted Bento Dashboard:
 * Asymmetric 2-column grid matching the user's wireframe:
 * - Right side (RTL start): 3 KPI bento cards + recent jobs/packs activity rows + summary meta lines + 2-row quick-action chip cluster.
 * - Left side (RTL end): Vertical 3-mode selector rail + recessed unified AI quick-studio panel.
 */
export function DashboardPage() {
  const navigate = useNavigate();
  const me = useAsync<MeResponse>(api.getMe, []);
  const plan = useAsync<PlanSummaryResponse>(api.getPlan, []);
  const refs = useAsync(api.getReferrals, []);
  const jobs = useAsync(() => api.listJobs(), []);
  const packs = useAsync(() => api.listPacks(6, 0), []);

  const [quickMode, setQuickMode] = useState<QuickMode>("booklet");
  const [draftTitle, setDraftTitle] = useState("");
  const [draftText, setDraftText] = useState("");
  const [draftVariant, setDraftVariant] = useState<BookletVariant>("full");

  const hasActiveJob = (jobs.data?.jobs ?? []).some((job) => ACTIVE_STATUSES.includes(job.status));
  const reloadJobs = jobs.reload;

  useEffect(() => {
    if (!hasActiveJob) return;
    const timer = window.setInterval(reloadJobs, 10000);
    return () => window.clearInterval(timer);
  }, [hasActiveJob, reloadJobs]);

  if (me.loading && !me.data) return <DashboardBentoSkeleton />;
  if (!me.data) {
    return (
      <div className="workspace-page space-y-4">
        <h1 className="gamas-dash-sr-title">داشبورد</h1>
        <ErrorState message={me.error ?? "خطای نامشخص"} onRetry={me.reload} />
      </div>
    );
  }

  const user = me.data;
  const credit = splitCredits(user.credits);
  const unlimited = Boolean(plan.data?.unlimited);
  const allJobs = jobs.data?.jobs ?? [];
  const completedCount = allJobs.filter((job) => job.status === "completed").length;
  const recentJobs = [...allJobs]
    .sort((a, b) => b.created_at.localeCompare(a.created_at))
    .slice(0, 3);
  const recentReadyPacks = (packs.data?.packs ?? [])
    .filter((pack) => pack.status === "ready")
    .slice(0, 2);

  const planStatusText = plan.data
    ? unlimited
      ? "اعتبار نامحدود فعال است"
      : plan.data.expires_at
        ? `اعتبار فعال تا ${formatDate(plan.data.expires_at)}`
        : "اعتبار شما محدودیت زمانی ندارد"
    : "در حال بررسی وضعیت اعتبار…";

  const launchBookletStudio = () => {
    navigate("/app/ai", {
      state: {
        draftTitle: draftTitle.trim(),
        draftText: draftText.trim(),
        draftMode: draftVariant,
      },
    });
  };

  return (
    <div className="gamas-bento-page" dir="rtl">
      <h1 className="sr-only">داشبورد</h1>

      {user.banned && (
        <div className="mb-4">
          <InlineNote>
            دسترسی این حساب محدود شده است؛ برای پیگیری با پشتیبانی گاماس در تماس باشید.
          </InlineNote>
        </div>
      )}

      <div className="gamas-bento-stage">
        {/* RIGHT COLUMN (RTL start): 3 KPI cards + Activity Rows + Summary Lines + 5 Quick Chips */}
        <section className="gamas-bento-overview" aria-label="خلاصهٔ حساب و فعالیت‌ها">
          {/* Top 3 KPI Bento Cards */}
          <div className="gamas-bento-kpi-row">
            <article className="gamas-bento-kpi-card is-accent">
              <div className="gamas-bento-kpi-head">
                <span className="gamas-bento-dot" aria-hidden="true" />
                <span>اعتبار گاماس</span>
              </div>
              <p className="gamas-bento-kpi-value">
                <span className="nums">{unlimited ? "نامحدود" : credit.value}</span>
                {!unlimited && credit.unit && (
                  <span className="gamas-bento-kpi-unit">{credit.unit}</span>
                )}
              </p>
              <Link to="/app/wallet" className="gamas-bento-kpi-pill">
                افزایش اعتبار
              </Link>
            </article>

            <article className="gamas-bento-kpi-card">
              <div className="gamas-bento-kpi-head">
                <span>کارهای تکمیل‌شده</span>
              </div>
              {jobs.loading && !jobs.data ? (
                <Skeleton className="my-1.5 h-8 w-16 rounded-lg" />
              ) : jobs.error && !jobs.data ? (
                <button type="button" onClick={jobs.reload} className="gamas-bento-retry">
                  تلاش دوباره
                </button>
              ) : (
                <p className="gamas-bento-kpi-value">
                  <span className="nums">{toFa(completedCount)}</span>
                </p>
              )}
              <Link to="/app/library" className="gamas-bento-kpi-pill">
                مشاهدهٔ کتابخانه
              </Link>
            </article>

            <article className="gamas-bento-kpi-card">
              <div className="gamas-bento-kpi-head">
                <span>امتیاز پاداش</span>
                {refs.data && (
                  <span className="gamas-bento-kpi-mini-badge" title="دوستان دعوت‌شده">
                    <Icon name="send" size={11} />
                    <span className="nums">{toFa(refs.data.invited_count)}</span>
                  </span>
                )}
              </div>
              <p className="gamas-bento-kpi-value">
                <span className="nums">{formatNumber(user.reward_points)}</span>
              </p>
              <Link to="/app/rewards" className="gamas-bento-kpi-pill">
                دریافت پاداش
              </Link>
            </article>
          </div>

          {/* Middle 3 Activity / Job Status Rows */}
          <section className="gamas-bento-activity" aria-label="کارهای من">
            {jobs.loading && !jobs.data ? (
              <ListSkeleton rows={3} />
            ) : jobs.error && !jobs.data ? (
              <ErrorState compact message={jobs.error} onRetry={jobs.reload} />
            ) : recentJobs.length > 0 ? (
              <ul className="gamas-bento-activity-list">
                {recentJobs.map((job) => (
                  <JobRow key={job.job_id} job={job} />
                ))}
              </ul>
            ) : (
              <div className="gamas-bento-activity-empty">
                <p>هنوز کاری ثبت نکرده‌اید. از استودیوی هوشمند کنار صفحه یا دکمهٔ AI شروع کنید.</p>
                <Link to="/app/ai" className="gamas-bento-inline-cta">
                  ساخت اولین جزوه
                </Link>
              </div>
            )}
          </section>

          {/* Thin Summary Meta Lines */}
          <div className="gamas-bento-meta-lines">
            <p>
              <span>{planStatusText}</span>
              {plan.data?.plan && !unlimited && (
                <>
                  {" · "}
                  <bdi className="nums">{packLabel(plan.data.plan.credits ?? 0)}</bdi>
                </>
              )}
              {plan.data && !plan.data.plan && !unlimited && " · بستهٔ فعالی ندارید"}
            </p>
            <p className="gamas-bento-meta-subtle">
              اعتبار، پرداخت و امتیاز از سرور گاماس خوانده می‌شود.
            </p>
          </div>

          {/* 2-Row Quick-Access Chip Cluster (5 rounded pills) */}
          <div className="gamas-bento-chips" aria-label="شروع سریع">
            {QUICK_CHIPS.map((chip) => (
              <Link key={chip.to} to={chip.to} className="gamas-bento-chip">
                {chip.label}
              </Link>
            ))}
          </div>
        </section>

        {/* LEFT COLUMN (RTL end): Vertical 3-Mode Selector Rail + Recessed Unified AI Studio Panel */}
        <section className="gamas-bento-studio-wrap" aria-label="فضای مطالعهٔ هوشمند گاماس">
          <div className="gamas-bento-mode-rail" role="tablist" aria-label="حالت استودیو">
            {QUICK_MODES.map((mode) => {
              const active = quickMode === mode.id;
              return (
                <button
                  key={mode.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setQuickMode(mode.id)}
                  className={`gamas-bento-mode-pill${active ? " is-active" : ""}`}
                >
                  <Icon name={mode.icon} size={16} />
                  <span>{mode.label}</span>
                </button>
              );
            })}
          </div>

          <div className="gamas-bento-studio-panel">
            <div className="gamas-bento-studio-head">
              <div>
                <h2>فضای مطالعهٔ هوشمند گاماس</h2>
                <p className="gamas-bento-studio-sub">
                  <span className="gamas-bento-dot" aria-hidden="true" />
                  <span>جزوه، تبدیل فایل و مرور یکپارچه</span>
                </p>
              </div>
              <Link to="/app/ai" className="gamas-bento-expand-link">
                باز کردن تمام‌صفحه
              </Link>
            </div>

            {quickMode === "booklet" && (
              <div className="gamas-bento-composer">
                <input
                  type="text"
                  value={draftTitle}
                  onChange={(e) => setDraftTitle(e.target.value)}
                  placeholder="عنوان جزوه (مثلاً: فیزیولوژی جلسهٔ ۴)"
                  className="gamas-bento-input"
                  aria-label="عنوان جزوه"
                />
                <div className="gamas-bento-textarea-box">
                  <textarea
                    rows={5}
                    dir="auto"
                    value={draftText}
                    onChange={(e) => setDraftText(e.target.value)}
                    placeholder="متن کلاس، رونویسی یا یادداشت‌های خود را اینجا وارد کنید تا جزوهٔ کامل علمی و سؤال‌های تمرینی ساخته شود…"
                    className="gamas-bento-textarea"
                    aria-label="متن کلاس یا یادداشت"
                  />
                  <div className="gamas-bento-textarea-bar">
                    <span className="gamas-bento-wordcount">
                      واژه‌ها: <bdi className="nums">{toFa(wordCount(draftText.trim()))}</bdi>
                    </span>
                    <button
                      type="button"
                      onClick={() => navigate("/app/ai?tab=media")}
                      className="gamas-bento-attach-pill"
                    >
                      <Icon name="doc" size={14} />
                      <span>بارگذاری فایل (PDF، صوت، ویدیو)</span>
                    </button>
                  </div>
                </div>

                <div className="gamas-bento-variant-row">
                  <button
                    type="button"
                    onClick={() => setDraftVariant("full")}
                    className={`gamas-bento-mini-pill${draftVariant === "full" ? " is-active" : ""}`}
                  >
                    جزوهٔ کامل علمی
                  </button>
                  <button
                    type="button"
                    onClick={() => setDraftVariant("summary")}
                    className={`gamas-bento-mini-pill${draftVariant === "summary" ? " is-active" : ""}`}
                  >
                    خلاصهٔ علمی
                  </button>
                  <Link to="/app/ai?tab=review" className="gamas-bento-mini-pill">
                    پرسش و مرور
                  </Link>
                </div>

                <button
                  type="button"
                  onClick={launchBookletStudio}
                  className="gamas-bento-primary-cta"
                >
                  <Icon name="spark" size={17} />
                  <span>ساخت جزوه با هوش مصنوعی</span>
                </button>
              </div>
            )}

            {quickMode === "media" && (
              <div className="gamas-bento-mode-card">
                <div className="gamas-bento-drop-preview">
                  <span className="gamas-bento-drop-icon">
                    <Icon name="audio" size={24} />
                  </span>
                  <h3>تبدیل فایل، صوت، ویدیو و اسلاید به جزوه</h3>
                  <p>
                    فایل‌های PDF، DOCX، PPTX یا ضبط صدای کلاس را بارگذاری کنید تا جزوهٔ کامل همراه با نکات کلیدی و سؤال‌های تمرینی آماده شود.
                  </p>
                  <div className="gamas-bento-format-row">
                    <span>PDF</span>
                    <span>DOCX</span>
                    <span>PPTX</span>
                    <span>MP3 / WAV</span>
                    <span>MP4</span>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => navigate("/app/ai?tab=media")}
                  className="gamas-bento-primary-cta"
                >
                  <Icon name="doc" size={17} />
                  <span>شروع تبدیل فایل و صوت</span>
                </button>
                <button
                  type="button"
                  onClick={() => navigate("/app/ai?tab=tinyasr")}
                  className="gamas-bento-secondary-cta"
                >
                  <Icon name="audio" size={16} />
                  <span>یا رونویسی آفلاین با گفتار محلی</span>
                </button>
              </div>
            )}

            {quickMode === "review" && (
              <div className="gamas-bento-mode-card">
                <div className="gamas-bento-drop-preview">
                  <span className="gamas-bento-drop-icon">
                    <Icon name="review" size={24} />
                  </span>
                  <h3>مرور سؤال‌ها و تمرین آزمون</h3>
                  <p>
                    سؤال‌های ساخته‌شده از جزوه‌های خود را مرور کنید، پاسخ‌ها را بسنجید و نقاط ضعف را پیش از امتحان برطرف کنید.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => navigate("/app/ai?tab=review")}
                  className="gamas-bento-primary-cta"
                >
                  <Icon name="review" size={17} />
                  <span>ورود به مرور و سؤال‌ها</span>
                </button>
                <button
                  type="button"
                  onClick={() => navigate("/app/explore")}
                  className="gamas-bento-secondary-cta"
                >
                  <Icon name="explore" size={16} />
                  <span>اکسپلور پرسش‌های دانشگاهی</span>
                </button>
              </div>
            )}

            {recentReadyPacks.length > 0 && (
              <div className="gamas-bento-recent-packs">
                {recentReadyPacks.map((pack) => (
                  <Link
                    key={pack.pack_id}
                    to={`/app/booklets/${pack.pack_id}`}
                    className="gamas-bento-pack-row"
                  >
                    <span className="truncate">{pack.title}</span>
                    <Icon name="forward" size={15} />
                  </Link>
                ))}
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}

function JobRow({ job }: { job: BookletJob }) {
  const statusLabel = JOB_STATUS_LABEL[job.status] ?? job.status;
  const isActive = ACTIVE_STATUSES.includes(job.status);
  const packId = job.result_reference?.pack_id;
  const title = job.result_reference?.title || job.progress_message || "جزوهٔ درسی گاماس";
  const href =
    job.status === "completed" && packId
      ? `/app/booklets/${packId}`
      : job.job_type === "media_transcription" || job.job_type === "document_ingestion"
        ? `/app/ai?tab=media&job=${job.job_id}`
        : "/app/library";

  return (
    <li>
      <Link to={href} className="gamas-bento-activity-row">
        <span className="gamas-bento-activity-title">{title}</span>
        <span className={`gamas-bento-status-pill${isActive ? " is-active" : ""}`}>
          {statusLabel}
          {isActive && typeof job.progress === "number" && job.progress > 0
            ? ` · ${toFa(Math.round(job.progress))}٪`
            : ""}
        </span>
      </Link>
    </li>
  );
}
