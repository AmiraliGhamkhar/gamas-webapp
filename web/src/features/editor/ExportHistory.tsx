import { useState } from "react";
import { formatSize } from "../../lib/format";
import { describeError, useAsync } from "../../lib/useAsync";
import { api, saveBlob, type BookletExport, type BookletExportFile } from "../../services/api";
import { Button } from "../../ui/primitives";
import { InlineNote } from "../../ui/states";

const FORMAT_LABELS: Record<BookletExportFile["format"], string> = { pdf: "PDF", docx: "Word" };

/** Versioned exports of one booklet: download the latest, or any kept earlier version. */
export function ExportHistory({ packId, refreshKey }: { packId: number; refreshKey: number }) {
  const exports = useAsync(() => api.listExports(packId), [packId, refreshKey]);
  const [error, setError] = useState<string | null>(null);

  const download = async (file: BookletExportFile) => {
    setError(null);
    try {
      const { blob, filename } = await api.downloadExport(packId, file.export_id);
      saveBlob(blob, filename ?? file.filename);
    } catch (failure) {
      setError(describeError(failure));
    }
  };

  const data = exports.data;
  if (!data) return null;
  const latest: BookletExport | null = data.latest;
  const older = data.exports.filter((item) => item.export_no !== latest?.export_no);
  return (
    <section className="space-y-2" aria-label="خروجی‌های ویرایش‌شده">
      <h2 className="text-base font-medium text-text">خروجی‌های ویرایش‌شده</h2>
      {!latest && <InlineNote>هنوز خروجی تازه‌ای از این جزوه ساخته نشده است.</InlineNote>}
      {latest && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted">{`آخرین نسخه (ویرایش ${latest.export_no})`}</span>
          {latest.files.map((file) => (
            <Button key={file.export_id} icon="download" onClick={() => void download(file)}>
              {`دانلود ${FORMAT_LABELS[file.format]} آخرین نسخه`}
            </Button>
          ))}
        </div>
      )}
      {older.length > 0 && (
        <details>
          <summary className="cursor-pointer text-xs text-muted">{`نسخه‌های قبلی (حداکثر ${data.keep} نسخه نگه داشته می‌شود)`}</summary>
          <ul className="mt-2 space-y-1">
            {older.map((item) => (
              <li key={item.export_no} className="flex flex-wrap items-center gap-2 text-xs text-muted">
                <span>{`ویرایش ${item.export_no}`}</span>
                {item.files.map((file) => (
                  <Button key={file.export_id} variant="ghost" onClick={() => void download(file)}>
                    {`${FORMAT_LABELS[file.format]} ویرایش ${item.export_no} (${formatSize(file.byte_size)})`}
                  </Button>
                ))}
              </li>
            ))}
          </ul>
        </details>
      )}
      {error && <p className="text-xs text-bad" role="alert">{error}</p>}
    </section>
  );
}
