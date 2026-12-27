/**
 * Demonstration content for the redesign mockup.
 *
 * Every value here is synthetic sample data written for the mockup only —
 * Gamas has no real usage data, testimonials or results to show. The shapes
 * mirror the real API responses (`BookletJob`, source lists, review packs) so
 * the mockup reads like the product rather than a generic dashboard.
 */

export type SourceKind = "PDF" | "صوت" | "اسلاید" | "متن";

export interface MockSource {
  no: string;
  name: string;
  kind: SourceKind;
  size: string;
  ref: string;
  state: "idle" | "ok" | "run";
  stateLabel: string;
}

export const MOCK_SOURCES: MockSource[] = [
  {
    no: "۰۱",
    name: "چرخهٔ قلب.pdf",
    kind: "PDF",
    size: "۱۸ صفحه",
    ref: "منبع: ص ۱ تا ۱۸",
    state: "idle",
    stateLabel: "خوانده شد",
  },
  {
    no: "۰۲",
    name: "جلسهٔ ۴ — صدای درس",
    kind: "صوت",
    size: "۴۲ دقیقه",
    ref: "رونویسی ۰۰:۱۲",
    state: "idle",
    stateLabel: "آماده",
  },
  {
    no: "۰۳",
    name: "اسلایدهای فیزیولوژی",
    kind: "اسلاید",
    size: "۶۴ اسلاید",
    ref: "منبع: ص ۹",
    state: "idle",
    stateLabel: "خوانده شد",
  },
];

export interface MockBooklet {
  no: string;
  name: string;
  size: string;
  ref: string;
  state: "idle" | "ok" | "run";
  stateLabel: string;
  progress?: number;
}

export const MOCK_BOOKLETS: MockBooklet[] = [
  {
    no: "۰۴",
    name: "جزوهٔ چرخهٔ قلب",
    size: "۲۴ صفحه",
    ref: "۳۱ ارجاع",
    state: "ok",
    stateLabel: "آماده",
  },
  {
    no: "۰۵",
    name: "جزوهٔ گیرشانول",
    size: "۳۱ صفحه",
    ref: "مرحلهٔ تأیید منبع",
    state: "run",
    stateLabel: "۶۸٪",
    progress: 68,
  },
  {
    no: "۰۶",
    name: "جزوهٔ سلول",
    size: "۱۸ صفحه",
    ref: "۲۴ ارجاع",
    state: "ok",
    stateLabel: "آماده",
  },
];

export interface MockReview {
  no: string;
  name: string;
  size: string;
  ref: string;
  state: "idle" | "ok" | "run";
  stateLabel: string;
}

export const MOCK_REVIEWS: MockReview[] = [
  {
    no: "۰۷",
    name: "مرور چرخهٔ قلب",
    size: "۱۲ پرسش",
    ref: "۴ از ۱۲",
    state: "run",
    stateLabel: "در جریان",
  },
  {
    no: "۰۸",
    name: "مرور سلول",
    size: "۲۰ پرسش",
    ref: "۰ از ۲۰",
    state: "idle",
    stateLabel: "شروع نشده",
  },
];

export interface MockClaim {
  no: string;
  title: string;
  body: string;
  cite: string;
}

export interface MockBookletSection {
  heading: string;
  note?: string;
  claims: MockClaim[];
}

/** The booklet page: every claim numbered, every claim cited to its page. */
export const MOCK_BOOKLET: MockBookletSection[] = [
  {
    heading: "۱. چرخهٔ سلولی",
    note: "این بخش از ص ۱ تا ۵ جزوهٔ «چرخهٔ قلب.pdf» و ص ۰۰:۱۲ تا ۰۰:۲۱ رونویسی جلسهٔ ۴ ساخته شده است.",
    claims: [
      {
        no: "۰۱",
        title: "فازهای چرخهٔ سلولی",
        body: "چرخهٔ سلولی از چهار فاز تشکیل شده است: G1 برای رشد، S برای همانندسازی DNA، G2 برای آمادگی و M برای تقسیم. مجموع زمان چرخه در سلول‌های پیکری بزرگسالان حدود ۲۴ ساعت است.",
        cite: "ص ۲",
      },
      {
        no: "۰۲",
        title: "نقطهٔ بازرسی G2",
        body: "پیش از ورود به میتوز، سلول از یک نقطهٔ بازرسی عبور می‌کند که در آن DNA آسیب‌دیده شناسایی و ترمیم می‌شود. عبور از این نقطه به پیشروی در تقسیم وابسته است.",
        cite: "ص ۳",
      },
    ],
  },
  {
    heading: "۲. تحریک انقباضی",
    note: "منبع این بخش: ص ۶ تا ۹ جزوهٔ «چرخهٔ قلب.pdf».",
    claims: [
      {
        no: "۰۳",
        title: "شیب آرام‌سازی",
        body: "شیب آرام‌سازی در سلول‌های ماهیچهٔ قلبی، از سرازیر شدن کلسیم درون‌سلولی و بازگشت آن به شبکهٔ سارکوپلاسمیک وابسته است. اختلال در آن با نارسایی قلبی همراه است.",
        cite: "ص ۷",
      },
      {
        no: "۰۴",
        title: "پتانسیل عمل",
        body: "تحریک یک سلول ماهیچهٔ قلبی با دپلاریزاسیون سریع و بازگشت به‌صورت فاز ۳ انجام می‌شود. بازگشت به پتانسیل استراحت کامل نیست و به جریان پتانسیل K⁺ وابسته است.",
        cite: "ص ۸",
      },
      {
        no: "۰۵",
        title: "خودکنترلی ضربان",
        body: "گره سینوسی با شمارش سلول‌های خودکار، ضربان را تنظیم می‌کند. افزایش تون سمپاتیک سرعت شیب آرام‌سازی را بالا می‌برد و فاصلهٔ ضربان‌ها را کوتاه می‌کند.",
        cite: "ص ۹",
      },
    ],
  },
];

export const MOCK_WORKFLOW = [
  {
    no: "۰۱",
    title: "منبع را بده",
    body: "PDF، پاورپوینت، فایل صوتی یا ویدئو، یا متن ساده. فایل اسکن‌شده پذیرفته نمی‌شود چون رونویسی متنی ندارد.",
    ref: "PDF · صوت · اسلاید · متن",
  },
  {
    no: "۰۲",
    title: "جزوهٔ منبع‌دار بگیر",
    body: "گاماس منبع را می‌خواند، طرح‌ریزی می‌کند و جزوه‌ای می‌نویسد که هر ادعایش به صفحهٔ خودش در منبع وصل است.",
    ref: "با ارجاع صفحه",
  },
  {
    no: "۰۳",
    title: "مرور کن",
    body: "پرسش‌های مرور از همان جزوه ساخته می‌شوند؛ پاسخ درست و نادرست جدا نگه داشته می‌شود و همیشه ارجاع صفحه همراهشان است.",
    ref: "پاسخ‌داده",
  },
];
