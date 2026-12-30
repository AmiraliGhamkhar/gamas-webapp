import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../../auth/AuthContext";
import { toFa } from "../../lib/format";
import { useCountdown } from "../../lib/useCountdown";
import { describeError } from "../../lib/useAsync";
import { InteractiveStudyCanvas } from "../../ui/InteractiveStudyCanvas";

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

/** Shared shell for the three identity screens (Stitch identity register). */
function AuthShell({
  steps,
  activeStep,
  title,
  lead,
  children,
}: {
  steps: string[];
  activeStep: number;
  title: string;
  lead: string;
  children: React.ReactNode;
}) {
  return (
    <div className="site-container auth-wrap">
      <InteractiveStudyCanvas />
      <div className="auth-layout">
        <aside className="auth-aside" aria-label="دربارهٔ گاماس">
          <span className="auth-eyebrow">فضای کار مطالعهٔ فارسی</span>
          <h2>درس را از فایل و صدا به جزوهٔ منبع‌دار تبدیل کنید</h2>
          <ul className="auth-highlights">
            <li>مرور و پرسش‌سازی متصل به صفحهٔ منبع</li>
            <li>رونویسی محلی کلاس بدون خروج صدا از دستگاه</li>
            <li>اعتبار بدون انقضا و مدیریت سادهٔ کتابخانه</li>
          </ul>
        </aside>
        <div className="auth-form-col">
          <div className="auth-steps" dir="rtl">
            {steps.map((step, index) => (
              <span key={step} className={index === activeStep ? "active" : ""}>
                {step}
              </span>
            ))}
          </div>
          <div className="glass-3d auth-card">
            <h1>{title}</h1>
            <p className="auth-lead">{lead}</p>
            {children}
          </div>
        </div>
      </div>
    </div>
  );
}

function Field({
  id,
  label,
  type,
  value,
  onChange,
  autoComplete,
  required = true,
}: {
  id: string;
  label: string;
  type: string;
  value: string;
  onChange: (value: string) => void;
  autoComplete?: string;
  required?: boolean;
}) {
  return (
    <div className="auth-field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type={type}
        dir={type === "email" || autoComplete === "one-time-code" ? "ltr" : undefined}
        className={type === "email" || autoComplete === "one-time-code" ? "text-end" : undefined}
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
      steps={["ورود", "حساب کاربری"]}
      activeStep={0}
      title="ورود به گاماس"
      lead="با ایمیل و گذرواژهٔ حساب خود وارد شوید"
    >
      {showExpired && (
        <p className="auth-note" role="status">
          نشست شما به پایان رسیده است؛ برای ادامه دوباره وارد شوید.
        </p>
      )}
      {error && (
        <p className="auth-error" role="alert">
          {error}
        </p>
      )}
      <form onSubmit={submit} className="auth-actions" noValidate>
        <Field
          id="login-email"
          label="ایمیل"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="email"
        />
        <Field
          id="login-password"
          label="گذرواژه"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
        />
        <button className="site-button" type="submit" disabled={busy}>
          {busy ? "در حال ورود…" : "ورود"}
        </button>
      </form>
      <p className="auth-alt">
        حساب ندارید؟ <Link to="/register">ایجاد حساب</Link>
        <br />
        گذرواژه را فراموش کرده‌اید؟ <Link to="/recovery">بازیابی گذرواژه</Link>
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
      steps={["ایجاد حساب", "حساب کاربری"]}
      activeStep={0}
      title="ایجاد حساب گاماس"
      lead="برای ساختن حساب، ایمیل و گذرواژه‌ای امن انتخاب کنید"
    >
      {error && (
        <p className="auth-error" role="alert">
          {error}
        </p>
      )}
      <form onSubmit={submit} className="auth-actions" noValidate>
        <Field
          id="register-email"
          label="ایمیل"
          type="email"
          value={email}
          onChange={setEmail}
          autoComplete="email"
        />
        <Field
          id="register-name"
          label="نام نمایشی (اختیاری)"
          type="text"
          value={displayName}
          onChange={setDisplayName}
          autoComplete="name"
          required={false}
        />
        <Field
          id="register-password"
          label="گذرواژه (حداقل ۸ نویسه)"
          type="password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
        />
        <Field
          id="register-confirm"
          label="تکرار گذرواژه"
          type="password"
          value={confirm}
          onChange={setConfirm}
          autoComplete="new-password"
        />
        <button className="site-button" type="submit" disabled={busy}>
          {busy ? "در حال ایجاد حساب…" : "ایجاد حساب"}
        </button>
      </form>
      <p className="auth-alt">
        قبلاً ثبت‌نام کرده‌اید؟ <Link to="/login">ورود</Link>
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
      lead="ایمیل حساب خود را وارد کنید تا کد یک‌بارمصرف برایتان ارسال شود"
    >
      {note && (
        <p className="auth-note" role="status">
          {note}
        </p>
      )}
      {error && (
        <p className="auth-error" role="alert">
          {error}
        </p>
      )}
      {step === "email" && (
        <form onSubmit={askCode} className="auth-actions" noValidate>
          <Field
            id="recovery-email"
            label="ایمیل"
            type="email"
            value={email}
            onChange={setEmail}
            autoComplete="email"
          />
          <button className="site-button" type="submit" disabled={busy}>
            {busy ? "در حال ارسال…" : "ارسال کد بازیابی"}
          </button>
        </form>
      )}
      {step === "code" && (
        <form onSubmit={confirmCode} className="auth-actions" noValidate>
          <Field
            id="recovery-code"
            label="کد یک‌بارمصرف"
            type="text"
            value={code}
            onChange={setCode}
            autoComplete="one-time-code"
          />
          <p className="auth-lead" role="note">
            کد تا {toFa(CODE_TTL_MINUTES)} دقیقه پس از ارسال معتبر است.
          </p>
          <button className="site-button" type="submit" disabled={busy}>
            {busy ? "در حال بررسی…" : "تأیید کد"}
          </button>
          <button
            className="site-button secondary"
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
            className="site-button secondary"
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
        </form>
      )}
      {step === "password" && (
        <form onSubmit={choosePassword} className="auth-actions" noValidate>
          <Field
            id="recovery-password"
            label="گذرواژهٔ جدید (حداقل ۸ نویسه)"
            type="password"
            value={password}
            onChange={setPassword}
            autoComplete="new-password"
          />
          <button className="site-button" type="submit" disabled={busy}>
            {busy ? "در حال ذخیره…" : "ثبت گذرواژهٔ جدید"}
          </button>
        </form>
      )}
      {step === "done" && (
        <div className="auth-actions">
          <p className="auth-note" role="status">
            گذرواژهٔ شما تغییر کرد و همهٔ نشست‌های قبلی بسته شدند.
          </p>
          <button
            className="site-button"
            type="button"
            onClick={() => navigate("/login", { replace: true })}
          >
            رفتن به صفحهٔ ورود
          </button>
        </div>
      )}
      <p className="auth-alt">
        به یاد آوردید؟ <Link to="/login">ورود</Link>
      </p>
    </AuthShell>
  );
}
