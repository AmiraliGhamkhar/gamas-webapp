import AppShell from "../components/AppShell.jsx";
import { CutButton, FoldProgress, Icon, Sheet } from "../components/paper.jsx";

const packs = [
  {
    title: "جزوهٔ فصل سوم زیست",
    tag: "زیست",
    pages: "۲۴ صفحه",
    date: "۳ روز پیش",
    sources: 12,
    questions: 34,
    status: "آماده",
    progress: 62,
  },
  {
    title: "جزوهٔ مدار الکتریکی",
    tag: "فیزیک",
    pages: "۱۸ صفحه",
    date: "دیروز",
    sources: 9,
    questions: 21,
    status: "آماده",
    progress: 35,
  },
  {
    title: "جزوهٔ تاریخ ایران",
    tag: "ادبیات",
    pages: "۳۱ صفحه",
    date: "۱ هفته پیش",
    sources: 16,
    questions: 45,
    status: "آماده",
    progress: 84,
  },
  {
    title: "جزوهٔ کاردیو ساکل",
    tag: "پزشکی",
    pages: "۱۲ صفحه",
    date: "همین حالا",
    sources: 6,
    questions: 0,
    status: "در حال ساخت",
    progress: 70,
  },
];

export default function Library() {
  return (
    <AppShell>
      <div className="page-head">
        <div>
          <h1 className="display display-3">کتابخانه</h1>
          <p className="muted small">بسته‌ها، جزوه‌ها و فایل‌ها — همهٔ برگه‌هایت مرتب‌شده.</p>
        </div>
        <CutButton hot small>
          <span aria-hidden="true">＋</span>
          جزوه تازه بساز
        </CutButton>
      </div>

      <div className="folder-tabs" role="tablist" aria-label="صافی کتابخانه" style={{ marginBottom: 34 }}>
        {[
          { t: "همه", n: 12, active: true },
          { t: "زیست", n: 3 },
          { t: "فیزیک", n: 4 },
          { t: "ادبیات", n: 2 },
          { t: "در دست ساخت", n: 1 },
        ].map((f) => (
          <button key={f.t} role="tab" aria-selected={!!f.active} className={`folder-tab${f.active ? " active" : ""}`}>
            {f.t}
            <span className="cnt num">{f.n}</span>
          </button>
        ))}
      </div>

      <div className="lib-grid">
        {packs.map((p, i) => (
          <Sheet
            key={p.title}
            className={`cover${p.status === "در حال ساخت" ? " processing" : ""}`}
            hoverable
            tape={i === 0 ? "tl" : i === 3 ? "tr" : undefined}
            style={{ marginTop: i < 2 ? 12 : 0 }}
          >
            <span className="cover-tab">{p.tag}</span>
            <span className="spine-strip" aria-hidden="true" />
            <div className="pack-top" style={{ marginTop: 6 }}>
              <span className="chip tiny num">{p.pages}</span>
              {p.status === "آماده" ? (
                <span className="chip cool tiny">{p.sources} منبع</span>
              ) : (
                <span className="chip hot tiny">
                  <span className="dot" style={{ width: 7, height: 7, borderRadius: 999, background: "var(--accent)", display: "inline-block" }} />
                  در حال ساخت
                </span>
              )}
            </div>
            <h3>{p.title}</h3>
            <div className="pack-meta">
              <span className="tiny faint">{p.sources} منبع</span>
              <span className="tiny faint">·</span>
              <span className="tiny faint">{p.questions > 0 ? `${p.questions} پرسش مرور` : "پرسش‌ها بعد از ساخت"}</span>
            </div>
            {p.status === "آماده" ? (
              <>
                <FoldProgress value={p.progress} />
                <div className="cover-foot">
                  <span className="tiny faint">{p.date}</span>
                  <CutButton ghost small>
                    ورق زدن
                  </CutButton>
                </div>
              </>
            ) : (
              <div className="mt-auto">
                <FoldProgress value={p.progress} />
                <div className="cover-foot" style={{ marginTop: 10 }}>
                  <span className="tiny faint">تولید جزوه (LLM)</span>
                  <span className="tiny faint num">{p.progress}٪</span>
                </div>
              </div>
            )}
          </Sheet>
        ))}
        <button className="newpack" aria-label="جزوه تازه بساز">
          <span className="np-icon" aria-hidden="true">
            ＋
          </span>
          <span style={{ fontWeight: 700, fontSize: 14 }}>جزوه از PDF، صوت یا متن</span>
          <span className="tiny faint">فایل را همین‌جا رها کن</span>
        </button>
      </div>
    </AppShell>
  );
}
