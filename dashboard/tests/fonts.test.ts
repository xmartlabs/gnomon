import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import path from "node:path";

// The build used to download Outfit and Space Grotesk from Google Fonts, and a
// bad response from Google failed `next build` in CI. The fonts now ship with
// the app, so the build makes no network call for them.
const APP_DIR = path.resolve(__dirname, "../src/app");
const layout = readFileSync(path.join(APP_DIR, "layout.tsx"), "utf8");

describe("dashboard fonts", () => {
  it("does not fetch fonts from Google at build time", () => {
    expect(layout).not.toContain("next/font/google");
  });

  it("loads each bundled font from a woff2 file in the repo", () => {
    const sources = [...layout.matchAll(/src:\s*"(\.\/fonts\/[^"]+\.woff2)"/g)].map((m) => m[1]);
    expect(sources).toEqual(["./fonts/Outfit-latin-wght.woff2", "./fonts/SpaceGrotesk-latin-wght.woff2"]);
    for (const src of sources) {
      const bytes = readFileSync(path.join(APP_DIR, src));
      expect(bytes.subarray(0, 4).toString("latin1")).toBe("wOF2");
    }
  });

  it("ships the license for every bundled font", () => {
    const license = readFileSync(path.join(APP_DIR, "fonts/OFL.txt"), "utf8");
    expect(license).toContain("Copyright 2021 The Outfit Project Authors");
    expect(license).toContain("Copyright 2020 The Space Grotesk Project Authors");
    expect(license).toContain("SIL OPEN FONT LICENSE Version 1.1");
  });
});
