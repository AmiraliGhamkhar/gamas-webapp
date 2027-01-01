import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../services/api";
import { useAuth } from "../../auth/AuthContext";
import { toFa } from "../../lib/format";
import { useCountdown } from "../../lib/useCountdown";
import { describeError, useAsync } from "../../lib/useAsync";

/** Mirrors the backend's OTP_RESEND_COOLDOWN_SECONDS and OTP_TTL_SECONDS. */
const RESEND_COOLDOWN_SECONDS = 60;
import { copyText } from "../../lib/share";
import {
  Button,
  Chip,
  Group,
  Row,
  ScreenHeader,
  SectionTitle,
} from "../../ui/primitives";
import { AvatarRowSkeleton, ErrorState, InlineNote } from "../../ui/states";

/**
 * Profile: identity, email verification (OTP), password change and session
 * controls. Identity values come from the session payload and `/api/v1/me`;
 * the client never edits anything the server did not confirm.
 */
export function ProfilePage() {
  const me = useAsync(api.getMe, []);
  const { user, refresh, logout, changePassword, verifyEmail, resendVerification } = useAuth();
  const navigate = useNavigate();

  const [code, setCode] = useState("");
  const [verifyBusy, setVerifyBusy] = useState(false);
  const [verifyNote, setVerifyNote] = useState<string | null>(null);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [pwBusy, setPwBusy] = useState(false);
  const [pwNote, setPwNote] = useState<string | null>(null);
  const [pwError, setPwError] = useState<string | null>(null);
  const [logoutBusy, setLogoutBusy] = useState(false);
  const [logoutError, setLogoutError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const resendCooldown = useCountdown(RESEND_COOLDOWN_SECONDS);

  const submitVerification = async (event: FormEvent) => {
    event.preventDefault();
    if (verifyBusy || !user) return;
    setVerifyBusy(true);
    setVerifyError(null);
    setVerifyNote(null);
    try {
      await verifyEmail(user.email, code.trim());
      setVerifyNote("ایمیل شما تأیید شد.");
      setCode("");
      await refresh();
    } catch (err) {
      setVerifyError(describeError(err));
    } finally {
      setVerifyBusy(false);
    }
  };

  const resend = async () => {
    if (verifyBusy || resendCooldown.remaining > 0 || !user) return;
    setVerifyBusy(true);
    setVerifyError(null);
    setVerifyNote(null);
    try {
      await resendVerification(user.email);
      resendCooldown.restart();
      setVerifyNote("اگر سرویس ارسال فعال باشد، کد تأیید جدیدی ارسال شده است.");
    } catch (err) {
      setVerifyError(describeError(err));
    } finally {
      setVerifyBusy(false);
    }
  };

  const submitPassword = async (event: FormEvent) => {
    event.preventDefault();
    if (pwBusy) return;
    if (next !== confirm) {
      setPwError("گذرواژه‌های جدید یکسان نیستند.");
      return;
    }
    setPwBusy(true);
    setPwError(null);
    setPwNote(null);
    try {
      await changePassword(current, next);
      setPwNote("گذرواژه تغییر کرد؛ نشست‌های دیگر شما بسته شدند.");
      setCurrent("");
      setNext("");
      setConfirm("");
    } catch (err) {
      setPwError(describeError(err));
    } finally {
      setPwBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <ScreenHeader title="پروفایل" subtitle="حساب، امنیت و نشست‌های شما" />

      {/* The identity itself comes from the session, so the page still renders
          when this secondary account read fails — but the failure is visible
          and retryable instead of silently hiding the banned flag. */}
      {me.loading && !me.data && <AvatarRowSkeleton />}
      {me.error && !me.data && (
        <ErrorState compact message={me.error} onRetry={me.reload} />
      )}

      <div className="flex items-center gap-3.5 border-b border-line2 pb-4">
        <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-full bg-brandSoft text-lg font-semibold text-brand">
          {(user?.display_name || "گ").trim().slice(0, 1)}
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <p className="truncate text-[15px] font-semibold text-text">
              {user?.display_name || "کاربر گاماس"}
            </p>
            {user?.admin && <Chip tone="brand">مدیر</Chip>}
          </div>
          <p className="truncate text-xs text-muted" dir="ltr">
            {user?.email}
          </p>
          <button
            type="button"
            onClick={async () => {
              const done = await copyText(String(user?.user_id ?? ""));
              setCopied(done);
              setTimeout(() => setCopied(false), 1800);
            }}
            className="pressable mt-1 inline-flex items-center gap-1 text-[13px] text-faint"
            aria-label="کپی شناسهٔ کاربری"
          >
            <span className="nums" dir="ltr">
              {toFa(user?.user_id ?? 0)}
            </span>
            <span className="text-faint">{copied ? "کپی شد" : "شناسه"}</span>
          </button>
        </div>
      </div>

      <Group title="اطلاعات حساب">
        <Row icon="account" title="ایمیل" meta={user?.email ?? "—"} />
        <Row
          icon="clock"
          title="وضعیت تأیید ایمیل"
          meta={
            user?.email_verified
              ? "ایمیل شما تأیید شده است."
              : "ایمیل شما هنوز تأیید نشده است."
          }
          trailing={
            <Chip tone={user?.email_verified ? "ok" : "neutral"}>
              {user?.email_verified ? "تأییدشده" : "تأییدنشده"}
            </Chip>
          }
        />
        {me.data && (
          <Row
            icon="lock"
            title="وضعیت حساب"
            meta={me.data.banned ? "این حساب محدود شده است." : "حساب فعال است."}
            trailing={
              <Chip tone={me.data.banned ? "bad" : "ok"}>{me.data.banned ? "محدود" : "فعال"}</Chip>
            }
          />
        )}
      </Group>

      {!user?.email_verified && (
        <section className="space-y-2.5">
          <SectionTitle
            title="تأیید ایمیل"
            hint="کد یک‌بارمصرف ارسال‌شده به ایمیل خود را وارد کنید؛ کد تا ۱۰ دقیقه معتبر است."
          />
          {verifyNote && <InlineNote>{verifyNote}</InlineNote>}
          {verifyError && <InlineNote>{verifyError}</InlineNote>}
          <form onSubmit={submitVerification} className="flex flex-wrap items-center gap-2">
            <input
              value={code}
              onChange={(event) => setCode(event.target.value)}
              placeholder="کد تأیید"
              inputMode="numeric"
              aria-label="کد تأیید ایمیل"
              className="min-h-[44px] min-w-[140px] flex-1 rounded-field border border-line bg-surface2 px-3 text-base text-text placeholder:text-faint focus:border-brand/50 focus:outline-none"
            />
            <Button type="submit" disabled={verifyBusy || !code.trim()}>
              {verifyBusy ? "در حال بررسی…" : "تأیید"}
            </Button>
            <Button
              type="button"
              variant="ghost"
              disabled={verifyBusy || resendCooldown.remaining > 0}
              onClick={() => void resend()}
            >
              {resendCooldown.remaining > 0
                ? `ارسال دوبارهٔ کد (${toFa(resendCooldown.remaining)} ثانیه)`
                : "ارسال دوبارهٔ کد"}
            </Button>
          </form>
        </section>
      )}

      <section className="space-y-2.5">
        <SectionTitle
          title="تغییر گذرواژه"
          hint="پس از تغییر، نشست‌های دیگر شما بسته می‌شوند."
        />
        {pwNote && <InlineNote>{pwNote}</InlineNote>}
        {pwError && <InlineNote>{pwError}</InlineNote>}
        <form onSubmit={submitPassword} className="space-y-2">
          <input
            type="password"
            value={current}
            onChange={(event) => setCurrent(event.target.value)}
            placeholder="گذرواژهٔ فعلی"
            autoComplete="current-password"
            aria-label="گذرواژهٔ فعلی"
            className="min-h-[44px] w-full rounded-field border border-line bg-surface2 px-3 text-base text-text placeholder:text-faint focus:border-brand/50 focus:outline-none"
          />
          <div className="flex flex-wrap gap-2">
            <input
              type="password"
              value={next}
              onChange={(event) => setNext(event.target.value)}
              placeholder="گذرواژهٔ جدید (حداقل ۸ نویسه)"
              autoComplete="new-password"
              aria-label="گذرواژهٔ جدید"
              className="min-h-[44px] min-w-[180px] flex-1 rounded-field border border-line bg-surface2 px-3 text-base text-text placeholder:text-faint focus:border-brand/50 focus:outline-none"
            />
            <input
              type="password"
              value={confirm}
              onChange={(event) => setConfirm(event.target.value)}
              placeholder="تکرار گذرواژهٔ جدید"
              autoComplete="new-password"
              aria-label="تکرار گذرواژهٔ جدید"
              className="min-h-[44px] min-w-[180px] flex-1 rounded-field border border-line bg-surface2 px-3 text-base text-text placeholder:text-faint focus:border-brand/50 focus:outline-none"
            />
          </div>
          <Button type="submit" disabled={pwBusy || !current || !next}>
            {pwBusy ? "در حال ذخیره…" : "ثبت گذرواژهٔ جدید"}
          </Button>
        </form>
      </section>

      <Group title="نشست">
        <Row
          icon="lock"
          title="خروج از حساب"
          meta="نشست فعلی شما بسته می‌شود."
          trailing={
            <Button
              variant="danger"
              disabled={logoutBusy}
              onClick={async () => {
                setLogoutError(null);
                setLogoutBusy(true);
                try {
                  await logout();
                  navigate("/", { replace: true });
                } catch (error) {
                  setLogoutError(describeError(error));
                } finally {
                  setLogoutBusy(false);
                }
              }}
            >
              {logoutBusy ? "در حال خروج…" : "خروج"}
            </Button>
          }
        />
      </Group>
      {logoutError && <p className="text-sm text-bad" role="alert">{logoutError}</p>}

      <p className="pt-1 text-center text-[13px] leading-5 text-faint">
        نشست شما با کوکی امن HttpOnly نگه‌داری می‌شود و هیچ توکنی در حافظهٔ مرورگر ذخیره
        نمی‌شود.
      </p>
    </div>
  );
}
