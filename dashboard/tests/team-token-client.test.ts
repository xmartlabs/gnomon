import { describe, it, expect } from "vitest";
import { commandWithToken } from "@/lib/team-token-client";

describe("commandWithToken", () => {
  const command = "uvx gnomon-cli --dashboard-url=https://dash.example";

  it("appends the token as --team-token=, the form older CLIs skip", () => {
    expect(commandWithToken(command, "mirland-org")).toBe(`${command} --team-token=mirland-org`);
  });

  it("single-quotes a token the shell would split or expand", () => {
    expect(commandWithToken(command, "a b$c")).toBe(`${command} --team-token='a b$c'`);
  });

  it("escapes a single quote inside the token", () => {
    expect(commandWithToken(command, "it's")).toBe(`${command} --team-token='it'\\''s'`);
  });
});
