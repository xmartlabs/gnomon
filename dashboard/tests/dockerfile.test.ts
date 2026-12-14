import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";

const dockerfile = fs.readFileSync(path.join(__dirname, "..", "Dockerfile"), "utf8");
const instructions = dockerfile.split("\n").filter((line) => /^[A-Z]+\s/.test(line));

describe("Dockerfile", () => {
  it("declares no VOLUME, which Railway refuses to build", () => {
    // Every deployment mounts /data explicitly (both compose files, a Railway
    // volume), so the instruction only ever got in the way.
    expect(instructions.filter((line) => line.startsWith("VOLUME"))).toEqual([]);
  });

  it("still keeps all state under /data, owned by the runtime user", () => {
    expect(dockerfile).toMatch(/^ENV .*DATA_DIR=\/data/m);
    expect(dockerfile).toMatch(/^RUN mkdir -p \/data && chown node:node \/data$/m);
    expect(dockerfile).toMatch(/^USER node$/m);
  });
});
