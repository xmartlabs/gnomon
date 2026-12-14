import { columnFocus, columnHeight, columnsAriaLabel, columnTop, columnValueText } from "@/lib/chart";

/** `value` is null for a month with no data; 0 is a real score. */
export type ColumnDatum = { label: string; value: number | null; emphasis?: boolean };

/**
 * The landing's month blocks: wide rounded bars, the emphasised month in full
 * pink, the one before it a step lighter, older ones pale. The caption under
 * each bar is the month with its value on the line below, so up to eight
 * columns fit a narrow card; the value sits in its own span so it can be found
 * on its own. A null value means no data: no bar, "—" as the value and "no data"
 * for screen readers. A real 0 keeps a thin baseline and its number.
 */
export function ColumnChart({
  data,
  height = 96,
  gap,
  max,
  ariaLabel,
}: {
  data: ColumnDatum[];
  height?: number;
  gap?: string;
  max?: number;
  ariaLabel?: string;
}) {
  const top = columnTop(data.map((d) => d.value), max);
  const focus = columnFocus(data);
  const barArea = height - 44; // room for the two-line caption

  const fill = (i: number) => (i === focus ? "var(--chart-1)" : i === focus - 1 ? "var(--chart-prev)" : "var(--chart-3)");

  return (
    <div
      role="img"
      aria-label={columnsAriaLabel(data, ariaLabel)}
      style={{ display: "flex", alignItems: "flex-end", gap: gap ?? "var(--space-5)", height }}
    >
      {data.map((d, i) => (
        // Short month labels repeat across years, so the index keeps keys unique.
        <div key={`${i}-${d.label}`} style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", justifyContent: "flex-end", gap: "var(--space-3)" }}>
          <div
            style={{
              height: columnHeight(d.value, top, barArea),
              background: fill(i),
              borderRadius: "var(--radius-sm)",
            }}
          />
          <span
            style={{
              fontSize: "var(--size-label)",
              color: i === focus ? "var(--text-primary)" : "var(--text-secondary)",
              fontWeight: i === focus ? "var(--weight-semibold)" : "var(--weight-regular)",
              whiteSpace: "nowrap",
              overflow: "hidden",
              textOverflow: "ellipsis",
            }}
          >
            {d.label}
            <span style={{ display: "block", fontVariantNumeric: "tabular-nums" }}>{columnValueText(d.value)}</span>
          </span>
        </div>
      ))}
    </div>
  );
}
