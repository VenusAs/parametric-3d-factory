import { specText } from "@/lib/specText";
import type { Spec } from "@/lib/types";

/** Keep the stored template intact so each revision renders its own values. */
export default function SpecText({ spec, text }: { spec: Spec; text: string }) {
  return specText(text, spec).map((part, i) =>
    typeof part === "string" ? (
      part
    ) : (
      <span
        key={i}
        className={part.missing ? "spec-value missing" : "spec-value"}
        title={spec.labels[part.key] || (part.missing ? "当前方案没有提供该数值" : undefined)}
      >
        {part.text}
      </span>
    ),
  );
}
