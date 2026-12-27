/**
 * The booklet page in the new world. This is the proof surface: every claim
 * is numbered, every claim carries the source page it came from, and the
 * source list is printed at the head of the sheet rather than hidden behind
 * a disclosure.
 */

import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { MockupLetterhead, useSingleColumn } from "./MockupShell";
import { MOCK_BOOKLET } from "./data";

type DownloadState = "idle" | "preparing" | "ready";

const DOWNLOAD_COPY: Record<DownloadState, string> = {
  idle: "دانلود PDF",
  preparing: "در حال آماده‌سازی…",
  ready: "PDF آماده است",
};

export function MockupBooklet() {
  // The colophon stacks under the proof sheet on narrow screens, so the
  // download button moves up into the title block. Only one copy is ever
  // rendered, so the name stays unique for assistive technology.
  const single = useSingleColumn();
  const [pdfState, setPdfState] = useState<DownloadState>("idle");
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  const startDownload = () => {
    if (pdfState !== "idle") return;
    setPdfState("preparing");
    timer.current = window.setTimeout(() => setPdfState("ready"), 900);
  };

  return (
    <div className="mp-root">
      <MockupLetterhead active="مرور" />

      <div className="mp-desk">
        <section className="mp-sheet">
          <div className="mp-sheet-body">
            <div className="mp-sheet-main">
              <div className="mp-title-block">
                <div className="mp-headline">
                  <h1>جزوهٔ چرخهٔ قلب</h1>
                  <div className="mp-kicker">
                    از «چرخهٔ قلب.pdf» و «جلسهٔ ۴ — صدای درس» · ۲۴ صفحه · ۳۱ ارجاع
                  </div>
                </div>
                {single ? (
                  <button
                    className="mp-btn solid"
                    type="button"
                    onClick={startDownload}
                    aria-live="polite"
                  >
                    {DOWNLOAD_COPY[pdfState]}
                  </button>
                ) : null}
                <div className="mp-stamp">نسخهٔ چاپی ۱ · ۳۱ برگ</div>
              </div>

              <section className="mp-group" style={{ marginTop: 18 }}>
                <div className="mp-group-head">
                  <span className="sq" />
                  <h2>منابع این جزوه</h2>
                  <span className="n">۲ منبع</span>
                </div>
                <div className="mp-lines">
                  <div className="mp-line">
                    <span className="no">۰۱</span>
                    <span className="name">چرخهٔ قلب.pdf</span>
                    <span className="meta">PDF · ۱۸ صفحه</span>
                    <span className="leader" aria-hidden="true" />
                    <span className="ref">ص ۱ تا ۱۸</span>
                  </div>
                  <div className="mp-line">
                    <span className="no">۰۲</span>
                    <span className="name">جلسهٔ ۴ — صدای درس</span>
                    <span className="meta">صوت · ۴۲ دقیقه</span>
                    <span className="leader" aria-hidden="true" />
                    <span className="ref">۰۰:۱۲ تا ۰۰:۲۱</span>
                  </div>
                </div>
              </section>

              {MOCK_BOOKLET.map((section) => (
                <section className="mp-group" key={section.heading}>
                  <div className="mp-group-head">
                    <span className="sq" />
                    <h2>{section.heading}</h2>
                  </div>
                  {section.note ? (
                    <p className="mp-section-note">{section.note}</p>
                  ) : null}
                  <div className="mp-lines" style={{ borderTop: "none" }}>
                    {section.claims.map((claim) => (
                      <article className="mp-claim" key={claim.no}>
                        <span className="no">{claim.no}</span>
                        <div>
                          <h3>{claim.title}</h3>
                          <p>{claim.body}</p>
                          <a className="mp-cite" href="#source">
                            <span aria-hidden="true">▸</span>
                            منبع: {claim.cite}
                          </a>
                        </div>
                      </article>
                    ))}
                  </div>
                </section>
              ))}
            </div>

            <aside className="mp-colophon">
              <section className="mp-panel">
                <h2 className="mp-panel-title">این جزوه</h2>
                <div className="mp-box">
                  <div className="mp-box-row">
                    <span>صفحات</span>
                    <b>۲۴</b>
                  </div>
                  <div className="mp-box-row">
                    <span>ارجاع‌ها</span>
                    <b>۳۱</b>
                  </div>
                  <div className="mp-box-row">
                    <span>پرسش‌ها</span>
                    <b>۱۲</b>
                  </div>
                  <div className="mp-box-row">
                    <span>پاسخ‌داده</span>
                    <b>۴</b>
                  </div>
                  <div className="cap mp-sample">نمونهٔ نمایشی</div>
                  {!single ? (
                    <button
                      className="mp-btn solid block"
                      type="button"
                      style={{ marginTop: 12 }}
                      onClick={startDownload}
                      aria-live="polite"
                    >
                      {DOWNLOAD_COPY[pdfState]}
                    </button>
                  ) : null}
                  <button className="mp-btn ghost block" type="button" style={{ marginTop: 8 }}>
                    دانلود DOCX
                  </button>
                  {pdfState !== "idle" ? (
                    <p className="cap mp-status" role="status">
                      {pdfState === "preparing"
                        ? "نسخهٔ چاپی در حال صفحه‌بندی است."
                        : "نسخهٔ چاپی با ۳۱ ارجاع آماده شد."}
                    </p>
                  ) : null}
                </div>
              </section>

              <section className="mp-panel">
                <h2 className="mp-panel-title">مرور این جزوه</h2>
                <div className="mp-box">
                  <div className="mp-box-row" style={{ borderBottom: 0, paddingTop: 0 }}>
                    <span>پرسش‌های باز</span>
                    <b>۸</b>
                  </div>
                  <div className="cap">پاسخ درست ۳ · پاسخ نادرست ۱</div>
                  <Link className="mp-btn block" to="/mockup/workspace" style={{ marginTop: 12 }}>
                    شروع مرور
                  </Link>
                </div>
              </section>

              <section className="mp-panel">
                <h2 className="mp-panel-title">حریم خصوصی</h2>
                <div className="mp-box">
                  <div className="cap">
                    رونویسی صوت در مرورگر انجام می‌شود؛ فایل صدا از دستگاه بیرون نمی‌رود.
                  </div>
                </div>
              </section>
            </aside>
          </div>
        </section>
      </div>

      <footer className="mp-colophon-bar">
        <Link to="/mockup/workspace" style={{ color: "inherit" }}>
          ← بازگشت به داشبورد
        </Link>
        <span className="mp-spacer" />
        <span>گاماس — هر پاسخ با منبعش می‌آید</span>
      </footer>
    </div>
  );
}
