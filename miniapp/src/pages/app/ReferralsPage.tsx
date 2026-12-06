import { useState } from "react";
import { api } from "../../services/api";
import { formatNumber, toFa } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import { copyText, shareLink } from "../../lib/share";
import { Banner, Button, Group, Row, ScreenHeader, SectionTitle } from "../../ui/primitives";
import { ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

/**
 * Referral information. The stable code and its documented link format come
 * from the API; sharing happens through the browser (Web Share API / web
 * clipboard), never through a messenger client's own sheet.
 */
export function ReferralsPage() {
  const me = useAsync(api.getMe, []);
  const refs = useAsync(api.getReferrals, []);
  const [feedback, setFeedback] = useState<string | null>(null);

  const code = refs.data?.referral_code ?? "";
  const botUsername = (me.data?.bot_username || "").replace(/^@/, "");
  // The contract's documented link format for the stable code.
  const inviteLink =
    code && botUsername ? `https://t.me/${botUsername}?start=ref_${code}` : "";

  const flash = (message: string) => {
    setFeedback(message);
    setTimeout(() => setFeedback(null), 2200);
  };

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="دعوت دوستان"
        subtitle="با دعوت دوستان، امتیاز پاداش بگیرید"
      />

      {refs.loading && !refs.data && <ListSkeleton rows={2} />}
      {refs.error && !refs.data && (
        <ErrorState message={refs.error} onRetry={refs.reload} />
      )}

      {refs.data && (
        <>
          <Banner>
            <p className="text-xs text-paper/70">دوستان دعوت‌شده</p>
            <p className="nums mt-1.5 text-[30px] font-semibold leading-none text-paper">
              {toFa(refs.data.invited_count)}
            </p>
            <p className="mt-2 text-[11px] leading-5 text-paper/70">
              کد دعوت شما ثابت است و به شناسهٔ حساب گره نمی‌خورد.
            </p>
          </Banner>

          {feedback && <InlineNote>{feedback}</InlineNote>}

          <section className="space-y-2.5">
            <SectionTitle title="کد دعوت شما" />
            <Group>
              <Row
                icon="copy"
                title={
                  <span className="nums text-base tracking-[0.25em]" dir="ltr">
                    {code}
                  </span>
                }
                meta="برای ثبت امتیاز دعوت، دوستان شما باید این کد را استفاده کنند."
                trailing={
                  <Button
                    variant="ghost"
                    icon="copy"
                    onClick={async () => {
                      const done = await copyText(code);
                      flash(done ? "کد دعوت کپی شد." : "کپی انجام نشد؛ دوباره تلاش کنید.");
                    }}
                  >
                    کپی کد
                  </Button>
                }
              />
            </Group>
            {inviteLink && (
              <div className="space-y-2">
                <Group>
                  <Row
                    icon="send"
                    title="پیوند دعوت"
                    meta={inviteLink}
                    trailing={
                      <Button
                        variant="ghost"
                        icon="share"
                        onClick={async () => {
                          const outcome = await shareLink(
                            inviteLink,
                            "به گاماس بپیوند؛ فضایی برای یادگیری عمیق‌تر.",
                          );
                          if (outcome === "shared") flash("پیوند دعوت ارسال شد.");
                          else if (outcome === "copied") flash("پیوند دعوت کپی شد.");
                          else flash("اشتراک‌گذاری انجام نشد.");
                        }}
                      >
                        اشتراک‌گذاری
                      </Button>
                    }
                  />
                </Group>
                <p className="px-1 text-[10px] leading-5 text-faint">
                  اشتراک‌گذاری از طریق مرورگر شما انجام می‌شود.
                </p>
              </div>
            )}
          </section>

          <p className="pt-1 text-center text-[10px] leading-5 text-faint">
            تعداد دعوت‌ها و کد دعوت از سرور گاماس خوانده می‌شود؛{" "}
            <span className="nums">{formatNumber(refs.data.invited_count)}</span> دعوت ثبت
            شده است.
          </p>
        </>
      )}
    </div>
  );
}
