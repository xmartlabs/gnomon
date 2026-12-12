/** What the page gets back when it asks /api/team-token for the team token. */
export type TeamTokenResult = { ok: true; token: string } | { ok: false; message: string };

/**
 * Fetch the team token for a manager's page session. The token is never
 * rendered into the page; RevealToken and CopyWithToken call this on click.
 */
export async function fetchTeamToken(): Promise<TeamTokenResult> {
  try {
    // manual: a missing session gets the proxy's redirect to /login, not a page of HTML.
    const res = await fetch("/api/team-token", { method: "POST", redirect: "manual", cache: "no-store" });
    if (res.type === "opaqueredirect" || res.status === 401) {
      return { ok: false, message: "Your session expired. Reload the page to sign in again." };
    }
    if (res.status === 403) {
      // Retrying cannot fix this: the server could not tell the request came from this page.
      return { ok: false, message: "The server refused this request. Copy the token from whoever set up the dashboard." };
    }
    const body = (await res.json()) as { token?: string };
    if (!res.ok || !body.token) throw new Error(`status ${res.status}`);
    return { ok: true, token: body.token };
  } catch {
    return { ok: false, message: "Couldn't load the team token. Try again." };
  }
}

/**
 * The upload command with the team token appended, so the browser tab it
 * opens comes with the token filled in. A token with anything a shell would
 * split or expand is single-quoted. CLIs older than --team-token ignore it.
 */
export function commandWithToken(command: string, token: string): string {
  const value = /^[A-Za-z0-9._@%+:,\/-]+$/.test(token) ? token : `'${token.replace(/'/g, `'\\''`)}'`;
  return `${command} --team-token=${value}`;
}
