import { describe, expect, it } from "vitest";
import { ago, countdown, km, minutes, pct, shortName } from "./format";

describe("format", () => {
  it("formats countdowns and never goes negative", () => {
    expect(countdown(125)).toBe("2:05");
    expect(countdown(-3)).toBe("0:00");
  });
  it("formats travel", () => {
    expect(minutes(30)).toBe("1 min");
    expect(minutes(3900)).toBe("1 h 5 min");
    expect(km(560)).toBe("560 m");
    expect(km(4700)).toBe("4.7 km");
  });
  it("computes percentages with a zero denominator", () => {
    expect(pct(5831, 15358)).toBe(38);
    expect(pct(1, 0)).toBe(0);
  });
  it("describes age and missing reports", () => {
    const now = Date.parse("2026-12-17T12:00:00Z");
    expect(ago("2026-12-17T11:30:00Z", now)).toBe("30 min ago");
    expect(ago("2026-12-15T12:00:00Z", now)).toBe("2 days ago");
    expect(ago(null, now)).toBe("never");
  });
  it("drops long trailing notes from shelter names", () => {
    expect(shortName("Yamuna Pushta (Open on 15.11.2025)")).toBe("Yamuna Pushta");
  });
});
