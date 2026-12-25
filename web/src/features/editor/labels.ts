import type { QuestionType } from "../../services/api";
import type { SaveState } from "./hooks";

export const TYPE_LABELS: Record<QuestionType, string> = {
  mcq: "چهارگزینه‌ای",
  true_false: "درست/نادرست",
  short_answer: "پاسخ کوتاه",
  essay: "تشریحی",
  fill_blank: "جای خالی",
};
export const SAVE_LABELS: Record<SaveState, string> = {
  idle: "",
  pending: "تغییرات ذخیره نشده",
  saving: "در حال ذخیره…",
  saved: "ذخیره شد",
  conflict: "این مورد در جای دیگری تغییر کرده است",
  error: "ذخیره انجام نشد",
};


export const CONFLICT_NOTICE =
  "این بخش در جای دیگری (برگه یا دستگاه دیگر) تغییر کرده است. نسخهٔ شما نگه داشته شد؛ نسخهٔ تازه را بارگذاری کنید یا نسخهٔ خودتان را جایگزین کنید.";
export const RESTORED_NOTICE = "تغییرات ذخیره‌نشدهٔ قبلی شما بازیابی شد و در حال ذخیره است.";
