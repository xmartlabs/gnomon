import { describe, expect, it } from "vitest";
import { columnFocus, columnHeight, columnsAriaLabel, columnTop, columnValueText, hasColumnData } from "@/lib/chart";

describe("columnFocus", () => {
  it("focuses the bar marked as emphasised", () => {
    expect(columnFocus([{ emphasis: false }, { emphasis: true }, { emphasis: false }])).toBe(1);
  });

  it("focuses the last bar when no bar says anything about emphasis", () => {
    expect(columnFocus([{}, {}, {}])).toBe(2);
  });

  it("focuses nothing when every bar is explicitly not emphasised", () => {
    expect(columnFocus([{ emphasis: false }, { emphasis: false }])).toBe(-1);
  });
});

describe("columnHeight", () => {
  it("scales a value against the chart's top", () => {
    expect(columnHeight(50, 100, 60)).toBe(30);
  });

  it("keeps a small positive value visible", () => {
    expect(columnHeight(1, 100, 60)).toBe(6);
    expect(columnHeight(0.001, 100, 60)).toBe(6);
  });

  it("draws a real score of 0 as a thin baseline, not as missing", () => {
    expect(columnHeight(0, 100, 60)).toBe(2);
  });

  it("draws no bar for a month with no data", () => {
    expect(columnHeight(null, 100, 60)).toBe(0);
    expect(columnHeight(Number.NaN, 100, 60)).toBe(0);
    expect(columnValueText(Number.NaN)).toBe("—");
  });

  it("keeps a negative value on the baseline with its number", () => {
    expect(columnHeight(-3, 100, 60)).toBe(2);
    expect(columnValueText(-3)).toBe("-3");
  });

  it("draws nothing when the chart has no top to scale against", () => {
    expect(columnHeight(5, 0, 60)).toBe(0);
  });

  it("never grows past the chart when a value exceeds an explicit max", () => {
    expect(columnHeight(140, 100, 60)).toBe(60);
  });
});

describe("columnValueText", () => {
  it("prints a real value, including a real 0", () => {
    expect(columnValueText(74)).toBe("74");
    expect(columnValueText(0)).toBe("0");
  });

  it("prints a dash for a month with no data", () => {
    expect(columnValueText(null)).toBe("—");
    expect(hasColumnData(null)).toBe(false);
    expect(hasColumnData(0)).toBe(true);
  });
});

describe("columnTop", () => {
  it("uses the explicit max when there is one", () => {
    expect(columnTop([10, 20], 100)).toBe(100);
  });

  it("scales to the largest real value, ignoring missing and non-finite ones", () => {
    expect(columnTop([40, null, Number.NaN, Number.POSITIVE_INFINITY, 70])).toBe(70);
  });

  it("never returns less than 1, so empty charts don't divide by zero", () => {
    expect(columnTop([null, 0])).toBe(1);
  });
});

describe("columnsAriaLabel", () => {
  const data = [
    { label: "May", value: null },
    { label: "Jun", value: 74 },
  ];

  it("reads every month's value, with no data spelled out", () => {
    expect(columnsAriaLabel(data)).toBe("May no data, Jun 74");
  });

  it("keeps the values after a caller's title, since role=img hides the captions", () => {
    expect(columnsAriaLabel(data, "Team AQ over the last few months")).toBe(
      "Team AQ over the last few months: May no data, Jun 74",
    );
  });
});
