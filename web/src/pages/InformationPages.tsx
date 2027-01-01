import blogBookletsWebp from "../assets/marketing/blog-booklets.webp";
import blogStethoscopeWebp from "../assets/marketing/blog-stethoscope.webp";
import bookletWebp from "../assets/marketing/booklet-photo.webp";
import micWebp from "../assets/marketing/mic-3d.webp";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  InkOrbitPricing,
  InkOrbitPricingSkeleton,
} from "../components/ui/ink-orbit-pricing";
import { api, type CreditTariffs, type PlanOption } from "../services/api";

export function FeaturesPage() {
  return (
    <div className="site-container page-section">
      <h1 className="page-heading">ابزارهایی برای مطالعه دانشگاهی</h1>
      <p className="page-intro">
        از فایل خام کلاس تا جزوه و تمرین، هر نکته به صفحهٔ منبع خودش وصل می‌ماند تا خیالتان از درستی آن راحت باشد.
      </p>
      <div className="feature-list">
        <section>
          <img className="feature-photo" src={blogBookletsWebp} alt="سه جزوهٔ چاپی روی هم" width={800} height={500} loading="lazy" decoding="async" />
          <div>
            <h2>کتابخانهٔ مطالعاتی</h2>
            <p>
              فایل‌های هر درس را در یک بسته جمع کنید، وضعیت ساخت جزوه را ببینید و
              خروجی‌ها را کنار فایل اصلی نگه دارید.
            </p>
          </div>
        </section>
        <section>
          <img className="feature-photo" src={bookletWebp} alt="جزوهٔ باز با جملهٔ هایلایت‌شده" width={800} height={500} loading="lazy" decoding="async" />
          <div>
            <h2>مرور و تمرین</h2>
            <p>
              سؤال‌های هر بسته جداگانه دسته‌بندی می‌شوند. جواب بدهید، توضیح پاسخ
              درست را بخوانید و اگر شک داشتید، همان‌جا به صفحهٔ منبع برگردید.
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
              <bdi dir="ltr">TinyASR</bdi> صدای درس را در مرورگر به متن قابل ویرایش تبدیل می‌کند؛ فایل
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
        کارهای گاماس با «اعتبار» محاسبه می‌شوند و اعتبار خریداری‌شده همیشه در
        حسابتان باقی می‌ماند. برای شارژ آنلاین، وارد کیف پول شوید.
      </p>
      <div className="section-rule" />
      {!plans && !error && <InkOrbitPricingSkeleton />}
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
        <InkOrbitPricing plans={plans} tariffs={tariffs} />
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
    "بله. از بخش کتابخانه فایل یا متن درس را وارد کنید تا بستهٔ مطالعاتی ساخته شود و بعد خروجی PDF یا Word را دانلود کنید.",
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
      <p className="page-intro">سؤال‌های رایج دربارهٔ کار با نسخهٔ وب گاماس</p>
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

export { NotFoundPage } from "./NotFoundPage";
