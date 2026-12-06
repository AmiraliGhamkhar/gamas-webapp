/**
 * Booklet settings for a finished transcript.
 *
 * Cloud generation is a durable backend job. The backend now exposes
 * `POST /api/v1/jobs` (server-priced, atomically reserved; see
 * `API_CONTRACT.md` § Booklet jobs), but this panel is not wired to it yet and
 * there is no artifact download route for a web job. So it collects settings
 * and states the truth: the local transcript is saved, and generation has not
 * been requested. It never claims a job was created and never uploads media.
 */

import { useState } from "react";
import { api } from "../../services/api";
import { useAsync } from "../../lib/useAsync";
import { toFa, formatCredit } from "../../lib/format";
import { Button, Card, SectionTitle, Segmented } from "../../ui/primitives";

type Format = "pdf" | "docx" | "html";

export function BookletPanel({
  durationSec,
  wordCount,
  disabled,
}: {
  durationSec: number;
  wordCount: number;
  disabled: boolean;
}) {
  const [format, setFormat] = useState<Format>("pdf");
  const [quiz, setQuiz] = useState(true);
  const credits = useAsync(() => api.getMe(), []);
  const available = credits.data?.credit_seconds ?? null;
  const requiredMinutes = Math.max(1, Math.ceil(durationSec / 60));
  const availableMinutes = available === null ? null : Math.floor(available / 60);

  return (
    <Card className="space-y-3">
      <SectionTitle
        title="تولید کتابچه از رونوشت"
        hint="فقط متن رونوشت و این تنظیمات قابل ارسال هستند؛ فایل صوتی یا ویدیو هرگز ارسال نمی‌شود."
      />
      <div className="flex flex-wrap items-center gap-2 px-1">
        <Segmented<Format>
          ariaLabel="قالب کتابچه"
          value={format}
          onChange={setFormat}
          options={[
            { value: "pdf", label: "PDF" },
            { value: "docx", label: "DOCX" },
            { value: "html", label: "HTML" },
          ]}
        />
        <Button
          variant={quiz ? "primary" : "secondary"}
          icon={quiz ? "check" : "cards"}
          onClick={() => setQuiz((value) => !value)}
        >
          تولید خودکار آزمون مرور (۱۲ پرسش)
        </Button>
      </div>

      <div className="grid grid-cols-2 gap-3 px-1 text-[11px] text-faint">
        <div>
          اعتبار مورد نیاز:{" "}
          <span className="nums text-text">{toFa(requiredMinutes)} دقیقه</span>
        </div>
        <div>
          اعتبار موجود:{" "}
          <span className="nums text-text">
            {availableMinutes === null ? "—" : `${toFa(availableMinutes)} دقیقه`}
          </span>
          {credits.loading && " · در حال خواندن…"}
        </div>
        <div className="col-span-2">
          واژه‌ها: <span className="nums text-text">{toFa(wordCount)}</span>
          {available !== null && (
            <span className="mr-2 nums">({formatCredit(available)})</span>
          )}
        </div>
      </div>

      <div className="rounded-field border border-line bg-bg p-3 text-[11px] leading-5 text-faint">
        تولید کتابچهٔ ابری به اینترنت نیاز دارد. نقطهٔ ثبت کار در سرور آماده است
        (<span className="nums" dir="ltr">POST /api/v1/jobs</span>، مستند در{" "}
        <span className="nums" dir="ltr">API_CONTRACT.md</span> § Booklet jobs)، اما این صفحه هنوز به
        آن وصل نشده و درخواستی ثبت نمی‌شود. رونوشت به‌صورت محلی ذخیره می‌ماند و می‌توانید آن را کپی یا
        دریافت کنید.
      </div>

      <div className="px-1">
        <Button variant="primary" icon="spark" disabled>
          تولید کتابچهٔ ابری (در دسترس نیست)
        </Button>
      </div>
      {disabled && (
        <p className="px-1 text-[11px] text-faint">
          برای مشاهدهٔ تنظیمات، ابتدا یک رونوشت محلی تکمیل کنید.
        </p>
      )}
    </Card>
  );
}
