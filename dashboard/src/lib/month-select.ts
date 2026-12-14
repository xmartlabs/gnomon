/**
 * The month the header selector displays. A profile page carries its month in
 * the path (/p/<id>/<month>), the team board in `?month`; anything the
 * selector doesn't offer falls back to the newest month, which is first.
 */
export function shownMonth(pathname: string, monthParam: string | null, months: string[]): string {
  const fromPath = /^\/p\/[^/]+\/([^/]+)/.exec(pathname)?.[1] ?? null;
  const candidate = fromPath ?? monthParam;
  return candidate && months.includes(candidate) ? candidate : months[0];
}
