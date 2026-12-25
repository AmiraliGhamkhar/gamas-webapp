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

