import { cookies, headers } from "next/headers";
import { dashboardKey } from "@/lib/auth";
import { distinctMonthKeys } from "@/lib/db";
import { demoMode } from "@/lib/demo";
import { publicOrigin } from "@/lib/public-origin";
import { SESSION_COOKIE, readSession } from "@/lib/session";
import { headerLinks, requestDb } from "@/lib/viewer";
import { AppHeader } from "@/components/AppHeader";
import { AppFooter } from "@/components/AppFooter";
import { DemoBanner } from "@/components/DemoBanner";

// Shared chrome for the two dashboard screens (Team, Profile). Its own route
// group, NOT the root layout — /cli-auth sits outside it with its own page.
// Each page opens with its own dark Hero right under the header, then its body
// on the grey page; backgrounds run full width, content is capped by Container.
export default async function DashboardLayout({ children }: { children: React.ReactNode }) {
  const db = await requestDb();
  const months = distinctMonthKeys(db, 3);
  const session = await readSession((await cookies()).get(SESSION_COOKIE)?.value);
  const links = headerLinks(db, session, publicOrigin(await headers()));

  return (
    <div
      className="gn-app"
      style={{ background: "var(--surface-page)", color: "var(--text-primary)", minHeight: "100vh", display: "flex", flexDirection: "column" }}
    >
      {demoMode() && <DemoBanner teammate={session?.kind === "member" && session.demoTeammate === true} demoKey={dashboardKey()} />}
      <AppHeader months={months} myMetrics={links.myMetrics} upload={links.upload} signedIn={session !== null} />
      <main className="gn-main">{children}</main>
      <AppFooter />
    </div>
  );
}
