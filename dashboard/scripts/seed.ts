// Seeds the fictional team into the database getDb() opens, ending at 2026-06:
// the e2e suite asserts its exact numbers. Demo mode writes the same team
// ending at the current month (src/lib/demo-team.ts).
import { getDb, upsertPerson, upsertUpload } from "../src/lib/db";
import { demoUploads } from "../src/lib/demo-team";

const db = getDb();
const people = new Set<string>();
for (const row of demoUploads("2026-06")) {
  const person = upsertPerson(db, row.email, row.name);
  upsertUpload(db, { personId: person.id, monthKey: row.monthKey, windowMonths: 6, summaryJson: row.summaryJson });
  people.add(row.email);
}
console.log(`Seeded ${people.size} people.`);
