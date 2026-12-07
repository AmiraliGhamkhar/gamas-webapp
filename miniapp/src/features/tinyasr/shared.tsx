/**
 * Shared presentation for the local TinyASR screens: model status, sizes and
 * the privacy/network notes. Copy follows the Stitch exports.
 */

import { toFa, formatSize } from "../../lib/format";
import { Chip, Progress } from "../../ui/primitives";
import type { ModelStatus, ModelView } from "../../tinyasr/useTinyAsr";
import { builtinManifest, type ModelDefinition } from "../../tinyasr/manifest";

export function megabytes(bytes: number): string {
  return toFa((bytes / (1024 * 1024)).toFixed(1));
}

export function modelSize(def: ModelDefinition): number {
  return def.asr.size + def.vad.size + def.para.size;
}

export function statusChip(status: ModelStatus): { tone: "ok" | "brand" | "bad" | "neutral"; label: string } {
  switch (status) {
    case "installed":
      return { tone: "ok", label: "ذخیره‌شده (نیاز به بارگذاری)" };
    case "ready": return { tone: "ok", label: "مدل و موتور بارگذاری‌شده" };
    case "ephemeral": return { tone: "brand", label: "فقط در حافظهٔ موقت؛ آفلاین پایدار نیست" };
    case "update-available": return { tone: "brand", label: "نسخهٔ جدید؛ نسخهٔ قبلی حفظ شده" };
    case "initializing": return { tone: "brand", label: "در حال راه‌اندازی مدل…" };
    case "error": return { tone: "bad", label: "خطای دریافت یا بارگذاری" };
    case "unsupported": return { tone: "bad", label: "مرورگر پشتیبانی نمی‌شود" };
    case "downloading":
      return { tone: "brand", label: "در حال دریافت…" };
    case "verifying": return { tone: "brand", label: "در حال بررسی اندازه و SHA-256…" };
    case "partial":
      return { tone: "brand", label: "دریافت متوقف‌شده؛ قابل ادامه" };
    case "corrupt":
      return { tone: "bad", label: "خراب یا ناقص" };
    default:
      return { tone: "neutral", label: "نصب نشده" };
  }
}

export function ModelStatusChip({ status }: { status: ModelStatus }) {
  const chip = statusChip(status);
  return (
    <Chip tone={chip.tone} dot>
      {chip.label}
    </Chip>
  );
}

export function DownloadProgress({
  loaded,
  total,
  onCancel,
}: {
  loaded: number;
  total: number;
  onCancel?: () => void;
}) {
  const percent = total > 0 ? Math.round((loaded / total) * 100) : 0;
  return (
    <div className="mt-2 space-y-1.5">
      <div className="flex items-center justify-between text-[11px] text-faint">
        <span>
          {megabytes(loaded)}/{megabytes(total)} مگابایت ({toFa(percent)}٪)
        </span>
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className="pressable text-bad hover:brightness-110"
          >
            لغو
          </button>
        )}
      </div>
      <Progress value={loaded} total={total} label="پیشرفت دریافت مدل" />
    </div>
  );
}

export function modelMetaLine(view: ModelView): string {
  const version = builtinManifest().apiVersion;
  const parts = [`نسخهٔ ${toFa(version)}-wasm`, `${megabytes(modelSize(view.def))} مگابایت`];
  if (view.meta && ["installed", "ready"].includes(view.status)) parts.push("SHA-256 تایید شد");
  return parts.join(" · ");
}

export { formatSize };
