import { Link } from "react-router-dom";
import monogram from "../assets/brand/monogram.svg";

interface FooterLinkItem {
  label: string;
  to?: string;
  href?: string;
}

interface FooterColumn {
  title: string;
  links: FooterLinkItem[];
}

export function SiteFooter({ english }: { english: boolean }) {
  const columns: FooterColumn[] = english
    ? [
        {
          title: "Pages",
          links: [
            { label: "Features", to: "/features" },
            { label: "Explore", to: "/app/explore" },
            { label: "Transcribe", to: "/transcribe" },
            { label: "Pricing", to: "/pricing" },
            { label: "Journal", to: "/blog" },
          ],
        },
        {
          title: "Socials",
          links: [
            { label: "Telegram", href: "#social-telegram" },
            { label: "Instagram", href: "#social-instagram" },
            { label: "X (Twitter)", href: "#social-x" },
            { label: "LinkedIn", href: "#social-linkedin" },
          ],
        },
        {
          title: "Legal",
          links: [
            { label: "Privacy Policy", href: "#legal-privacy" },
            { label: "Terms of Service", href: "#legal-terms" },
            { label: "Cookie Policy", href: "#legal-cookies" },
          ],
        },
        {
          title: "Register",
          links: [
            { label: "Sign Up", to: "/register" },
            { label: "Login", to: "/login" },
            { label: "Forgot Password", to: "/recovery" },
          ],
        },
      ]
    : [
        {
          title: "صفحات",
          links: [
            { label: "امکانات", to: "/features" },
            { label: "کاوش", to: "/app/explore" },
            { label: "رونویسی محلی", to: "/transcribe" },
            { label: "قیمت‌ها", to: "/pricing" },
            { label: "مجله", to: "/blog" },
          ],
        },
        {
          title: "شبکه‌های اجتماعی",
          links: [
            { label: "تلگرام", href: "#social-telegram" },
            { label: "اینستاگرام", href: "#social-instagram" },
            { label: "ایکس (توییتر)", href: "#social-x" },
            { label: "لینکدین", href: "#social-linkedin" },
          ],
        },
        {
          title: "قوانین",
          links: [
            { label: "حریم خصوصی", href: "#legal-privacy" },
            { label: "شرایط استفاده", href: "#legal-terms" },
            { label: "سیاست کوکی‌ها", href: "#legal-cookies" },
          ],
        },
        {
          title: "حساب کاربری",
          links: [
            { label: "ثبت‌نام", to: "/register" },
            { label: "ورود", to: "/login" },
            { label: "بازیابی رمز عبور", to: "/recovery" },
          ],
        },
      ];

  return (
    <footer className="site-footer gamas-footer" aria-label={english ? "Site footer" : "پاورقی سایت"}>
      <div className="gamas-footer-divider" aria-hidden="true" />
      <div className="gamas-footer-container">
        <div className="gamas-footer-top">
          <div className="gamas-footer-brand">
            <Link
              to={english ? "/en" : "/"}
              className="gamas-footer-brand-link"
              aria-label={english ? "Gamas home" : "خانه گاماس"}
            >
              <span className="gamas-footer-logo-tile">
                <img src={monogram} alt="" width={24} height={24} />
              </span>
              <span className="gamas-footer-brand-name">
                {english ? "Gamas" : "گاماس"}
              </span>
            </Link>
            <p className="gamas-footer-copyright">
              {english
                ? "© copyright Gamas 2027. All rights reserved."
                : "© ۱۴۰۵ گاماس. تمامی حقوق محفوظ است."}
            </p>
          </div>

          <nav
            className="gamas-footer-columns"
            aria-label={english ? "Footer navigation" : "ناوبری پایین صفحه"}
          >
            {columns.map((col) => (
              <div key={col.title} className="gamas-footer-col">
                <h3 className="gamas-footer-col-title">{col.title}</h3>
                <ul className="gamas-footer-list">
                  {col.links.map((item) => (
                    <li key={item.label}>
                      {item.to ? (
                        <Link to={item.to} className="gamas-footer-link">
                          {item.label}
                        </Link>
                      ) : (
                        <a href={item.href} className="gamas-footer-link">
                          {item.label}
                        </a>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </nav>
        </div>

        <div className="gamas-footer-watermark-wrap" aria-hidden="true">
          <span className="gamas-footer-watermark" dir="ltr">
            Gamas
          </span>
        </div>
      </div>
    </footer>
  );
}
