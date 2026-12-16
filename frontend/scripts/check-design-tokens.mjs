import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

// Design contract: semantic system-following light/dark surfaces, teal action,
// red errors, Space Grotesk + system mono, and four text sizes.
const ROOTS = ["app", "components"];
const ALLOWED_SIZES = new Set(["text-xs", "text-sm", "text-lg", "text-2xl"]);
const ALLOWED_FAMILIES = new Set(["slate", "red"]);
const ALLOWED_HEX = new Set([
  "#0e141b",
  "#151e27",
  "#2dd4bf",
  "#f4f7f8",
  "#ffffff",
  "#08746f",
  "#055b58",
  "#13252a",
  "#4b626a",
  "#6d838b",
  "#82949a",
  "#c4d0d4",
  "#b42318",
  "#fdf0ee",
  "#e8eff1",
  "#d8e3e6",
  "#1b2732",
  "#22313d",
  "#2b3c49",
  "#edf6f5",
  "#b9c9cc",
  "#91a7ac",
  "#728991",
  "#40525e",
  "#5eead4",
  "#ff8f82",
  "#3b2023",
]);

const violations = [];

function check(file) {
  const lines = readFileSync(file, "utf8").split(/\r?\n/);
  lines.forEach((line, index) => {
    const loc = `${relative(process.cwd(), file)}:${index + 1}`;
    for (const match of line.matchAll(
      /\btext-(xs|sm|base|lg|xl|2xl|3xl|4xl|5xl|6xl|7xl|\[\d+px\])\b/g,
    )) {
      if (!ALLOWED_SIZES.has(match[0])) {
        violations.push(`${loc} font size ${match[0]}`);
      }
    }
    for (const match of line.matchAll(/\bfont-(black|\[[^\]]+\]|serif|sans)\b/g)) {
      violations.push(`${loc} font family/weight ${match[0]}`);
    }
    for (const match of line.matchAll(
      /\b(?:bg|text|border|ring|outline|from|to|via)-([a-z]+)-[0-9]{2,3}\b/g,
    )) {
      if (!ALLOWED_FAMILIES.has(match[1])) {
        violations.push(`${loc} color ${match[0]}`);
      }
    }
    for (const match of line.matchAll(/#[0-9a-fA-F]{6}\b/g)) {
      if (!ALLOWED_HEX.has(match[0].toLowerCase())) {
        violations.push(`${loc} hex ${match[0]}`);
      }
    }
  });
}

function walk(dir) {
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) {
      walk(path);
    } else if (path.endsWith(".tsx") && !path.includes(".test.")) {
      check(path);
    }
  }
}

ROOTS.forEach(walk);

const globalCss = readFileSync(join("app", "globals.css"), "utf8");
for (const requiredToken of [
  "--canvas: #f4f7f8",
  "--surface: #ffffff",
  "--accent: #08746f",
  "@media (prefers-color-scheme: dark)",
  "--canvas: #0e141b",
  "--surface: #151e27",
  "--accent: #2dd4bf",
  ":focus-visible",
  "prefers-reduced-motion: reduce",
]) {
  if (!globalCss.includes(requiredToken)) {
    violations.push(`app/globals.css missing ${requiredToken}`);
  }
}

if (violations.length > 0) {
  console.error("Design token violations:\n" + violations.join("\n"));
  process.exit(1);
}

console.log(
  "Design tokens OK: semantic light/dark surfaces, teal action, and reduced motion.",
);
