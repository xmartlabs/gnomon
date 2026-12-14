import { describe, it, expect } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Button } from "@/components/ds/Button";

const render = (props: Parameters<typeof Button>[0]) => renderToStaticMarkup(createElement(Button, props));

describe("Button sizing", () => {
  it("keeps the size's height and padding on boxed variants", () => {
    const html = render({ variant: "secondary", size: "sm", children: "Copy" });
    expect(html).toContain("height:var(--control-sm)");
    expect(html).toContain("padding:0 var(--space-5)");
  });

  it("lets the link variant drop the box", () => {
    const html = render({ variant: "link", size: "sm", children: "Docs" });
    expect(html).toContain("height:auto");
    expect(html).toContain("padding:0");
    expect(html).not.toContain("var(--control-sm)");
  });
});
