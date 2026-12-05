import { Link } from "react-router-dom";

export function FeaturesPage() {
  return <div className="site-container page-section"><span className="section-number" dir="ltr">GAMAS / FEATURES</span><h1 className="page-heading">ابزارهایی برای مطالعه دانشگاهی</h1><p className="page-intro">چشم‌انداز گاماس، همراهی با شما از گردآوری محتوای آموزشی تا مرور آموخته‌هاست.</p><p className="availability-note">امکانات زیر برای نسخه مستقل وب در حال توسعه‌اند و در این نسخه قابل استفاده نیستند.</p>
    <div className="feature-list"><section><span dir="ltr">01 / TRANSCRIPT</span><div><h2>از محتوا تا متن درس</h2><p>در طراحی محصول، پردازش محلی و ویرایش متن پیش از ارسال برای تولید جزوه در نظر گرفته شده است. مدل و پردازش محلی هنوز در دسترس نیست.</p></div></section>
    <section><span dir="ltr">02 / BOOKLET</span><div><h2>جزوه ساختاریافته</h2><p>اتصال تولید جزوه و دریافت خروجی‌ها به نسخه مستقل وب هنوز تکمیل نشده است.</p></div></section>
    <section><span dir="ltr">03 / REVIEW</span><div><h2>کتابخانه و مرور</h2><p>نسخه وب مستقل برای دسترسی به کتابخانه و پرسش‌های مرور هنوز در دسترس نیست.</p></div></section></div>
    <Link className="text-link" to="/blog">مطالب منتشرشده در مجله ←</Link></div>;
}

export function PricingPage() {
  return <div className="site-container page-section"><span className="section-number" dir="ltr">GAMAS / PRICING</span><h1 className="page-heading">تعرفه‌ها و اعتبار</h1><p className="page-intro">اطلاعات طرح‌ها و خرید اعتبار در نسخه مستقل وب هنوز در دسترس نیست. هیچ پرداختی در این صفحه انجام نمی‌شود.</p><div className="notice-block"><strong>در حال آماده‌سازی</strong><p>زمانی که سرویس پرداخت وب آماده شود، اطلاعات واقعی طرح‌ها در این بخش نمایش داده خواهد شد.</p></div><Link className="text-link" to="/faq">پرسش‌های متداول ←</Link></div>;
}

const questions = [
  ["آیا می‌توانم در نسخه وب ثبت‌نام کنم؟", "ثبت‌نام و ورود مستقل وب هنوز آماده نیست."],
  ["آیا پردازش محلی صوت در دسترس است؟", "خیر. مدل و پردازش محلی در نسخه فعلی پیاده‌سازی نشده است."],
  ["چگونه مطالب مجله را بخوانم؟", "مطالب منتشرشده از صفحه مجله در دسترس هستند و برای خواندن آن‌ها نیازی به ورود نیست."],
];
export function FaqPage() {
  return <div className="site-container page-section"><span className="section-number" dir="ltr">GAMAS / FAQ</span><h1 className="page-heading">پرسش‌های متداول</h1><p className="page-intro">پاسخ‌هایی درباره وضعیت فعلی نسخه مستقل وب.</p><div className="faq-list">{questions.map(([q, a]) => <details key={q}><summary>{q}<span aria-hidden="true">+</span></summary><p>{a}</p></details>)}</div></div>;
}

export function UnavailablePage({ title = "فضای کار" }: { title?: string }) {
  return <div className="site-container page-section unavailable"><span className="section-number" dir="ltr">GAMAS / COMING SOON</span><h1 className="page-heading">{title}</h1><p className="page-intro">این بخش در نسخه مستقل وب هنوز در دسترس نیست. برای حفظ امنیت حساب و داده‌ها، امکان ورود یا انجام عملیات در این صفحه فعال نشده است.</p><Link className="site-button secondary" to="/">بازگشت به خانه</Link></div>;
}
export function NotFoundPage() { return <div className="site-container page-section"><span className="section-number" dir="ltr">404 / NOT FOUND</span><h1 className="page-heading">صفحه پیدا نشد.</h1><Link className="site-button secondary" to="/">بازگشت به خانه</Link></div>; }
