import { describe, expect, it } from "vitest";
import { formatCredits, formatValidity, NO_TIME_LIMIT, packLabel, splitCredits } from "../lib/format";

describe("credit formatting", () => {
  it("renders whole credits with Persian digits and thousands separators", () => {
    expect(formatCredits(100)).toBe("۱۰۰ اعتبار");
    expect(formatCredits(10_000)).toBe("۱۰٬۰۰۰ اعتبار");
    expect(formatCredits(null)).toBe("۰ اعتبار");
    expect(formatCredits(-5)).toBe("۰ اعتبار");
  });

  it("never mentions a time unit or Toman", () => {
    for (const value of [0, 5, 100, 1_000, 123_456]) {
      expect(formatCredits(value)).not.toMatch(/ساعت|دقیقه|ثانیه|تومان/);
    }
    expect(splitCredits(1_000)).toEqual({ value: "۱٬۰۰۰", unit: "اعتبار" });
    expect(packLabel(10_000)).toBe("بستهٔ ۱۰٬۰۰۰ اعتباری");
  });
});

describe("pack validity", () => {
  it("shows purchased packs as having no time limit", () => {
    expect(NO_TIME_LIMIT).toBe("بدون محدودیت زمانی");
    expect(formatValidity(null)).toBe("بدون محدودیت زمانی");
    expect(formatValidity(undefined)).toBe("بدون محدودیت زمانی");
    expect(formatValidity(0)).toBe("بدون محدودیت زمانی");
  });

  it("keeps Persian digits for a custom plan's window", () => {
    expect(formatValidity(30)).toBe("اعتبار ۳۰ روزه");
  });
});
