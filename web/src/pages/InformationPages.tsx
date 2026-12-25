import blogBookletsWebp from "../assets/marketing/blog-booklets.webp";
import blogStethoscopeWebp from "../assets/marketing/blog-stethoscope.webp";
import bookletWebp from "../assets/marketing/booklet-photo.webp";
import micWebp from "../assets/marketing/mic-3d.webp";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { formatCredits, formatMoney, packLabel, toFa } from "../lib/format";
import { api, type CreditTariffs, type PlanOption } from "../services/api";

export function FeaturesPage() {
  return (
    <div className="site-container page-section">
      <h1 className="page-heading">ابزارهایی برای مطالعه دانشگاهی</h1>
      <p className="page-intro">
        از فایل درسی تا جزوه و مرور، هر خروجی به محتوای اصلی و منبعش وصل می‌ماند.
      </p>
      <div className="feature-list">
        <section>
          <img className="feature-photo" src={blogBookletsWebp} alt="سه جزوهٔ چاپی روی هم" width={800} height={500} loading="lazy" decoding="async" />
          <div>
            <h2>کتابخانهٔ مطالعاتی</h2>
            <p>
              بسته‌های مطالعاتی خود را بسازید، وضعیت پردازش آن‌ها را دنبال کنید و
              جزوه، خلاصه و فایل‌های خروجی را در کنار منبع نگه دارید.
            </p>
          </div>
        </section>
        <section>
          <img className="feature-photo" src={bookletWebp} alt="جزوهٔ باز با جملهٔ هایلایت‌شده" width={800} height={500} loading="lazy" decoding="async" />
          <div>
            <h2>مرور و تمرین</h2>
            <p>
              پرسش‌های ساخته‌شده از بسته‌های شما گروه‌بندی می‌شوند؛ پاسخ دهید، توضیح
              درست را ببینید و برای بررسی بیشتر به صفحهٔ منبع برگردید.
            </p>
          </div>
        </section>
        <section>
          <img className="feature-photo" src={blogStethoscopeWebp} alt="گوشی پزشکی کنار دفترچه" width={800} height={500} loading="lazy" decoding="async" />
          <div>
            <h2>کاوش</h2>
            <p>
              پرسش‌های تأییدشده با ارجاع علمی را مرور کنید. منبع هر پاسخ در کنار
              پرسش دیده می‌شود.
            </p>
          </div>
        </section>
        <section>
          <img className="feature-photo" src={micWebp} alt="میکروفون سرامیکی رومیزی" width={800} height={500} loading="lazy" decoding="async" />
          <div>
            <h2>رونویسی محلی</h2>
            <p>
              TinyASR صدای درس را در مرورگر به متن قابل ویرایش تبدیل می‌کند؛ فایل
              صوتی از دستگاه بیرون نمی‌رود.
            </p>
          </div>
        </section>
      </div>
      <Link className="text-link" to="/blog">
        مطالب مجلهٔ گاماس <span aria-hidden="true">←</span>
      </Link>
    </div>
  );
}

export function PricingPage() {
  const [plans, setPlans] = useState<PlanOption[] | null>(null);
  const [tariffs, setTariffs] = useState<CreditTariffs | null>(null);
  const [error, setError] = useState(false);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setPlans(null);
    setError(false);
    api
      .getPlans(controller.signal)
      .then((result) => {
        setPlans(result.plans);
        setTariffs(result.tariffs ?? null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      });
    return () => controller.abort();
  }, [version]);

  return (
    <div className="site-container page-section">
      <h1 className="page-heading">تعرفه‌ها و اعتبار</h1>
      <p className="page-intro">
        همهٔ کارها در گاماس با «اعتبار» سنجیده می‌شوند. برای خرید آنلاین و شارژ
        فوری، وارد حساب خود شوید و به کیف پول بروید.
      </p>
      {tariffs && (
        <ul className="page-intro">
          <li>ساخت هر کتابچه: {formatCredits(tariffs.booklet_credits)}</li>
          <li>هر سؤال تولیدشده: {formatCredits(tariffs.question_credits)}</li>
          <li>
            خروجی گرفتن:{" "}
            {tariffs.export_credits > 0 ? formatCredits(tariffs.export_credits) : "رایگان"}
          </li>
        </ul>
      )}
      <div className="section-rule" />
      {!plans && !error && <p role="status">در حال دریافت تعرفه‌ها…</p>}
      {error && (
        <div role="alert">
          <p>دریافت تعرفه‌ها ممکن نشد. اتصال خود را بررسی کنید.</p>
          <button className="site-button secondary" type="button" onClick={() => setVersion((value) => value + 1)}>
            تلاش دوباره
          </button>
        </div>
      )}
      {plans && plans.length === 0 && <p>در حال حاضر بسته‌ای برای فروش فعال نیست.</p>}
      {plans && plans.length > 0 && (
        <div className="pricing-grid">
          {plans.map((plan) => (
            <article className="pricing-card" key={plan.code}>
              <span className="article-category" dir="ltr">{plan.code}</span>
              <h2>{packLabel(plan.credits)}</h2>
              <div className="price-value nums">{formatCredits(plan.credits)}</div>
              <p>{plan.validity_days ? `اعتبار ${toFa(plan.validity_days)} روزه` : "بدون انقضا"}</p>
              <div className="article-meta">
                <span className="nums">
                  مبلغ خرید: {formatMoney(plan.price)}
                  {plan.original_price && plan.original_price > plan.price && (
                    <> (<s>{formatMoney(plan.original_price)}</s>)</>
                  )}
                </span>
              </div>
              <Link className="site-button secondary" to="/login">رفتن به کیف پول</Link>
            </article>
          ))}
        </div>
      )}
      <Link className="text-link" to="/faq">پرسش‌های متداول <span aria-hidden="true">←</span></Link>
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
    "با پاسخ درست در کاوش امتیاز می‌گیرید و در بخش «جوایز» آن را به اعتبار مطالعاتی تبدیل می‌کنید.",
  ],
  [
    "چگونه مطالب مجله را بخوانم؟",
    "مطالب منتشرشده از صفحه مجله در دسترس هستند و برای خواندن آن‌ها نیازی به ورود نیست.",
  ],
];

export function FaqPage() {
  return (
    <div className="site-container page-section">
      <h1 className="page-heading">پرسش‌های متداول</h1>
      <p className="page-intro">پاسخ‌هایی درباره استفاده از نسخهٔ مستقل وب گاماس.</p>
      <div className="faq-list">
        {questions.map(([question, answer]) => (
          <details key={question}>
            <summary>
              {question}
              <span aria-hidden="true">+</span>
            </summary>
            <p>{answer}</p>
          </details>
        ))}
      </div>
    </div>
  );
}

export function NotFoundPage() {
  return (
    <div className="site-container page-section">
      <h1 className="page-heading">صفحه پیدا نشد.</h1>
      <Link className="site-button secondary" to="/">بازگشت به خانه</Link>
    </div>
  );
}
