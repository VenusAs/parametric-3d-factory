import { Info } from "lucide-react";

const explanations = {
  thickness: "AI 会加厚受力部位，降低弯曲或断裂风险。",
  overhang: "AI 会为悬空部位增加支撑，减少打印时的下垂。",
  load: "AI 会加固薄弱处，用相同的载荷对比加强前后的应力。",
};

export default function ReinforcementNote({ id, kind }: { id: string; kind: keyof typeof explanations }) {
  return (
    <span id={id} className="strengthen-note">
      <Info size={14} aria-hidden="true" />
      <span>{explanations[kind]}</span>
    </span>
  );
}
