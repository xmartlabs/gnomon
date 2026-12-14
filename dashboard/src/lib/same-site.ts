import { publicOrigin, requestOrigin } from "@/lib/public-origin";

/**
 * Whether a state-changing request came from this site's own pages: the
 * browser's fetch metadata when it sends it, else an Origin equal to this
 * server, as PUBLIC_URL names it or as the request reached it (a platform's
 * default domain next to a custom one). A request with neither is refused.
 */
export function fromThisSite(req: Request): boolean {
  const site = req.headers.get("sec-fetch-site");
  if (site) return site === "same-origin";
  const origin = req.headers.get("origin");
  return origin !== null && (origin === requestOrigin(req.headers) || origin === publicOrigin(req.headers));
}
