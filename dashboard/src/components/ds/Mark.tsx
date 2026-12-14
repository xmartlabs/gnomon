/**
 * The gnomon mark: the sun angle. The gnomon's style stands over its ground line in ink,
 * and an arc reads the angle between them in pink.
 * The ink follows the surrounding text colour; the reading uses --accent-mark.
 */
export function Mark({ size }: { size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" aria-hidden="true" style={{ flexShrink: 0 }}>
      <path
        d="M32 13.6L11 50H53"
        fill="none"
        stroke="currentColor"
        strokeWidth="7"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M37.2 43.5A27 27 0 0 0 29.8 30.6"
        fill="none"
        stroke="var(--accent-mark)"
        strokeWidth="4.5"
        strokeLinecap="round"
      />
    </svg>
  );
}
