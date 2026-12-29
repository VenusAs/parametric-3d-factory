export type Params = Record<string, number | boolean>;
export const referenceViews = ["未指定", "正面", "背面", "左侧", "右侧", "俯视", "底面", "斜视", "细节", "草图"] as const;
export type ReferenceView = (typeof referenceViews)[number];
export type Photo = { view: ReferenceView; data: string };
export type Basis = "text" | "drawing" | "estimate" | "edited";
export type Concept = {
  plan_id?: string;
  version?: string;
  shape: string;
  observations: string[];
  views: ReferenceView[];
  uncertainties: string[];
  sources: Record<string, Basis>;
  unlinked: string[];
  locked: string[];
  profile: string;
  dimensions_mm: Vec3;
};
export type Spec = {
  title: string;
  params: Params;
  labels: Record<string, string>;
  tolerance_mm: number;
  constraints: string[];
  load_kg: number | null;
  concept?: Concept;
};
export type ModelRole = "planner" | "worker";
export const providerNames = ["aihubmix", "openrouter", "direct", "custom"] as const;
export type ProviderName = (typeof providerNames)[number];
export const providerLabels: Record<ProviderName, string> = {
  aihubmix: "AiHubMix",
  openrouter: "OpenRouter",
  direct: "官方直连",
  custom: "自定义聚合网关",
};
export type ModelRoute = { role: ModelRole; model: string; configured: boolean };
export type ModelRouting = {
  mode: "aihubmix" | "direct" | "gateway" | "single";
  provider?: ProviderName | "single";
  targets: ModelRoute[];
};
export type ModelOptions = {
  base_url: string;
  planner_model: string;
  worker_model: string;
  json_mode: boolean;
  max_tokens: number;
};
export type ProviderPreset = ModelOptions & {
  provider: ProviderName;
  routing: Exclude<ModelRouting["mode"], "single">;
  worker_url: string;
};
export type ActiveConfig = ModelOptions & {
  provider: ProviderName | "single";
  routing: ModelRouting["mode"];
  worker_url: string;
  revision: string | null;
  checked: boolean;
  has_key: boolean;
  has_openai_key: boolean;
  has_anthropic_key: boolean;
};
export type ProviderInput = ModelOptions & {
  provider: ProviderName;
  api_key?: string;
  openai_api_key?: string;
  anthropic_api_key?: string;
};
export const routingLabels: Record<ModelRouting["mode"], string> = {
  aihubmix: "AiHubMix",
  direct: "官方直连",
  gateway: "统一网关",
  single: "单模型",
};

export type ConnectionAction = "probe" | "save" | "configure" | "stage" | "resume" | "restart" | "discard" |
  "retest" | "local" | "cancel" | "forget";
export const checkStages = ["reload", "planner", "worker", "geometry", "repair", "save", "done"] as const;
export type CheckStage = (typeof checkStages)[number];
export const modelIssues = [
  "missing", "invalid_gateway", "invalid_body", "gateway_mismatch", "body_mismatch", "conflict", "changed", "fallback",
] as const;
export type ModelDiagnostic = {
  issue: (typeof modelIssues)[number];
  requested: string;
  gateway: string | null;
  body: string | null;
  changed: string | null;
};
export type ConnectionCheck = {
  id: string;
  kind: "local" | "live";
  status: "running" | "failed" | "cancelled" | "passed";
  stage: CheckStage;
  detail: string;
  calls: number;
  repairs: number;
  reused_calls?: number;
  reused_repairs?: number;
  identity?: ModelDiagnostic | null;
  outputs: {
    id: string;
    name: "washer" | "fillet";
    dimensions: [number, number, number];
    models: string[];
    gateway_only?: string[];
    reused?: boolean;
  }[];
};
export type Connection = {
  source: "none" | "session" | "environment" | "unavailable";
  config: ActiveConfig;
  presets: Record<ProviderName, ProviderPreset>;
  candidate?: { id: string; expires: number; verified: 0 | 1 | 2 } | null;
  routing: ModelRouting;
  model: string | null;
  check: ConnectionCheck | null;
};
export type ModelCall = {
  role: ModelRole;
  model: string;
  reported_model: string | null;
  gateway_model?: string | null;
  gateway_fallback?: boolean;
  opaque_body?: boolean;
  repair_round: number;
  status: "error" | "received";
};
export type Stage = {
  model?: string;
  index: number;
  status: "done" | "running" | "error" | "skipped" | "pending";
  elapsed_ms: number;
  detail: string;
};
type LocationInfo = { reason?: string; line?: number | null };
export type Repair = LocationInfo & { round: number; stage: number; trace: string };
export type Retry = { stage: number; attempt: number; message: string };
export type BuildKind = "generate" | "reinforce" | "code" | "tune";
export type Vec3 = [number, number, number];
export type Strength = {
  level: "high" | "review" | "none";
  thin_load_conflict: boolean;
  load_requested: boolean;
  reinforcement_requested: boolean;
  load_kg: number | null;
  measured_min_mm: number | null;
  sample_count: number;
  screen_mm: number;
};
export type DFM = {
  strength?: Strength;
  load_check?: LoadCheck & { before: StressSummary; after: StressSummary; reduction_pct: number };
  watertight: boolean;
  manifold: boolean;
  self_intersections?: boolean;
  vertex_links?: number;
  inspection?: {
    height_mm?: number;
    floor_mm?: number;
    floor_samples?: number;
    bore_mm?: number;
    gap_mm?: number;
    gap_axis?: string;
    gap_samples?: number;
    bite_depth_mm?: number;
    bite_samples?: number;
    opens?: string;
    arm_count?: number;
    arm_width_mm?: number;
    arm_gap_mm?: number;
    arm_sections?: number;
    lip_rise_mm?: number;
    shelf_thickness_mm?: number;
    hook_opening_mm?: number;
    hook_sections?: number;
    slot_removed_mm3?: number;
    slot_width_mm?: number;
    slot_depth_mm?: number;
    slot_cut_height_mm?: number;
    slot_offset_mm?: number;
    through_holes?: number;
    pitch_mm?: number;
    outside_mm?: number;
    center_bore_mm?: number;
    fastener_mm?: number;
    spacing_error_deg?: number;
  };
  consistent_winding: boolean;
  triangles: number;
  vertices: number;
  dimensions_mm: Vec3;
  bounds_mm: [Vec3, Vec3];
  surface_mm2: number;
  volume_cm3: number;
  mass_g: number;
  seconds: number;
  print: {
    density_g_cm3: number;
    infill: number;
    layer_mm: number;
    layers: number;
    flow_mm3_s: number;
    wall_mm: number;
    skin_mm: number;
  };
  overhang: {
    threshold_deg: number;
    faces: number[];
    area_mm2: number;
    area_pct: number;
    max_deg: number;
    severe: boolean;
  };
  wall: {
    threshold_mm: number;
    sample_count: number;
    min_mm: number | null;
    p05_mm: number | null;
    thin_faces: number[];
    thin: boolean;
  };
  fits_bed: boolean;
  bed_contact_mm2: number;
  needs_attention: boolean;
  step_valid: boolean;
  stl_refined?: boolean;
  step_self_interference?: false;
  step_dimensions_mm: Vec3;
  step_max_bound_error_mm?: number;
  step_volume_error_mm3?: number;
  stl_max_bound_error_mm?: number;
  stl_volume_error_mm3?: number;
  step_volume_cm3: number;
  solid_count: number;
  stl_bytes: number;
  step_bytes: number;
  collapsed_removed: number;
};
export type Part = {
  id: string;
  created: number;
  kind: BuildKind;
  parent_id: string | null;
  prompt: string;
  spec: Spec;
  defaults: Params;
  code: string;
  dfm: DFM;
  model: string | null;
  llm_calls: number;
  llm_routing?: ModelRouting["mode"] | null;
  model_calls?: ModelCall[];
  retries?: Retry[];
  repairs: Repair[];
  stages: Stage[];
  elapsed_ms: number;
  sha256: { stl: string; step: string };
};
export type Entry = { id: string; title: string; kind: BuildKind; created: number; published: 0 | 1 };
export type Boot = {
  stress_materials?: StressMaterial[];
  routing?: ModelRouting;
  skipped_revisions?: number;
  kernel: { ready: boolean; cadquery: string | null; trimesh: string | null };
  model: string | null;
  history: Entry[];
  part: Part | null;
  retention_days: number;
  max_revisions: number;
};
export const axes = ["-Z", "+Z", "-X", "+X", "-Y", "+Y"] as const;
export type Axis = (typeof axes)[number];
export type StressMaterial = {
  name: string;
  tensile_xy_mpa: number;
  tensile_z_mpa: number;
  young_mpa: number;
  reference_mpa: number;
  reference_divisor: number;
  source: string;
};
export type StressInput = { load_kg: number; fixed: Axis; direction: Axis; material?: string };
export type LoadCheck = StressInput & { allowable_mpa: number; reference_divisor?: number };
export type StressSummary = { peak_mpa: number; displacement_mm: number; nodes: number; elements: number };
export type Stress = StressInput & {
  allowable_mpa?: number;
  reference_divisor?: number;
  face_mpa: number[];
  surface?: {
    vertices_mm: number[];
    indices: number[];
    node_mpa: number[];
  };
  peak_mpa: number;
  scale_mpa: number;
  displacement_mm: number;
  nodes: number;
  elements: number;
  fixed_nodes: number;
  force_nodes: number;
  young_mpa: number;
  poisson: number;
  force_n: number;
  fixed_depth_mm: number;
  loaded_depth_mm: number;
};
export type SSE =
  | { event: "plan"; data: { plan: Plan } }
  | { event: "step"; data: Stage }
  | { event: "progress"; data: { index: number; detail: string } }
  | { event: "spec"; data: { spec: Spec } }
  | { event: "tokens"; data: { index: number; chars: number; call: number } }
  | { event: "code_delta"; data: { text: string } }
  | { event: "source"; data: { code: string } }
  | { event: "repair"; data: Repair }
  | { event: "retry"; data: Retry }
  | { event: "complete"; data: { part: Part } }
  | { event: "failure"; data: Failure & { index: number } };
export type Design =
  | { mode: "generate"; prompt: string; strengthen?: boolean }
  | { mode: "reinforce"; parent_id: string; load_check?: LoadCheck };
export type SketchMesh = { vertices: number[]; indices: number[]; dimensions_mm: Vec3 };
export type Plan = {
  id: string;
  version: string;
  request: Design;
  spec: Spec & { concept: Concept };
  expires: number;
  stage: Stage;
  mesh: SketchMesh;
  llm_calls: number;
};
export type Approval = { plan_id: string; version: string; confirmed: true };
export type Build =
  | (Design & { approval?: Approval; images?: Photo[] })
  | { mode: "tune"; parent_id: string; params: Params; auto_repair?: boolean }
  | { mode: "code"; parent_id?: string; code: string; auto_repair?: boolean };
export type ViewMode = "solid" | "wire" | "heat";
export type MaterialName = "carbon" | "silver" | "orange" | "resin";
export type HeatMode = "overhang" | "stress" | "wall";
export type Failure = LocationInfo & {
  message: string;
  trace?: string;
  job_id?: string;
  saved?: boolean;
};
export type FailedEntry = {
  job_id: string;
  mode: BuildKind;
  index: number;
  reason: string;
  created: number;
  expires: number;
};
export type FailedBuild = FailedEntry & Failure & {
  prompt: string;
  code: string;
  params: Params;
  stages: Stage[];
  repairs: Repair[];
  retries: Retry[];
  llm_calls: number;
};
export const file = (id: string, kind: "stl" | "step" | "py" | "json") =>
  "/api/parts/" + id + "/file/" + kind;
export const formatSize = (mm: number) => Number(mm.toFixed(2)).toString();
export function duration(ms: number) {
  if (ms < 1000) return ms + " ms";
  if (ms < 60_000) return (ms / 1000).toFixed(1) + " s";
  const seconds = Math.round(ms / 1000);
  return Math.floor(seconds / 60) + "m " + String(seconds % 60).padStart(2, "0") + "s";
}
export function printTime(seconds: number) {
  const mins = Math.max(1, Math.round(seconds / 60));
  return (mins >= 60 ? Math.floor(mins / 60) + "h " : "") + (mins % 60) + "m";
}
export function weight(n: number) {
  return n < 1 ? n.toFixed(2) : n.toFixed(1);
}
export const stageNames = ["工程参数解析", "CadQuery 代码生成", "实体建模与编译", "DFM 可制造性校验"];
export const kindName = { generate: "AI 生成", tune: "参数微调", code: "代码编译", reinforce: "AI 加固" };
export const materials: { id: MaterialName; label: string }[] = [
  { id: "carbon", label: "哑光炭黑" },
  { id: "silver", label: "丝绸银" },
  { id: "orange", label: "工程橙" },
  { id: "resin", label: "半透明树脂" },
];
