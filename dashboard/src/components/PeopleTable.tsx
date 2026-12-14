"use client";

import { useRouter } from "next/navigation";
import { DataTable, type Column } from "@/components/ds/DataTable";
import { Badge } from "@/components/ds/Badge";
import { Trend } from "@/components/ds/Trend";
import { TIER_COLOR } from "@/components/TierSplit";
import type { PersonRow } from "@/lib/metrics";

/** Elite is the only tier that reads as "solid accent" — every tier below it is neutral, not a ranked rainbow. */
const isTopTier = (tier: string | null) => tier === "Elite";

export function PeopleTable({ rows, monthKey }: { rows: PersonRow[]; monthKey: string | null }) {
  const router = useRouter();

  const columns: Column<PersonRow>[] = [
    {
      key: "name",
      header: "Name",
      render: (r) => (
        <>
          <span style={{ fontWeight: "var(--weight-semibold)" }}>{r.name}</span>
          {monthKey && r.monthKey !== monthKey && (
            <span style={{ marginLeft: "var(--space-3)", fontSize: "var(--size-body-sm)", color: "var(--text-tertiary)" }}>
              <span aria-hidden>· {r.monthKey}</span>
              <span className="sr-only">last upload {r.monthKey}, not the current window</span>
            </span>
          )}
        </>
      ),
    },
    { key: "aq", header: "AQ", figure: true, render: (r) => r.aq ?? "—" },
    {
      key: "tier",
      header: "Tier",
      render: (r) => (r.tier ? <Badge tone={isTopTier(r.tier) ? "accent" : "neutral"} dot={TIER_COLOR[r.tier]}>{r.tier}</Badge> : null),
    },
    { key: "trend", header: "Trend", render: (r) => <Trend delta={r.delta} /> },
    { key: "topPillar", header: "Top pillar", render: (r) => r.topPillar ?? "—" },
    { key: "monthKey", header: "Last upload", muted: true },
  ];

  return (
    <DataTable
      columns={columns}
      rows={rows.map((r) => ({ ...r, id: r.personId }))}
      actionLabel="View profile"
      rowLabel={(r) => `Open ${r.name}'s profile`}
      onRowClick={(r) => router.push(`/p/${r.personId}/${r.monthKey}`)}
    />
  );
}
