import { Link } from "react-router-dom";
import AppShell from "../components/AppShell.jsx";
import { CutButton, Ecg, FoldProgress, Icon, Sheet } from "../components/paper.jsx";

const packs = [
  { title: "جزوهٔ فصل سوم زیست", pages: "۲۴ صفحه", progress: 62, tag: "زیست", due: "۲۹ اسفند", sources: 12 },
  { title: "جزوهٔ مدار الکتریکی", pages: "۱۸ صفحه", progress: 35, tag: "فیزیک", due: "۱ فروردین", sources: 9 },
  { title: "جزوهٔ تاریخ ایران", pages: "۳۱ صفحه", progress: 84, tag: "ادبیات", due: "۵ فروردین", sources: 16 },
];

export default function Dashboard() {
  return (
    <AppShell>
      <div className="page-head">
        <div>
          <h1 className="display display-3">سلام سارا</h1>
          <p className="muted small">یکشنبه، ۶ اردیبهشت — پیگیری جزوه‌ها ادامه دارد.</p>
        </div>
        <span className="chip hot">
          <Icon name="spark" size={13} />
          ۸ روز پیاپی
        </span>
      </div>

      <Sheet className="punchcard" stack tape="tl">
        <div>
          <span className="stat-label">
            <Icon name="wallet" size={15} />
            اعتبار مطالعاتی
          </span>
          <div className="credit-num">۱ ساعت و ۳۰ دقیقه</div>
          <div className="punch-holes" aria-hidden="true">
            {Array.from({ length: 7 }).map((_, i) => (
              <span key={i} style={{ opacity: i < 5 ? 0.9 : 0.35 }} />
            ))}
          </div>
          <span className="small faint">
            امتیاز پاداش: <b className="num">۱۲۰</b> — در «جوایز» به اعتبار مطالعاتی تبدیلش کن.
          </span>
        </div>
        <div className="sheet d2" style={{ padding: "18px 20px", borderRadius: 16 }}>
          <Ecg height={40} />
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 10 }}>
            <span className="small muted">مصرف این هفته: ۴۰ دقیقه</span>
            <CutButton small>کیف پول</CutButton>
          </div>
        </div>
      </Sheet>

      <div className="grid-stats">
        {[
          { icon: "spark", label: "امتیاز پاداش", value: "۱۲۰", foot: "با پاسخ درست در اکسپلور بگیر" },
          { icon: "review", label: "پاسخ‌های درست", value: "۸۴٪", foot: "۱۲ درست از ۱۵ پرسش" },
          { icon: "send", label: "دوستان دعوت‌شده", value: "۳", foot: "۶۰ امتیاز پاداش گرفتی" },
        ].map((s) => (
          <Sheet key={s.label} className="stat" hoverable>
            <span className="stat-label">
              <Icon name={s.icon} size={14} />
              {s.label}
            </span>
            <span className="stat-value num">{s.value}</span>
            <span className="stat-foot">{s.foot}</span>
          </Sheet>
        ))}
      </div>

      <div className="tile-grid">
        {[
          { icon: "book", t: "کتابخانه", p: "بسته‌ها، جزوه‌ها و فایل‌ها", to: "/app/library" },
          { icon: "review", t: "مرور", p: "سؤال‌های ساخته‌شده از بسته‌ها", to: "/app/review" },
          { icon: "compass", t: "اکسپلور", p: "با پاسخ درست، امتیاز پاداش بگیر" },
          { icon: "mic", t: "گفتار محلی", p: "رونویسی صوت روی همین دستگاه" },
        ].map((k) => (
          <Link key={k.t} to={k.to || "#"} onClick={k.to ? undefined : (e) => e.preventDefault()}>
            <div className="keytile">
              <span className="kt-icon">
                <Icon name={k.icon} size={19} />
              </span>
              <h3>{k.t}</h3>
              <p>{k.p}</p>
            </div>
          </Link>
        ))}
      </div>

      <div className="section-head" style={{ marginBottom: 18 }}>
        <h2 className="display display-3" style={{ fontSize: 24 }}>
          ادامهٔ مطالعه
        </h2>
        <span className="small faint">از جایی که رها کردی، ورق بخورد.</span>
      </div>
      <div className="pack-row">
        {packs.map((p, i) => (
          <Sheet key={p.title} className="pack" hoverable fold tape={i === 1 ? "tr" : undefined}>
            <div className="pack-top">
              <span className="chip">{p.tag}</span>
              <Icon name="pen" size={15} className="faint" />
            </div>
            <h3>{p.title}</h3>
            <div className="pack-meta">
              <span className="tiny faint">{p.pages}</span>
              <span className="tiny faint">·</span>
              <span className="tiny faint">{p.sources} منبع</span>
              <span className="tiny faint">·</span>
              <span className="tiny faint">مهلت {p.due}</span>
            </div>
            <FoldProgress value={p.progress} />
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <span className="small muted num">{p.progress}٪ خوانده</span>
              <CutButton ghost small>
                ادامه
              </CutButton>
            </div>
          </Sheet>
        ))}
      </div>
    </AppShell>
  );
}
