/**
 * The workspace home in the new world: a printed sheet on a desk, a numbered
 * line for every unit of work, and the source reference set at the end of
 * each line. The colophon panel on the end side carries the credit, the
 * running job and today's prompt.
 */

import { Link } from "react-router-dom";
import { MockupLetterhead, useSingleColumn } from "./MockupShell";
import {
  MOCK_BOOKLETS,
  MOCK_REVIEWS,
  MOCK_SOURCES,
  type MockBooklet,
  type MockReview,
  type MockSource,
} from "./data";

function SourceLine({ item }: { item: MockSource }) {
  return (
    <Link to="/mockup/booklet" className="mp-line">
      <span className="no">{item.no}</span>
      <span className="name">{item.name}</span>
      <span className="meta">
        {item.kind} · {item.size}
      </span>
      <span className="leader" aria-hidden="true" />
      <span className="ref">{item.ref}</span>
    </Link>
  );
}

function BookletLine({ item }: { item: MockBooklet }) {
  return (
    <Link to="/mockup/booklet" className="mp-line">
      <span className="no">{item.no}</span>
      <span className="name">{item.name}</span>
      <span className="meta">{item.size}</span>
      <span className="leader" aria-hidden="true" />
      <span className="ref">
        {item.progress !== undefined ? (
          <>
            <span className="mp-progress">
              <i style={{ width: `${item.progress}%` }} />
            </span>
            <span className="mp-state run">{item.stateLabel}</span>
          </>
        ) : (
          <>
            {item.ref}
            <br />
            <span className="mp-state ok">{item.stateLabel}</span>
          </>
        )}
      </span>
    </Link>
  );
}

function ReviewLine({ item }: { item: MockReview }) {
  return (
    <Link to="/mockup/booklet" className="mp-line">
      <span className="no">{item.no}</span>
      <span className="name">{item.name}</span>
      <span className="meta">{item.size}</span>
      <span className="leader" aria-hidden="true" />
      <span className="ref">
        {item.ref}
        <br />
        <span className={`mp-state ${item.state}`}>{item.stateLabel}</span>
      </span>
    </Link>
  );
}

export function MockupWorkspace() {
  // The colophon stacks under the roster on narrow sheets, so the primary
  // action moves up into the title block. Only one copy is ever rendered.
  const single = useSingleColumn();

  return (
    <div className="mp-root">
      <MockupLetterhead active="داشبورد" />

      <div className="mp-desk">
        <section className="mp-sheet">
          <div className="mp-sheet-body">
            <div className="mp-sheet-main">
              <div className="mp-title-block">
                <div className="mp-headline">
                  <h1>داشبورد</h1>
                  <div className="mp-kicker">
                    سه منبع تازه این هفته — ۱۲ آبان ۱۴۰۵
                  </div>
                </div>
                {single ? (
                  <Link className="mp-btn solid" to="/mockup/workspace">
                    افزودن منبع
                  </Link>
                ) : null}
                <div className="mp-stamp">نسخهٔ چاپی ۱ · ۳۱ برگ</div>
              </div>

              <section className="mp-group">
                <div className="mp-group-head">
                  <span className="sq" />
                  <h2>منابع</h2>
                  <span className="n">۳ مورد</span>
                </div>
                <div className="mp-lines">
                  {MOCK_SOURCES.map((item) => (
                    <SourceLine key={item.no} item={item} />
                  ))}
                </div>
              </section>

              <section className="mp-group">
                <div className="mp-group-head">
                  <span className="sq" />
                  <h2>جزوه‌ها</h2>
                  <span className="n">۳ مورد</span>
                </div>
                <div className="mp-lines">
                  {MOCK_BOOKLETS.map((item) => (
                    <BookletLine key={item.no} item={item} />
                  ))}
                </div>
              </section>

              <section className="mp-group">
                <div className="mp-group-head">
                  <span className="sq" />
                  <h2>مرور</h2>
                  <span className="n">۲ مورد</span>
                </div>
                <div className="mp-lines">
                  {MOCK_REVIEWS.map((item) => (
                    <ReviewLine key={item.no} item={item} />
                  ))}
                </div>
              </section>
            </div>

            <aside className="mp-colophon">
              <section className="mp-panel">
                <h2 className="mp-panel-title">اعتبار</h2>
                <div className="mp-box">
                  <div className="cap">باقی‌مانده</div>
                  <div className="mp-figure">۱٬۲۴۰</div>
                  <div className="cap">دقیقه</div>
                  <div className="cap mp-sample">نمونهٔ نمایشی</div>
                  <div style={{ height: 12 }} />
                  <div className="mp-box-row">
                    <span>امتیاز پاداش</span>
                    <b>۹۵</b>
                  </div>
                  <div className="mp-box-row">
                    <span>بستهٔ فعال</span>
                    <b>۳ ساعت</b>
                  </div>
                  <div className="mp-box-row">
                    <span>دعوت‌ها</span>
                    <b>۳</b>
                  </div>
                  <Link className="mp-btn block" to="/mockup/workspace" style={{ marginTop: 12 }}>
                    کیف پول
                  </Link>
                  {!single ? (
                    <Link
                      className="mp-btn solid block"
                      to="/mockup/workspace"
                      style={{ marginTop: 8 }}
                    >
                      افزودن منبع
                    </Link>
                  ) : null}
                </div>
              </section>

              <section className="mp-panel">
                <h2 className="mp-panel-title">در حال ساخت</h2>
                <div className="mp-box">
                  <div className="mp-box-row" style={{ borderBottom: 0, paddingTop: 0 }}>
                    <span>جزوهٔ چرخهٔ قلب — فصل سوم</span>
                    <b>۶۸٪</b>
                  </div>
                  <span className="mp-progress" style={{ display: "block", maxWidth: "none" }}>
                    <i style={{ width: "68%" }} />
                  </span>
                  <div className="cap" style={{ marginTop: 10 }}>
                    مرحلهٔ تأیید منبع — ۱۸ ارجاع بررسی می‌شود
                  </div>
                </div>
              </section>

              <section className="mp-panel">
                <h2 className="mp-panel-title">پیشنهاد امروز</h2>
                <div className="mp-box">
                  <div className="mp-box-row" style={{ borderBottom: 0, paddingTop: 0 }}>
                    <span>مرور چرخهٔ قلب</span>
                    <b>۸ پرسش</b>
                  </div>
                  <div className="cap">۴ پاسخ‌داده — از همان‌جا ادامه بده</div>
                  <Link className="mp-btn block" to="/mockup/booklet" style={{ marginTop: 12 }}>
                    ادامهٔ مرور
                  </Link>
                </div>
              </section>
            </aside>
          </div>
        </section>
      </div>

      <footer className="mp-colophon-bar">
        <span>گاماس — هر پاسخ با منبعش می‌آید</span>
        <span className="mp-spacer" />
        <span>نسخهٔ ۴٫۱۲ · ۱۲ آبان ۱۴۰۵</span>
      </footer>
    </div>
  );
}
