import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const html = readFileSync("index.html", "utf8");
const css = readFileSync("src/index.css", "utf8");

describe("global UI baseline", () => {
  it("sets English LTR and a light-only color scheme", () => {
    expect(html).toContain('<html lang="en" dir="ltr">');
    expect(html).toContain('<meta name="color-scheme" content="light" />');
    expect(css).toContain("color-scheme: light;");
    expect(css).not.toMatch(/prefers-color-scheme|color-scheme:\s*light\s+dark|dark|rtl/i);
  });

  it("uses one CSS-variable token set", () => {
    expect(css.match(/:root\s*\{/g)).toHaveLength(1);
    expect((css.match(/--[a-z][a-z0-9-]*\s*:/g) ?? []).length).toBeGreaterThan(5);
    expect(css).toContain("--topbar-h: 40px;");
    expect(css).toContain("--activity-bar-w: 40px;");
    expect(css).toContain("--sidebar-w-default: 280px;");
    expect(css).toContain("--sidebar-w-min: 240px;");
    expect(css).toContain("--sidebar-w-max: 450px;");
    expect(css).toContain("width: max-content;");
    expect(css).not.toMatch(/@media[\s\S]*?\.workspace-sidebar\s*\{/);
    expect(css).not.toMatch(/@media[\s\S]*?\.app-shell__layout--collapsed\s*\{/);
  });

  it("does not use a wait cursor for disabled idle controls", () => {
    expect(css).toMatch(/\.button:disabled\s*\{\s*cursor:\s*not-allowed;/);
    expect(css).not.toMatch(/\.button:disabled\s*\{\s*cursor:\s*wait;/);
  });
});
