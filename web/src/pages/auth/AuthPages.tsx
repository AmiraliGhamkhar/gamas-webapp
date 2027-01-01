import { useState, type FormEvent } from "react";
import { AnimatedThemeToggler } from "../../components/ui/animated-theme-toggler";
import { Magnetic } from "../../components/ui/magnetic-button";
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { toFa } from "../../lib/format";
import { useCountdown } from "../../lib/useCountdown";
import { describeError } from "../../lib/useAsync";
import monogram from "../../assets/brand/monogram.svg";
import authArtPanel from "../../assets/marketing/auth-art-panel.webp";

/** Mirrors the backend's OTP_RESEND_COOLDOWN_SECONDS and OTP_TTL_SECONDS. */
const RESEND_COOLDOWN_SECONDS = 60;
const CODE_TTL_MINUTES = 10;

interface LocationState {
  from?: string;
  expired?: boolean;
}

function useLoginTarget(): { from: string; expired: boolean } {
  const location = useLocation();
  const state = (location.state ?? {}) as LocationState;
  const raw = state.from;
  const from =
    typeof raw === "string" && raw.startsWith("/") && !raw.startsWith("//") && !raw.includes("\\")
      ? raw
      : "/app";
  return { from, expired: Boolean(state.expired) };
}

/** Full-viewport split-screen shell for Login, Register, and Recovery. */
function AuthShell({
  steps,
  activeStep,
  title,
  lead,
  children,
}: {
  steps?: string[];
  activeStep?: number;
  title: string;
  lead: string;
  children: React.ReactNode;
}) {
  return (
    <div className="gamas-auth-page" dir="rtl">
      <div className="gamas-auth-form-pane">
        <div className="gamas-auth-inner">
          <div className="gamas-auth-topbar">
            <Link to="/" className="gamas-auth-brand" aria-label="بازگشت به خانهٔ گاماس">
              <span className="gamas-auth-logo-tile">
                <img src={monogram} alt="" width={24} height={24} />
              </span>
              <span className="gamas-auth-brand-text">گاماس</span>
            </Link>

            <div className="flex items-center gap-2.5">
              <AnimatedThemeToggler className="h-9 w-9" />
              <Link to="/" className="gamas-auth-home-link">
                <span>بازگشت به خانه</span>
                <span aria-hidden="true">←</span>
              </Link>
            </div>
          </div>

          <header className="gamas-auth-header">
            <h1 className="gamas-auth-title">{title}</h1>
            <p className="gamas-auth-lead">{lead}</p>
          </header>

          {steps && steps.length > 0 && (
            <div className="gamas-auth-steps" aria-label="مراحل بازیابی">
              {steps.map((step, index) => (
                <span
                  key={step}
                  className={index === activeStep ? "gamas-auth-step is-active" : "gamas-auth-step"}
                >
                  {step}
                </span>
              ))}
            </div>
          )}

          {children}
        </div>
      </div>

      <aside className="gamas-auth-art-pane" aria-hidden="true">
        <div className="gamas-auth-art-frame">
          <img
            src={authArtPanel}
            alt=""
            width={864}
            height={1152}
            loading="eager"
            decoding="async"
            className="gamas-auth-art-img"
          />
        </div>
      </aside>
    </div>
  );
}

function Field({
  id,
  label,
  type,
  value,
  placeholder,
  onChange,
  autoComplete,
  required = true,
}: {
  id: string;
  label: string;
  type: string;
  value: string;
  placeholder?: string;
  onChange: (value: string) => void;
  autoComplete?: string;
  required?: boolean;
}) {
  const isLtr = type === "email" || autoComplete === "one-time-code";
  return (
    <div className="gamas-auth-field">
      <label htmlFor={id} className="gamas-auth-label">
        {label}
      </label>
      <input
        id={id}
        type={type}
        dir={isLtr ? "ltr" : undefined}
        placeholder={placeholder}
        className={isLtr ? "gamas-auth-input is-ltr" : "gamas-auth-input"}
        value={value}
        autoComplete={autoComplete}
        required={required}
        onChange={(event) => onChange(event.target.value)}
      />
    </div>
  );
}

export function LoginPage() {
  const { login, status, expired } = useAuth();
  const { from, expired: cameExpired } = useLoginTarget();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const showExpired = cameExpired || expired;

  if (status === "authenticated") return <Navigate to={from} replace />;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
      navigate(from, { replace: true });
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell
      title="ورود به گاماس"
      lead="وارد فضای کار مطالعهٔ گاماس شوید و به جزوه‌ها، مرورها و کتابخانهٔ خود دسترسی داشته باشید."
    >
      {showExpired && (
        <p className="gamas-auth-note" role="status">
          نشست شما به پایان رسیده است؛ برای ادامه دوباره وارد شوید.
        </p>
      )}
      {error && (
        <p className="gamas-auth-error" role="alert">
          {error}
        </p>
      )}
      <form onSubmit={submit} className="gamas-auth-form" noValidate>
        <Field
          id="login-email"
          label="ایمیل"
          type="email"
          placeholder="you@example.com"
          value={email}
          onChange={setEmail}
          autoComplete="email"
        />
        <Field
          id="login-password"
          label="گذرواژه"
          type="password"
          placeholder="گذرواژهٔ حساب خود را وارد کنید"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
        />
        <div className="gamas-auth-forgot-row">
          <Link to="/recovery" className="gamas-auth-subtle-link">
            گذرواژه را فراموش کرده‌اید؟
          </Link>
        </div>
        <Magnetic strength={0.22} disabled={busy} className="w-full"><button className="gamas-auth-submit" type="submit" disabled={busy}>
          {busy ? "در حال ورود…" : "ورود به حساب"}
        </button></Magnetic>
      </form>
      <p className="gamas-auth-switch">
        هنوز حساب کاربری ندارید؟{" "}
        <Link to="/register" className="gamas-auth-accent-link">
          ایجاد حساب
        </Link>
      </p>
    </AuthShell>
  );
}

export function RegisterPage() {
  const { register, status } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const referralCode = (searchParams.get("ref") || "").trim().slice(0, 64);
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (status === "authenticated") return <Navigate to="/app" replace />;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    if (password !== confirm) {
      setError("گذرواژه‌ها یکسان نیستند.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await register({
        email,
        password,
        display_name: displayName || undefined,
        referral_code: referralCode || undefined,
      });
      navigate("/app", { replace: true });
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell
      title="ایجاد حساب گاماس"
      lead="حساب رایگان خود را بسازید و فایل‌ها و صدای کلاس را به جزوهٔ منبع‌دار تبدیل کنید."
    >
      {error && (
        <p className="gamas-auth-error" role="alert">
          {error}
        </p>
      )}
      <form onSubmit={submit} className="gamas-auth-form" noValidate>
        <Field
          id="register-email"
          label="ایمیل"
          type="email"
          placeholder="you@example.com"
          value={email}
          onChange={setEmail}
          autoComplete="email"
        />
        <Field
          id="register-name"
          label="نام نمایشی (اختیاری)"
          type="text"
          placeholder="مثلاً علی رضایی"
          value={displayName}
          onChange={setDisplayName}
          autoComplete="name"
          required={false}
        />
        <Field
          id="register-password"
          label="گذرواژه (حداقل ۸ نویسه)"
          type="password"
          placeholder="یک گذرواژهٔ امن انتخاب کنید"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
        />
        <Field
          id="register-confirm"
          label="تکرار گذرواژه"
          type="password"
          placeholder="گذرواژه را دوباره وارد کنید"
          value={confirm}
          onChange={setConfirm}
          autoComplete="new-password"
        />
        <Magnetic strength={0.22} disabled={busy} className="w-full"><button className="gamas-auth-submit" type="submit" disabled={busy}>
          {busy ? "در حال ایجاد حساب…" : "ایجاد حساب"}
        </button></Magnetic>
      </form>
      <p className="gamas-auth-switch">
        قبلاً ثبت‌نام کرده‌اید؟{" "}
        <Link to="/login" className="gamas-auth-accent-link">
          ورود
        </Link>
      </p>
    </AuthShell>
  );
}

type RecoveryStep = "email" | "code" | "password" | "done";

export function RecoveryPage() {
  const { requestRecovery, verifyRecovery, resetPassword, status } = useAuth();
  const navigate = useNavigate();
  const [step, setStep] = useState<RecoveryStep>("email");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [resetToken, setResetToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const resend = useCountdown(RESEND_COOLDOWN_SECONDS);

  if (status === "authenticated") return <Navigate to="/app" replace />;

  const askCode = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const sent = await sendCode();
    if (sent) setStep("code");
  };

  const sendCode = async (): Promise<boolean> => {
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      await requestRecovery(email);
      resend.restart();
      setNote("اگر این ایمیل حساب داشته باشد، کد بازیابی برای آن ارسال شده است.");
      return true;
    } catch (err) {
      setError(describeError(err));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const confirmCode = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const token = await verifyRecovery(email, code);
      setResetToken(token);
      setStep("password");
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  const choosePassword = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await resetPassword(resetToken, password);
      setStep("done");
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthShell
      steps={["۱ · ایمیل", "۲ · کد تأیید", "۳ · گذرواژهٔ جدید"]}
      activeStep={step === "email" ? 0 : step === "code" ? 1 : 2}
      title="بازیابی حساب"
      lead="ایمیل حساب خود را وارد کنید تا کد یک‌بارمصرف بازیابی برایتان ارسال شود."
    >
      {note && (
        <p className="gamas-auth-note" role="status">
          {note}
        </p>
      )}
      {error && (
        <p className="gamas-auth-error" role="alert">
          {error}
        </p>
      )}
      {step === "email" && (
        <form onSubmit={askCode} className="gamas-auth-form" noValidate>
          <Field
            id="recovery-email"
            label="ایمیل"
            type="email"
            placeholder="you@example.com"
            value={email}
            onChange={setEmail}
            autoComplete="email"
          />
          <Magnetic strength={0.22} disabled={busy} className="w-full"><button className="gamas-auth-submit" type="submit" disabled={busy}>
            {busy ? "در حال ارسال…" : "ارسال کد بازیابی"}
          </button></Magnetic>
        </form>
      )}
      {step === "code" && (
        <form onSubmit={confirmCode} className="gamas-auth-form" noValidate>
          <Field
            id="recovery-code"
            label="کد یک‌بارمصرف"
            type="text"
            placeholder="123456"
            value={code}
            onChange={setCode}
            autoComplete="one-time-code"
          />
          <p className="gamas-auth-hint" role="note">
            کد تا {toFa(CODE_TTL_MINUTES)} دقیقه پس از ارسال معتبر است.
          </p>
          <Magnetic strength={0.22} disabled={busy} className="w-full"><button className="gamas-auth-submit" type="submit" disabled={busy}>
            {busy ? "در حال بررسی…" : "تأیید کد"}
          </button></Magnetic>
          <div className="gamas-auth-secondary-row">
            <button
              className="gamas-auth-secondary-btn"
              type="button"
              disabled={busy || resend.remaining > 0}
              onClick={() => {
                void sendCode();
              }}
            >
              {resend.remaining > 0
                ? `ارسال دوبارهٔ کد (${toFa(resend.remaining)} ثانیه)`
                : "ارسال دوبارهٔ کد"}
            </button>
            <button
              className="gamas-auth-secondary-btn"
              type="button"
              disabled={busy}
              onClick={() => {
                setStep("email");
                setNote(null);
                setError(null);
              }}
            >
              تغییر ایمیل
            </button>
          </div>
        </form>
      )}
      {step === "password" && (
        <form onSubmit={choosePassword} className="gamas-auth-form" noValidate>
          <Field
            id="recovery-password"
            label="گذرواژهٔ جدید (حداقل ۸ نویسه)"
            type="password"
            placeholder="گذرواژهٔ جدید خود را وارد کنید"
            value={password}
            onChange={setPassword}
            autoComplete="new-password"
          />
          <Magnetic strength={0.22} disabled={busy} className="w-full"><button className="gamas-auth-submit" type="submit" disabled={busy}>
            {busy ? "در حال ذخیره…" : "ثبت گذرواژهٔ جدید"}
          </button></Magnetic>
        </form>
      )}
      {step === "done" && (
        <div className="gamas-auth-form">
          <p className="gamas-auth-note" role="status">
            گذرواژهٔ شما تغییر کرد و همهٔ نشست‌های قبلی بسته شدند.
          </p>
          <Magnetic strength={0.22} disabled={busy} className="w-full"><button
            className="gamas-auth-submit"
            type="button"
            onClick={() => navigate("/login", { replace: true })}
          >
            رفتن به صفحهٔ ورود
          </button></Magnetic>
        </div>
      )}
      <p className="gamas-auth-switch">
        گذرواژه را به یاد آوردید؟{" "}
        <Link to="/login" className="gamas-auth-accent-link">
          ورود
        </Link>
      </p>
    </AuthShell>
  );
}
