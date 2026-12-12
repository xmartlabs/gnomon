/** Above every page in demo mode, so nobody mistakes the fictional team for a real one. */
export function DemoBanner() {
  return (
    <div
      role="note"
      style={{
        background: "var(--pink-600)",
        color: "white",
        fontSize: 14,
        textAlign: "center",
        padding: "var(--space-2) var(--space-4)",
      }}
    >
      Demo: a fictional team, with made-up numbers. Uploads are closed.{" "}
      <a href="https://xmartlabs.github.io/gnomon/teams/dashboard/" style={{ color: "white", fontWeight: 700, textDecoration: "underline" }}>
        Run your own dashboard
      </a>
    </div>
  );
}
