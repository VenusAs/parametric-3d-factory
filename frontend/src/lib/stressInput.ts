/**
 * Keep the user's draft in the input. Native number inputs can discard a
 * decimal separator or the entire paste before React sees it.
 */
export function stressNumber(draft: string, unit: "MPa" | "kg"): number | null {
  const suffix = unit === "MPa" ? /(?:MPa|MPA|兆帕)$/ : /(?:kg|千克|公斤)$/;
  const text = draft
    .trim()
    .replace(/[０-９Ａ-Ｚａ-ｚ．，＋－]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0))
    .replace(suffix, "")
    .trimEnd()
    .replace("。", ".");
  // A comma can also be a thousands separator. Don't guess in ambiguous cases.
  if (/^\+?[1-9]\d{0,2},\d{3}$/.test(text)) return null;
  if (!/^\+?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?$/.test(text)) return null;
  const value = Number(text.replace(",", "."));
  return value > 0 && value <= (unit === "kg" ? 5000 : 1_000_000) ? value : null;
}
