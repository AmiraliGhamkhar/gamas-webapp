import AppShell from "../components/AppShell.jsx";
import { CutButton, Ecg, Icon, Sheet } from "../components/paper.jsx";

export default function Review() {
  return (
    <AppShell>
      <div className="page-head">
        <div>
          <h1 className="display display-3">مرور</h1>
          <p className="muted small">دور تکرار فاصله‌دار — از بستهٔ «جزوهٔ فصل سوم زیست».</p>
        </div>
        <span className="chip hot">
          <Icon name="spark" size={13} />
          دور ۳ از ۵
        </span>
      </div>

      <div className="review-layout">
        <div style={{ display: "grid", gap: 18 }}>
          <Sheet className="qcard" stack tape="mid">
            <div className="q-source">
              <span className="chip tiny">زیست</span>
              <span className="chip tiny num">پرسش ۴ از ۱۰</span>
              <span className="tiny faint" style={{ marginInlineStart: "auto" }}>
                منبع: بخش دوم، ص ۱۲
              </span>
            </div>
            <div>
              <Ecg height={26} />
              <p className="q-text">در مدار سری، جریان در همهٔ مقاومت‌ها چگونه است؟</p>
            </div>
            <div className="answers" role="radiogroup" aria-label="گزینه‌ها">
              <button className="answer correct" role="radio" aria-checked="true">
                <span className="ans-dot" aria-hidden="true" />
                برابر است
              </button>
              <button className="answer" role="radio" aria-checked="false">
                <span className="ans-dot" aria-hidden="true" />
                در مقاومت کمتر، بیشتر است
              </button>
              <button className="answer" role="radio" aria-checked="false">
                <span className="ans-dot" aria-hidden="true" />
                در مقاومت بیشتر، بیشتر است
              </button>
              <button className="answer" role="radio" aria-checked="false">
                <span className="ans-dot" aria-hidden="true" />
                بستگی به ولتاژ منبع دارد
              </button>
            </div>
            <div className="feedback good">
              <Icon name="check" size={17} />
              درست! جریان در مدار سری در همهٔ اجزاء برابر است؛ ولتاژ است که تقسیم می‌شود.
            </div>
            <div style={{ display: "flex", gap: 12, justifyContent: "flex-end" }}>
              <CutButton small>پرسش بعدی ←</CutButton>
              <CutButton small hot>
                تأیید و ادامه
              </CutButton>
            </div>
          </Sheet>
        </div>

        <aside style={{ display: "grid", gap: 16 }}>
          <Sheet className="session-stats" hoverable>
            <h3 style={{ fontSize: 15, fontWeight: 800 }}>دفترچهٔ این دور</h3>
            <hr className="divider-dash" />
            <div className="ss-row">
              <span className="small muted">پاسخ درست</span>
              <span className="ss-num num" style={{ color: "var(--ok)" }}>
                ۱۲
              </span>
            </div>
            <div className="ss-row">
              <span className="small muted">پاسخ نادرست</span>
              <span className="ss-num num" style={{ color: "var(--bad)" }}>
                ۳
              </span>
            </div>
            <div className="ss-row">
              <span className="small muted">دقت</span>
              <span className="ss-num num">۸۴٪</span>
            </div>
            <hr className="divider-dash" />
            <p className="tiny faint">تکرار بعدی ۳ پرسش سخت: فردا ۱۸:۰۰</p>
          </Sheet>
          <Sheet className="session-stats" d2 hoverable tape="tr">
            <h3 style={{ fontSize: 15, fontWeight: 800 }}>امتیاز پاداش</h3>
            <div className="ss-row">
              <span className="small muted">این دور</span>
              <span className="ss-num num" style={{ color: "var(--accent)" }}>
                +۲۴
              </span>
            </div>
            <p className="tiny faint">پاسخ درست پشت‌سرهم، امتیاز را چند برابر می‌کند.</p>
          </Sheet>
        </aside>
      </div>
    </AppShell>
  );
}
