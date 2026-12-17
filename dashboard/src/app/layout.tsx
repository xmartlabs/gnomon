import "./globals.css";
import type { Metadata } from "next";
import localFont from "next/font/local";

// The landing's two families (gnomon.xmartlabs.com): Outfit for running text
// and controls, Space Grotesk for display type and every figure. Both are the
// latin subset of the Google Fonts variable files, bundled so the build never
// downloads them (licenses in fonts/OFL.txt).
const body = localFont({
  src: "./fonts/Outfit-latin-wght.woff2",
  variable: "--font-body",
  weight: "400 700",
  display: "swap",
});
const display = localFont({
  src: "./fonts/SpaceGrotesk-latin-wght.woff2",
  variable: "--font-display",
  weight: "400 700",
  display: "swap",
});

// Link previews need absolute URLs for the image. PUBLIC_URL is the address
// people open the dashboard on, so it is the right base; without it Next falls
// back to its default base.
function publicOrigin(): URL | undefined {
  const raw = process.env.PUBLIC_URL?.trim();
  if (!raw) return undefined;
  try {
    return new URL(raw);
  } catch {
    return undefined;
  }
}

const description = "Self-hosted team dashboard for gnomon build profiles";

export const metadata: Metadata = {
  metadataBase: publicOrigin(),
  title: "Gnomon",
  description,
  openGraph: {
    title: "Gnomon",
    description,
    siteName: "Gnomon",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "Gnomon",
    description,
  },
};

// Applies the saved theme before paint so there is no light-to-dark flash on
// load. Reads localStorage directly — this runs before React hydrates. With no
// saved choice the dashboard is light, whatever the OS is set to, to match the
// landing (gnomon.xmartlabs.com), which has no dark mode; dark is opt-in via
// the header toggle.
const THEME_INIT_SCRIPT = `
(function () {
  try {
    var saved = localStorage.getItem("gn-theme");
    var theme = saved === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", theme);
  } catch (e) {}
})();
`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    // suppressHydrationWarning: the inline script below sets data-theme on
    // <html> before React hydrates (that's the point — no flash of the wrong
    // theme), so the server-rendered markup never has this attribute and a
    // mismatch here is expected, not a bug.
    <html lang="en" suppressHydrationWarning className={`${display.variable} ${body.variable}`}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="min-h-screen">{children}</body>
    </html>
  );
}
