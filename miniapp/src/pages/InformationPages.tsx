import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, PlanOption } from "../services/api";

export function FeaturesPage() {
  return (
    <div className="site-container page-section">
      <span className="section-number" dir="ltr">
        GAMAS / FEATURES
      </span>
      <h1 className="page-heading">ابزارهایی برای مطالعه دانشگاهی</h1>
      <p className="page-intro">
        چشم‌انداز گاماس، همراهی با شما از گردآوری محتوای آموزشی تا مرور آموخته‌هاست.
      </p>
      <div className="feature-list">
        <section>
          <span dir="ltr">01 / LIBRARY</span>
          <div>
            <h2>کتابخانهٔ مطالعاتی</h2>
            <p>
              بسته‌های مطالعاتی خود را بسازید، وضعیت پردازش آن‌ها را دنبال کنید و
              خروجی‌های تولیدشده را دانلود کنید.
            </p>
          </div>
        </section>
        <section>
          <span dir="ltr">02 / REVIEW</span>
          <div>
            <h2>مرور و تمرین</h2>
            <p>
              پرسش‌های ساخته‌شده از بسته‌های شما گروه‌بندی می‌شوند؛ پاسخ دهید، توضیح
              درست را ببینید و پیشرفت خود را دنبال کنید.
            </p>
          </div>
        </section>
        <section>
          <span dir="ltr">03 / EXPLORE</span>
          <div>
            <h2>اکسپلور</h2>
            <p>
              بانک پرسش‌های تأییدشده با ارجاع علمی؛ هر پاسخ درست امتیاز پاداش دارد که
              در کیف پول قابل تبدیل به اعتبار است.
            </p>
          </div>
        </section>
      </div>
      <Link className="text-link" to="/blog">
        مطالب منتشرشده در مجله ←
      </Link>
    </div>
  );
}

export function PricingPage() {
  const [plans, setPlans] = useState<PlanOption[] | null>(null);
  const [error, setError] = useState(false);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setPlans(null);
    setError(false);
    api
      .getPlans(controller.signal)
      .then((result) => setPlans(result.plans))
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      });
    return () => controller.abort();
  }, [version]);

  return (
    <div className="site-container page-section">
      <span className="section-number" dir="ltr">
        GAMAS / PRICING
      </span>
      <h1 className="page-heading">تعرفه‌ها و اعتبار</h1>
      <p className="page-intro">
        بسته‌های اعتبار گاماس با قیمت‌های واقعی سرور. هیچ پرداختی در این صفحه انجام
        نمی‌شود؛ خرید زمانی که درگاه پرداخت وب آماده شود در همین بخش فعال می‌گردد.
      </p>
      <div className="section-rule" />
      {!plans && !error && <p role="status">در حال دریافت تعرفه‌ها…</p>}
      {error && (
        <div role="alert">
          <p>دریافت تعرفه‌ها ممکن نشد. اتصال خود را بررسی کنید.</p>
          <button className="site-button secondary" type="button" onClick={() => setVersion((v) => v + 1)}>
            تلاش دوباره
          </button>
        </div>
      )}
      {plans && plans.length === 0 && (
        <p>در حال حاضر بسته‌ای برای فروش فعال نیست.</p>
      )}
      {plans && plans.length > 0 && (
        <div className="article-grid">
          {plans.map((plan) => (
            <article className="article-item" key={plan.code}>
              <span className="article-category" dir="ltr">
                {plan.code}
              </span>
              <h2>
                بستهٔ {plan.hours} ساعته
              </h2>
              <p>
                {plan.validity_days
                  ? `اعتبار ${plan.validity_days} روزه`
                  : "بدون انقضا"}
              </p>
              <div className="article-meta">
                <span>
                  {new Intl.NumberFormat("fa-IR").format(plan.price)} تومان
                </span>
                {plan.original_price && plan.original_price > plan.price && (
                  <span>
                    <s>{new Intl.NumberFormat("fa-IR").format(plan.original_price)}</s>{" "}
                    قیمت پیش از تخفیف
                  </span>
                )}
              </div>
            </article>
          ))}
        </div>
      )}
      <Link className="text-link" to="/faq">
        پرسش‌های متداول ←
      </Link>
    </div>
  );
}

const questions: [string, string][] = [
  [
    "چگونه در نسخهٔ وب ثبت‌نام کنم؟",
    "از صفحه «ایجاد حساب» با ایمیل و گذرواژه ثبت‌نام کنید؛ ورود و بازیابی گذرواژه نیز از همان‌جا در دسترس است.",
  ],
  [
    "آیا می‌توانم فایل‌هایم را پردازش کنم؟",
    "در کتابخانهٔ فضای کار می‌توانید بستهٔ مطالعاتی بسازید و خروجی‌های تولیدشده را دانلود کنید؛ وضعیت هر بسته را سرور گاماس تعیین می‌کند.",
  ],
  [
    "امتیاز پاداش چیست؟",
    "با پاسخ درست در اکسپلور امتیاز می‌گیرید و در بخش «جوایز» آن را به اعتبار مطالعاتی تبدیل می‌کنید.",
  ],
  [
    "چگونه مطالب مجله را بخوانم؟",
    "مطالب منتشرشده از صفحه مجله در دسترس هستند و برای خواندن آن‌ها نیازی به ورود نیست.",
  ],
];
export function FaqPage() {
  return (
    <div className="site-container page-section">
      <span className="section-number" dir="ltr">
        GAMAS / FAQ
      </span>
      <h1 className="page-heading">پرسش‌های متداول</h1>
      <p className="page-intro">پاسخ‌هایی درباره استفاده از نسخهٔ مستقل وب گاماس.</p>
      <div className="faq-list">
        {questions.map(([q, a]) => (
          <details key={q}>
            <summary>
              {q}
              <span aria-hidden="true">+</span>
            </summary>
            <p>{a}</p>
          </details>
        ))}
      </div>
    </div>
  );
}

export function NotFoundPage() {
  return (
    <div className="site-container page-section">
      <span className="section-number" dir="ltr">
        404 / NOT FOUND
      </span>
      <h1 className="page-heading">صفحه پیدا نشد.</h1>
      <Link className="site-button secondary" to="/">
        بازگشت به خانه
      </Link>
    </div>
  );
}
