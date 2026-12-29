import type { Spec } from "./types";

export function parameterUnit(key: string) {
  if (key.endsWith("_mm")) return "mm";
  if (key.endsWith("_deg")) return "°";
  if (key.endsWith("_kg")) return "kg";
  return "";
}

type Fragment = string | { key: string; text: string; missing: boolean };
const suffixes = {
  mm: /^[ \t]*(?:mm\b|毫米)/i,
  "°": /^[ \t]*(?:°|度|deg\b)/i,
  kg: /^[ \t]*(?:kg\b|千克|公斤)/i,
};

// The planner can put parameter names directly against Chinese prose. Match
// whole ASCII identifiers only, never run expressions in the returned text.
const reference =
  /\b(?:PARAMS|params)\[["'](\w+)["']\]|\bparams\.(\w+)|\$?\{\{?\s*(\w+)\s*\}\}?|`(\w+)`|\b([a-zA-Z]\w*)\b/g;

export function specText(text: string, spec: Spec): Fragment[] {
  const values = new Map<string, number | boolean | null>(Object.entries(spec.params));
  values.set("tolerance_mm", spec.tolerance_mm);
  values.set("load_kg", spec.load_kg);
  const fragments: Fragment[] = [];
  let start = 0;
  for (const match of text.matchAll(reference)) {
    const at = match.index;
    if (at < start) continue;
    const key: string = match[1] ?? match[2] ?? match[3] ?? match[4] ?? match[5];
    if (!values.has(key) && !/_(?:mm|deg|kg|count|num)$/.test(key)) continue;
    if (at > start) fragments.push(text.slice(start, at));
    const value = values.get(key);
    const unit = parameterUnit(key);
    start = at + match[0].length;
    if (unit) start += suffixes[unit].exec(text.slice(start))?.[0].length ?? 0;
    const formatted =
      value == null
        ? "待核对"
        : typeof value === "boolean"
          ? value
            ? "启用"
            : "关闭"
          : String(value) + (unit && unit !== "°" ? " " : "") + unit;
    fragments.push({ key, text: formatted, missing: value == null });
  }
  if (start < text.length) fragments.push(text.slice(start));
  return fragments;
}
