/**
 * The public cover in the new world. The hero is not a picture of the
 * product — it is a real page of a Gamas booklet, printed with numbered
 * claims and their source pages, so the visitor sees the mechanism in the
 * first viewport instead of a claim about it.
 */

import { Link } from "react-router-dom";
import { MockupLetterhead, MockupMonogram } from "./MockupShell";
import { MOCK_WORKFLOW } from "./data";

export function MockupLanding() {
  return (
    <div className="mp-root mp-landing">
      <MockupLetterhead
        active=""
        right={
          <>
            <Link className="mp-btn ghost" to="/mockup/workspace" style={{ minHeight: 34, padding: "0 14px" }}>
              ورود
            </Link>
            <Link className="mp-btn solid" to="/mockup/workspace" style={{ minHeight: 34, padding: "0 14px" }}>
              ثبت‌نام
            </Link>
          </>
        }
      />

      <div className="mp-desk">
        <div className="mp-sheet">
          <div className="mp-cover">
            <div>
              <h1>میانبر تو به هر جزوه‌ای</h1>
              <p className="lede">
                فایل PDF، اسلاید، متن یا صدای درس را وارد کن؛ گاماس آن را می‌خواند و
                جزوه‌ای منبع‌دار می‌سازد که هر ادعایش به صفحهٔ خودش در منبع وصل است.
              </p>
              <div className="mp-cover-actions">
                <Link className="mp-btn solid" to="/mockup/workspace">
                  شروع رایگان
                  <span aria-hidden="true">←</span>
                </Link>
                <Link className="mp-btn ghost" to="/mockup/booklet">
                  یک نمونهٔ واقعی ببین
                </Link>
              </div>
              <p className="mp-cover-note">
                رونویسی صوت در مرورگر انجام می‌شود؛ فایل صدا از دستگاه بیرون نمی‌رود.
                تنها متنی که خودت تأیید کنی فرستاده می‌شود.
              </p>
            </div>

            <figure className="mp-specimen" style={{ margin: 0 }}>
              <div className="mp-specimen-head">
                <span className="t">جزوهٔ چرخهٔ قلب</span>
                <span className="s">نمونهٔ نمایشی</span>
              </div>
              <article className="mp-claim">
                <span className="no">۰۱</span>
                <div>
                  <h3>فازهای چرخهٔ سلولی</h3>
                  <p>
                    چرخهٔ سلولی از چهار فاز تشکیل شده است: G1 برای رشد، S برای
                    همانندسازی DNA، G2 برای آمادگی و M برای تقسیم.
                  </p>
                  <span className="mp-cite">
                    <span aria-hidden="true">▸</span>
                    منبع: ص ۲
                  </span>
                </div>
              </article>
              <article className="mp-claim">
                <span className="no">۰۲</span>
                <div>
                  <h3>شیب آرام‌سازی</h3>
                  <p>
                    شیب آرام‌سازی در سلول‌های ماهیچهٔ قلبی، از سرازیر شدن کلسیم
                    درون‌سلولی و بازگشت آن به شبکهٔ سارکوپلاسمیک وابسته است.
                  </p>
                  <span className="mp-cite">
                    <span aria-hidden="true">▸</span>
                    منبع: ص ۷
                  </span>
                </div>
              </article>
              <figcaption className="mp-specimen-foot">
                <span>۲ از ۳۱ ارجاع</span>
                <span>از «چرخهٔ قلب.pdf» · ص ۱ تا ۱۸</span>
              </figcaption>
            </figure>
          </div>

          <div className="mp-workflow">
            <div className="mp-group-head" style={{ marginTop: 0 }}>
              <span className="sq" />
              <h2>روش کار</h2>
              <span className="n">۳ مرحله</span>
            </div>
            <div className="mp-lines">
              {MOCK_WORKFLOW.map((step) => (
                <div className="mp-step" key={step.no}>
                  <span className="no">{step.no}</span>
                  <div className="body">
                    <h3>{step.title}</h3>
                    <p>{step.body}</p>
                  </div>
                  <span className="leader" aria-hidden="true" />
                  <span className="ref">{step.ref}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      <footer className="mp-colophon-bar">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
          <MockupMonogram size={18} />
          گاماس — هر پاسخ با منبعش می‌آید
        </span>
        <span className="mp-spacer" />
        <span>نسخهٔ ۴٫۱۲ · ۱۲ آبان ۱۴۰۵</span>
      </footer>
    </div>
  );
}
