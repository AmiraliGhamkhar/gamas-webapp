"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import monogram from "../assets/brand/monogram.svg";
import { AnimatedThemeToggler } from "../components/ui/animated-theme-toggler";
import { Magnetic } from "../components/ui/magnetic-button";
import { formatCredits, formatMoney, formatValidity, packLabel, toFa } from "../lib/format";
import { api, type PlanOption } from "../services/api";
import { useToast } from "../ui/ToastProvider";
import "./checkout.css";

const FALLBACK_PLANS: PlanOption[] = [
  { code: "pack_1500", credits: 1500, price: 69000, original_price: 85000, validity_days: null },
  { code: "pack_3000", credits: 3000, price: 119000, original_price: 159000, validity_days: null },
];

type PaymentMethod = "gateway" | "card";

function ArrowRight() {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.1"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M5 12h14" />
      <path d="m12 5 7 7-7 7" />
    </svg>
  );
}

export function CheckoutPage() {
  const toast = useToast();
  const [searchParams] = useSearchParams();
  const requestedPlan = searchParams.get("plan");
  const [plans, setPlans] = useState<PlanOption[]>(FALLBACK_PLANS);
  const [selectedCode, setSelectedCode] = useState<string>(() => {
    if (requestedPlan && FALLBACK_PLANS.some((p) => p.code === requestedPlan)) {
      return requestedPlan;
    }
    return FALLBACK_PLANS[0].code;
  });
  const [method, setMethod] = useState<PaymentMethod>("gateway");

  // Promo code state
  const [showPromo, setShowPromo] = useState(false);
  const [promoDraft, setPromoDraft] = useState("");
  const [promoApplied, setPromoApplied] = useState<string | null>(null);

  // Form fields
  const [email, setEmail] = useState("");
  const [fullName, setFullName] = useState("");
  const [gateway, setGateway] = useState("shaparak");
  const [phone, setPhone] = useState("");
  const [cardLast4, setCardLast4] = useState("");
  const [trackingCode, setTrackingCode] = useState("");
  const [country, setCountry] = useState("IR");
  const [address, setAddress] = useState("");
  const [saveInfo, setSaveInfo] = useState(true);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api
      .getPlans(controller.signal)
      .then((res) => {
        if (res.plans.length > 0) {
          setPlans(res.plans);
          const matched = requestedPlan
            ? res.plans.find((p) => p.code === requestedPlan)
            : undefined;
          setSelectedCode(matched ? matched.code : res.plans[0].code);
        }
      })
      .catch(() => {
        /* keep fallback packs for preview resilience */
      });
    return () => controller.abort();
  }, [requestedPlan]);

  const currentIndex = Math.max(
    0,
    plans.findIndex((item) => item.code === selectedCode),
  );
  const selectedPlan = plans[currentIndex] ?? FALLBACK_PLANS[0];
  const upgradePlan = plans.length > 1 ? plans[plans.length - 1] : null;
  const isUpgraded = Boolean(upgradePlan && selectedPlan.code === upgradePlan.code);

  const subtotal = selectedPlan.price;
  const promoDiscount = promoApplied ? Math.round(subtotal * 0.1) : 0;
  const totalDue = Math.max(0, subtotal - promoDiscount);

  const handleToggleUpgrade = () => {
    if (!upgradePlan) return;
    if (isUpgraded) {
      setSelectedCode(plans[0].code);
    } else {
      setSelectedCode(upgradePlan.code);
    }
  };

  const handleApplyPromo = () => {
    const code = promoDraft.trim().toUpperCase();
    if (!code) {
      toast.warning("کد تخفیف وارد نشده", "لطفاً یک کد تخفیف معتبر بنویسید.");
      return;
    }
    if (code === "GAMAS10" || code === "STUDENT10") {
      setPromoApplied(code);
      setShowPromo(false);
      toast.success("کد تخفیف اعمال شد", "۱۰٪ تخفیف روی مبلغ این سفارش محاسبه شد.");
    } else {
      toast.error("کد تخفیف نامعتبر است", "می‌توانید کد GAMAS10 را امتحان کنید.");
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!email.trim() || !email.includes("@")) {
      toast.error("ایمیل معتبر نیست", "لطفاً نشانی ایمیل حساب خود را درست وارد کنید.");
      return;
    }
    if (!fullName.trim()) {
      toast.error("نام وارد نشده", "لطفاً نام و نام خانوادگی خود را تکمیل کنید.");
      return;
    }
    if (method === "card" && (!trackingCode.trim() || cardLast4.trim().length < 4)) {
      toast.error("اطلاعات واریز ناقص است", "۴ رقم آخر کارت و کد پیگیری تراکنش را وارد کنید.");
      return;
    }

    setSubmitting(true);
    window.setTimeout(() => {
      setSubmitting(false);
      if (method === "gateway") {
        toast.info(
          "در حال اتصال به درگاه امن",
          `سفارش ${packLabel(selectedPlan.credits)} به مبلغ ${formatMoney(totalDue)} آمادهٔ پرداخت است.`,
        );
      } else {
        toast.success(
          "رسید واریز ثبت شد",
          "تراکنش کارت به کارت شما پس از بررسی در کیف پول تأیید می‌شود.",
        );
      }
    }, 600);
  };

  return (
    <div className="co-shell" dir="rtl">
      {/* Start Panel (Right in RTL): Obsidian Order Summary */}
      <aside className="co-summary" aria-label="خلاصه سفارش">
        <div className="co-summary-inner">
          <div className="co-topbar">
            <Link className="co-back" to="/pricing">
              <ArrowRight />
              <span>بازگشت</span>
            </Link>
            <Link className="co-brand" to="/" aria-label="خانه گاماس">
              <img src={monogram} alt="" width={28} height={28} />
              <span className="co-brand-word">گاماس</span>
              <span className="co-brand-latin" dir="ltr">
                GAMAS
              </span>
            </Link>
          </div>

          <div className="co-heading-block">
            <p className="co-eyebrow">شارژ کیف پول</p>
            <h1 className="co-title">پرداخت</h1>
            <p className="co-plan-lead">{packLabel(selectedPlan.credits)}</p>
            <div className="co-hero-price">
              <span className="co-hero-price-val nums">{formatMoney(totalDue)}</span>
              <span className="co-hero-price-unit">
                / {formatCredits(selectedPlan.credits)}
              </span>
            </div>
          </div>

          {/* Highlighted plan summary card + upgrade toggle */}
          <div className="co-plan-box">
            <div className="co-plan-box-main">
              <div>
                <p className="co-plan-name">{packLabel(selectedPlan.credits)}</p>
                <p className="co-plan-meta">{formatValidity(selectedPlan.validity_days)}</p>
              </div>
              <span className="co-plan-price nums">{formatMoney(selectedPlan.price)}</span>
            </div>

            {upgradePlan && upgradePlan.code !== plans[0].code && (
              <div className="co-plan-switch">
                <span className="co-switch-label" onClick={handleToggleUpgrade}>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={isUpgraded}
                    aria-label="ارتقا به بستهٔ پیشنهادی ترم"
                    className="co-toggle"
                    onClick={(e) => {
                      e.stopPropagation();
                      handleToggleUpgrade();
                    }}
                  >
                    <span className="co-toggle-thumb" />
                  </button>
                  <span className="co-save-badge">بیشترین صرفه</span>
                  <span>بستهٔ {toFa(upgradePlan.credits)} اعتباری</span>
                </span>
                <span className="nums">{formatMoney(upgradePlan.price)}</span>
              </div>
            )}
          </div>

          {/* Ledger Breakdown */}
          <div className="co-ledger">
            <div className="co-ledger-row">
              <span className="co-ledger-label">جمع جزء</span>
              <span className="co-ledger-val nums">{formatMoney(subtotal)}</span>
            </div>

            <hr className="co-divider" />

            {!showPromo ? (
              <button
                type="button"
                className="co-promo-trigger"
                onClick={() => setShowPromo(true)}
              >
                {promoApplied ? `کد تخفیف فعال: ${promoApplied}` : "افزودن کد تخفیف"}
              </button>
            ) : (
              <div className="co-promo-form">
                <input
                  type="text"
                  className="co-promo-input"
                  dir="ltr"
                  placeholder="GAMAS10"
                  value={promoDraft}
                  onChange={(e) => setPromoDraft(e.target.value)}
                  aria-label="کد تخفیف"
                />
                <button
                  type="button"
                  className="co-promo-apply"
                  onClick={handleApplyPromo}
                >
                  اعمال
                </button>
              </div>
            )}

            {promoApplied && (
              <div className="co-ledger-row">
                <span className="co-ledger-label">تخفیف ({promoApplied})</span>
                <span className="co-ledger-val is-discount nums">
                  {`− ${formatMoney(promoDiscount)}`}
                </span>
              </div>
            )}

            <div className="co-ledger-row">
              <span className="co-ledger-label">مالیات و کارمزد</span>
              <span className="co-ledger-val nums">۰ تومان</span>
            </div>

            <hr className="co-divider" />

            <div className="co-total-row">
              <span>مبلغ قابل پرداخت</span>
              <span className="nums">{formatMoney(totalDue)}</span>
            </div>
          </div>
        </div>

        <footer className="co-summary-foot">
          <span>© ۱۴۰۵ گاماس</span>
          <div className="co-foot-links">
            <Link to="/faq">قوانین استفاده</Link>
            <Link to="/pricing">تعرفه‌ها</Link>
          </div>
        </footer>
      </aside>

      {/* End Panel (Left in RTL): Clean Payment Form */}
      <main className="co-form-pane">
        <div className="co-form-inner">
          <div className="co-form-head">
            <h2 className="co-form-title">تکمیل پرداخت</h2>
            <AnimatedThemeToggler className="h-9 w-9" />
          </div>

          <div className="co-methods" role="group" aria-label="روش پرداخت">
            <button
              type="button"
              className="co-method-btn"
              aria-pressed={method === "gateway"}
              onClick={() => setMethod("gateway")}
            >
              درگاه بانکی آنلاین
            </button>
            <button
              type="button"
              className="co-method-btn"
              aria-pressed={method === "card"}
              onClick={() => setMethod("card")}
            >
              کارت به کارت
            </button>
          </div>

          <form className="co-form" onSubmit={handleSubmit} noValidate>
            <div className="co-field">
              <label className="co-label" htmlFor="co-email">
                ایمیل
              </label>
              <input
                id="co-email"
                type="email"
                dir="ltr"
                className="co-input"
                placeholder="example@university.ac.ir"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>

            <div className="co-field">
              <label className="co-label" htmlFor="co-name">
                نام و نام خانوادگی
              </label>
              <input
                id="co-name"
                type="text"
                className="co-input"
                placeholder="مثلاً علی رضایی"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                required
              />
            </div>

            {method === "gateway" ? (
              <>
                <div className="co-field">
                  <label className="co-label" htmlFor="co-gateway">
                    درگاه پرداخت
                  </label>
                  <select
                    id="co-gateway"
                    className="co-select"
                    value={gateway}
                    onChange={(e) => setGateway(e.target.value)}
                  >
                    <option value="shaparak">شاپرک — درگاه امن زرین‌پال</option>
                    <option value="mellat">درگاه مستقیم به‌‌پرداخت ملت</option>
                  </select>
                </div>

                <div className="co-field">
                  <label className="co-label" htmlFor="co-phone">
                    شماره همراه (اختیاری)
                  </label>
                  <div className="co-input-group">
                    <input
                      id="co-phone"
                      type="tel"
                      dir="ltr"
                      className="co-input"
                      placeholder="0912 345 6789"
                      value={phone}
                      onChange={(e) => setPhone(e.target.value)}
                    />
                    <span className="co-input-badge" dir="ltr">
                      SHAPARAK
                    </span>
                  </div>
                </div>
              </>
            ) : (
              <div className="co-row-2">
                <div className="co-field">
                  <label className="co-label" htmlFor="co-card4">
                    ۴ رقم آخر کارت مبدا
                  </label>
                  <input
                    id="co-card4"
                    type="text"
                    inputMode="numeric"
                    maxLength={4}
                    dir="ltr"
                    className="co-input nums"
                    placeholder="1234"
                    value={cardLast4}
                    onChange={(e) => setCardLast4(e.target.value.replace(/\D/g, ""))}
                    required
                  />
                </div>
                <div className="co-field">
                  <label className="co-label" htmlFor="co-tracking">
                    کد پیگیری تراکنش
                  </label>
                  <input
                    id="co-tracking"
                    type="text"
                    dir="ltr"
                    className="co-input nums"
                    placeholder="74829103"
                    value={trackingCode}
                    onChange={(e) => setTrackingCode(e.target.value)}
                    required
                  />
                </div>
              </div>
            )}

            <div className="co-field">
              <label className="co-label" htmlFor="co-country">
                نشانی صورت‌حساب
              </label>
              <div className="co-stacked">
                <select
                  id="co-country"
                  className="co-select"
                  value={country}
                  onChange={(e) => setCountry(e.target.value)}
                >
                  <option value="IR">ایران</option>
                  <option value="OTHER">سایر کشورها</option>
                </select>
                <input
                  type="text"
                  className="co-input"
                  placeholder="شهر یا نشانی (اختیاری)"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  aria-label="شهر یا نشانی صورت‌حساب"
                />
              </div>
            </div>

            <label className="co-check-row">
              <input
                type="checkbox"
                checked={saveInfo}
                onChange={(e) => setSaveInfo(e.target.checked)}
              />
              <span>اطلاعات من برای خریدهای سریع‌تر بعدی با امنیت ذخیره شود</span>
            </label>

            <div className="co-submit-wrap">
              <Magnetic strength={0.14}>
                <button
                  type="submit"
                  className="co-submit nums"
                  disabled={submitting}
                >
                  {submitting
                    ? "در حال آماده‌سازی…"
                    : `پرداخت ${formatMoney(totalDue)}`}
                </button>
              </Magnetic>
            </div>

            <p className="co-legal">
              با تأیید پرداخت، شرایط استفاده از خدمات گاماس را می‌پذیرید. اعتبار
              خریداری‌شده بلافاصله پس از تأیید تراکنش به کیف پول اضافه می‌شود.
            </p>
          </form>
        </div>
      </main>
    </div>
  );
}
