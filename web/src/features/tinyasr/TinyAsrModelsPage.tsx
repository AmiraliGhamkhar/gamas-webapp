/**
 * Local TinyASR model manager.
 *
 * One-time download, resumable progress, integrity verification, version
 * display and deletion; all against the browser's own storage. Nothing here
 * contacts the backend.
 */

import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useTinyAsr } from "../../tinyasr/useTinyAsr";
import { builtinManifest, TINYASR_COMMIT } from "../../tinyasr/manifest";
import { formatDate } from "../../lib/format";
import { Banner, Button, Card, Group, Row, ScreenHeader, SectionTitle } from "../../ui/primitives";
import {
  DownloadProgress,
  ModelStatusChip,
  megabytes,
  modelMetaLine,
} from "./shared";

export function TinyAsrModelsPage() {
  const tiny = useTinyAsr();
  const [confirmClear, setConfirmClear] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const backend = tiny.session?.repo.backendLabel() ?? "در حال بررسی…";
  const [persistent, setPersistent] = useState(false);
  useEffect(() => { let alive = true; void tiny.session?.repo.persisted().then(value => { if (alive) setPersistent(value); }); return () => { alive = false; }; }, [tiny.session]);
  const persisted = persistent ? "مرورگر حفظ‌سازی پایدار را تأیید کرده است؛ پاک‌سازی دستی همچنان ممکن است." : "حفظ‌سازی تضمین نشده است؛ مرورگر ممکن است کش را پاک کند.";

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="مدیریت مدل‌های محلی TinyASR"
        subtitle="مدل یک‌بار روی مرورگر ذخیره می‌شود و تا وقتی کش را پاک نکنید، دوباره دانلود نمی‌شود."
      />

      <Banner>
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-text">ذخیره‌سازی در حافظهٔ مرورگر</p>
            <p className="mt-1 text-xs leading-5 text-muted">
              پایدارترین حافظهٔ در دسترس: <span className="nums">{backend}</span>. مدل‌ها فقط در همین
              دستگاه می‌مانند و هیچ فایل صوتی به سرور ارسال نمی‌شود.
            </p>
            <p className="mt-1 text-[13px] text-faint">{persisted}</p>
            <Button onClick={() => void tiny.session?.repo.requestPersistence().then(setPersistent)}>درخواست حفظ مدل در مرورگر</Button>
            {tiny.error && <p role="alert">{tiny.error}</p>}
          </div>
        </div>
      </Banner>

      <Group title="مدل‌های قابل نصب">
        {tiny.models.map((view) => {
          const downloading = ["downloading", "verifying"].includes(view.status) && view.progress;
          const outdated = view.status === "update-available" ||
            (!!view.meta && view.meta.version !== builtinManifest().apiVersion);
          return (
            <div key={view.def.id} className="px-4 py-3.5">
              <Row
                icon="audio"
                title={view.def.name}
                meta={modelMetaLine(view)}
                trailing={<ModelStatusChip status={view.status} />}
              />
              {view.meta && (
                <p className="mt-1 px-1 text-[13px] text-faint">
                  آخرین دریافت: {formatDate(new Date(view.meta.downloadedAt).toISOString())}
                </p>
              )}
              {outdated && (
                <p className="mt-1 px-1 text-[13px] text-brand">
                  نسخهٔ جدید موجود است؛ برای به‌روزرسانی دوباره دریافت کنید.
                </p>
              )}
              {downloading && (
                <div className="px-1">
                  <DownloadProgress
                    loaded={view.progress?.loaded ?? 0}
                    total={view.progress?.total ?? view.def.asr.size}
                    onCancel={() => tiny.cancelInstall()}
                  />
                </div>
              )}
              <div className="mt-2 flex flex-wrap items-center gap-2 px-1">
                {(view.status === "error" || view.status === "not-installed" ||
                  view.status === "partial" ||
                  view.status === "corrupt" ||
                  outdated) && (
                  <Button
                    variant="primary"
                    icon="download"
                    disabled={busy === view.def.id}
                    onClick={async () => {
                      setBusy(view.def.id);
                      try {
                        await tiny.install(view.def.id);
                      } finally {
                        setBusy(null);
                      }
                    }}
                  >
                    {view.status === "partial"
                      ? "تلاش مجدد"
                      : view.status === "corrupt"
                        ? "دریافت دوباره"
                        : outdated
                          ? "به‌روزرسانی مدل"
                          : "دریافت مدل"}
                  </Button>
                )}
                {(view.status === "installed" || view.status === "ready" || view.status === "ephemeral") && (
                  <>
                    <Button
                      variant="ghost"
                      icon="check"
                      disabled={busy === view.def.id}
                      onClick={async () => {
                        setBusy(view.def.id);
                        try {
                          await tiny.verifyModel(view.def.id);
                        } finally {
                          setBusy(null);
                        }
                      }}
                    >
                      تایید سلامت
                    </Button>
                    <Button
                      variant="danger"
                      icon="trash"
                      disabled={busy === view.def.id}
                      onClick={async () => {
                        setBusy(view.def.id);
                        try {
                          await tiny.removeModel(view.def.id);
                        } finally {
                          setBusy(null);
                        }
                      }}
                    >
                      حذف
                    </Button>
                  </>
                )}
                {view.status === "corrupt" && (
                  <span className="text-[13px] text-bad">
                    خرابی یا عدم تطابق SHA-256؛ فایل ناقص حذف و دوباره دریافت می‌شود.
                  </span>
                )}
                {view.status === "partial" && view.meta?.partSize && (
                  <span className="text-[13px] text-faint">
                    دوباره از {megabytes(view.meta.partSize)} مگابایت ادامه می‌یابد.
                  </span>
                )}
              </div>
              {view.error && <p className="mt-1 px-1 text-[13px] text-bad">{view.error}</p>}
            </div>
          );
        })}
      </Group>

      <Card className="space-y-2">
        <SectionTitle title="پاک‌سازی کش محلی مدل" />
        <p className="px-1 text-xs leading-5 text-faint">
          با پاک‌سازی، مدل‌ها و موتور WASM از حافظهٔ مرورگر حذف می‌شوند. برای استفادهٔ مجدد باید دوباره
          دریافت شوند. رونوشت‌های ذخیره‌شده پاک نمی‌شوند.
        </p>
        <div className="px-1">
          {confirmClear ? (
            <div className="flex flex-wrap gap-2">
              <Button
                variant="danger"
                icon="trash"
                onClick={async () => {
                  setBusy("clear");
                  try {
                    await tiny.clearCache();
                    setConfirmClear(false);
                  } finally {
                    setBusy(null);
                  }
                }}
              >
                تأیید پاک‌سازی همه
              </Button>
              <Button variant="secondary" onClick={() => setConfirmClear(false)}>
                انصراف
              </Button>
            </div>
          ) : (
            <Button variant="secondary" icon="trash" onClick={() => setConfirmClear(true)}>
              پاک‌سازی کش محلی مدل
            </Button>
          )}
        </div>
      </Card>

      <Card className="space-y-1 px-4 py-3 text-[13px] leading-5 text-faint">
        <p>
          موتور TinyASR و فایل‌های مدل تحت مجوز GPL-3.0-or-later منتشر شده‌اند. این نسخه آن‌ها را
          به‌صورت جداسازی‌شده از یک نگهدارندهٔ جدا دریافت می‌کند و هیچ کد یا مدلی در توزیع اختصاصی
          گاماس جاسازی نمی‌شود.
        </p>
        <p className="nums" dir="ltr">
          upstream {TINYASR_COMMIT.slice(0, 12)}
        </p>
        <p>
          <Link to="/transcribe" className="text-brand hover:underline">
            رفتن به تشخیص گفتار محلی
          </Link>
        </p>
      </Card>
    </div>
  );
}
