/**
 * Which bar of a column chart is the focused month. An explicit `emphasis`
 * wins; when no bar sets it at all, the latest (last) bar is the focus; when
 * every bar is explicitly not emphasised (the month on screen is outside the
 * window), nothing is focused rather than implying the latest month is current.
 */
export function columnFocus(data: { emphasis?: boolean }[]): number {
  const marked = data.findIndex((d) => d.emphasis);
  if (marked !== -1) return marked;
  return data.every((d) => d.emphasis === undefined) ? data.length - 1 : -1;
}

/** A column has data unless its value is null (or not a finite number); 0 is a real score. */
export function hasColumnData(value: number | null): value is number {
  return value !== null && Number.isFinite(value);
}

/**
 * A column's height in px. Values are clamped to the chart's top so an explicit
 * `max` never lets a bar overflow; any positive value stays at least 6px tall; a
 * real 0 (or a negative, which AQ never is) is a 2px baseline; a month with no
 * data (null) gets no bar at all.
 */
export function columnHeight(value: number | null, top: number, area: number): number {
  if (!hasColumnData(value) || top <= 0) return 0;
  if (value <= 0) return 2;
  return Math.max(6, Math.round((Math.min(value, top) / top) * area));
}

/** The caption value for a column: the number, or "—" when there is no data. */
export function columnValueText(value: number | null): string {
  return hasColumnData(value) ? String(value) : "—";
}

/** The value the tallest bar scales to: an explicit max, else the largest real value (at least 1). */
export function columnTop(values: (number | null)[], max?: number): number {
  return max ?? Math.max(...values.map((v) => (hasColumnData(v) ? v : 0)), 1);
}

/**
 * The chart's accessible name. The chart is role="img", so its captions are
 * hidden from screen readers; every month's value (or "no data") is spelled
 * out here, after the caller's title when there is one.
 */
export function columnsAriaLabel(data: { label: string; value: number | null }[], title?: string): string {
  const values = data.map((d) => `${d.label} ${hasColumnData(d.value) ? d.value : "no data"}`).join(", ");
  return title ? `${title}: ${values}` : values;
}
