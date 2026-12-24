import type { AdminProviders } from "../../services/contracts";
import { toFa } from "../../lib/format";
import { Chip, SectionTitle } from "../../ui/primitives";

const ASR_PROBLEM_LABELS: Record<string, string> = {
  missing_credentials: "کلید تنظیم نشده",
  external_transfer_disabled: "ارسال خارجی خاموش",
  model_does_not_support_fa: "مدل از فارسی پشتیبانی نمی‌کند",
};

const ASR_LABELS: Record<string, string> = {
  tinyasr: "TinyASR (محلی)",
  deepgram: "Deepgram",
  speechmatics: "Speechmatics",
};

function modeLabel(mode: "explicit" | "policy"): string {
  return mode === "explicit" ? "انتخاب صریح" : "سیاست پیش‌فرض";
}

/**
 * Which booklet-generation (LLM) and speech-to-text (ASR) providers the server
 * will attempt, in order. The payload is credential-free by contract: slugs,
 * models, hostnames and booleans only.
 */
export function ProviderStatusSection({ providers }: { providers: AdminProviders }) {
  const { llm, asr } = providers;
  const llmRows = [...llm.providers].sort(
    (a, b) => (a.position ?? 99) - (b.position ?? 99),
  );
  const asrRows = [...asr.providers].sort(
    (a, b) => (a.position ?? 99) - (b.position ?? 99),
  );
  return (
    <section className="grid gap-4 sm:grid-cols-2" aria-label="ارائه‌دهندگان">
      <div className="rounded-card border border-line bg-surface p-4 space-y-3">
        <SectionTitle title="تولید جزوه (LLM)" hint={modeLabel(llm.mode)} />
        <ul className="space-y-2">
          {llmRows.map((row) => (
            <li
              key={row.slug}
              className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-muted"
            >
              <span className="flex items-center gap-2">
                {row.position !== null && (
                  <span className="nums text-faint">{toFa(row.position)}.</span>
                )}
                <span dir="ltr">{row.label}</span>
                {row.model && (
                  <span dir="ltr" className="text-[11px] text-faint">
                    {row.model}
                    {row.host ? ` @ ${row.host}` : ""}
                  </span>
                )}
              </span>
              <Chip tone={row.configured ? "ok" : row.selected ? "bad" : "neutral"} dot>
                {row.configured ? "فعال" : row.selected ? "پیکربندی ناقص" : "غیرفعال"}
              </Chip>
            </li>
          ))}
        </ul>
        {llm.problems.length > 0 && (
          <ul className="space-y-1 text-[11px] text-bad" dir="ltr">
            {llm.problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        )}
      </div>
      <div className="rounded-card border border-line bg-surface p-4 space-y-3">
        <SectionTitle
          title="تبدیل گفتار به متن (ASR)"
          hint={`${modeLabel(asr.mode)} · ارسال خارجی ${asr.external_transfer_allowed ? "مجاز" : "خاموش"}`}
        />
        <ul className="space-y-2">
          {asrRows.map((row) => (
            <li key={row.name} className="space-y-1 text-[12px] text-muted">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-2">
                  {row.position !== null && (
                    <span className="nums text-faint">{toFa(row.position)}.</span>
                  )}
                  <span>{ASR_LABELS[row.name] ?? row.name}</span>
                  <span dir="ltr" className="text-[11px] text-faint">{row.model}</span>
                </span>
                <Chip
                  tone={
                    !row.selected
                      ? "neutral"
                      : row.problems.length > 0 || row.health?.healthy === false
                        ? "bad"
                        : "ok"
                  }
                  dot
                >
                  {!row.selected
                    ? "غیرفعال"
                    : row.health?.healthy === false
                      ? "ناسالم"
                      : row.problems.length > 0
                        ? "پیکربندی ناقص"
                        : "فعال"}
                </Chip>
              </div>
              {row.selected && row.problems.length > 0 && (
                <p className="text-[11px] text-bad">
                  {row.problems.map((p) => ASR_PROBLEM_LABELS[p] ?? p).join(" · ")}
                </p>
              )}
              {row.health && row.health.consecutive_failures > 0 && (
                <p className="text-[11px] text-faint">
                  خطای پیاپی: {toFa(row.health.consecutive_failures)}
                  {row.health.last_error_code ? (
                    <span dir="ltr"> ({row.health.last_error_code})</span>
                  ) : null}
                </p>
              )}
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}
