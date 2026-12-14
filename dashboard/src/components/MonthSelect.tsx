"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Select } from "@/components/ds/Select";
import { fmtMonthLabel } from "@/lib/format";
import { shownMonth } from "@/lib/month-select";

/**
 * Global header control — selecting a month always routes to the team
 * screen for it (matches the design's own onMonth handler, which resets
 * `view` to 'team' unconditionally, even when opened from a profile page).
 */
export function MonthSelect({ months }: { months: string[] }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const pathname = usePathname();
  if (months.length <= 1) return null; // nothing to switch between

  const value = shownMonth(pathname, searchParams.get("month"), months);

  return (
    <Select
      label="Month"
      hideLabelOnPhones
      value={value}
      options={months.map((m) => ({ value: m, label: fmtMonthLabel(m) }))}
      onChange={(e) => router.push(`/?month=${e.target.value}`)}
    />
  );
}
