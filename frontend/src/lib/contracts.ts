/** Treat stored revisions, CAD responses and each individual stream event as untrusted. */
import {
  axes,
  checkStages,
  modelIssues,
  providerNames,
  referenceViews,
  type Plan,
  type Concept,
  type Connection,
  type Axis,
  type Boot,
  type Build,
  type BuildKind,
  type DFM,
  type Entry,
  type Failure,
  type FailedBuild,
  type FailedEntry,
  type ModelRouting,
  type ModelCall,
  type Part,
  type Params,
  type Repair,
  type Spec,
  type Stage,
  type Stress,
  type StressMaterial,
  type Strength,
} from "./types";

export const record = (v: unknown): v is Record<string, unknown> =>
  v !== null && typeof v === "object" && !Array.isArray(v);
const string = (v: unknown): v is string => typeof v === "string";
const maybeText = (v: unknown) => v === null || string(v);
const flag = (v: unknown) => typeof v === "boolean";
const finite = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const nonnegative = (v: unknown): v is number => finite(v) && v >= 0;
const measurement = (v: unknown) => v === null || nonnegative(v);
export const natural = (v: unknown): v is number => nonnegative(v) && Number.isSafeInteger(v);
const positiveInt = (v: unknown): v is number => natural(v) && v > 0;
export const stageNumber = (v: unknown): v is number => positiveInt(v) && v <= 4;
const vec = (v: unknown) => Array.isArray(v) && v.length === 3 && v.every(finite);
const indexed = (v: unknown, count: number) =>
  Array.isArray(v) && v.every((i: unknown) => natural(i) && i < count);
const id = (v: unknown) => string(v) && /^[a-f0-9]{32}$/.test(v);
const hash = (v: unknown) => string(v) && /^[a-f0-9]{64}$/.test(v);
const kind = (v: unknown): v is BuildKind =>
  v === "code" || v === "generate" || v === "tune" || v === "reinforce";
const numbers = (v: Record<string, unknown>, keys: string) =>
  keys.split(" ").every((key) => nonnegative(v[key]));

function parameters(v: unknown): v is Params {
  if (!record(v)) return false;
  const entries = Object.entries(v);
  return (
    entries.length > 0 &&
    entries.length <= 32 &&
    entries.every(([k, x]) => /^[A-Za-z][A-Za-z0-9_]{0,47}$/.test(k) && (flag(x) || finite(x)))
  );
}

function concept(v: unknown): v is Concept {
  const lines = (a: unknown, max: number) => Array.isArray(a) && a.length <= max && a.every(string);
  return record(v) && ((v.plan_id === undefined && v.version === undefined) || (id(v.plan_id) && id(v.version))) &&
    string(v.shape) && v.shape.trim().length > 0 && string(v.profile) &&
    Array.isArray(v.views) && v.views.length <= 3 &&
    v.views.every((view: unknown) => referenceViews.some((name) => name === view)) &&
    Array.isArray(v.observations) && v.observations.length === v.views.length && v.observations.every(string) &&
    lines(v.uncertainties, 10) && lines(v.unlinked, 32) && lines(v.locked, 32) &&
    vec(v.dimensions_mm) && record(v.sources) && Object.values(v.sources).every(
      (s) => s === "text" || s === "drawing" || s === "estimate" || s === "edited",
    );
}

const materialName = (v: unknown) => string(v) && v.trim().length > 0 && v.length <= 64;
const materialCase = (c: Record<string, unknown>) =>
  (c.material === undefined || materialName(c.material)) &&
  (c.reference_divisor === undefined || (c.material !== undefined && positiveInt(c.reference_divisor)));

function stressMaterial(v: unknown): v is StressMaterial {
  return record(v) && materialName(v.name) && string(v.source) &&
    /^https:\/\/store\.bblcdn\.com\/[\w./-]+\.pdf$/.test(v.source) &&
    positiveInt(v.reference_divisor) && positiveInt(v.young_mpa) &&
    positiveInt(v.tensile_xy_mpa) && positiveInt(v.tensile_z_mpa) &&
    v.reference_mpa === Math.min(v.tensile_xy_mpa, v.tensile_z_mpa) / v.reference_divisor;
}

export function designPlan(v: unknown): v is Plan {
  if (!record(v) || !id(v.id) || !id(v.version) || !positiveInt(v.expires) || !natural(v.llm_calls) ||
      !record(v.request) || !stage(v.stage) || v.stage.index !== 1 || v.stage.status !== "done" ||
      !spec(v.spec) || !v.spec.concept || !record(v.mesh)) return false;
  const req = v.request;
  if (req.mode === "generate") {
    if (!string(req.prompt) || !req.prompt.trim() || !flag(req.strengthen)) return false;
  } else if (req.mode === "reinforce") {
    if (!id(req.parent_id)) return false;
    const c = req.load_check;
    if (c !== undefined && !(record(c) && materialCase(c) && finite(c.load_kg) && c.load_kg > 0 && finite(c.allowable_mpa)
      && c.allowable_mpa > 0 && axes.some(a => a === c.fixed) && axes.some(a => a === c.direction))) return false;
  } else return false;
  const { vertices, indices, dimensions_mm: dims } = v.mesh;
  return Array.isArray(vertices) && vertices.length >= 12 && vertices.length <= 216000 &&
    vertices.length % 3 === 0 && vertices.every(finite) && Array.isArray(indices) &&
    indices.length >= 12 && indices.length <= 72000 && indices.length % 3 === 0 &&
    indexed(indices, vertices.length / 3) && Array.isArray(dims) && vec(dims) && dims.every(x => x > 0) &&
    v.spec.concept.dimensions_mm.every((n,i) => n === dims[i]);
}

export function spec(v: unknown): v is Spec {
  return (
    record(v) &&
    string(v.title) &&
    parameters(v.params) &&
    (v.concept === undefined || concept(v.concept)) &&
    record(v.labels) &&
    Object.values(v.labels).every(string) &&
    nonnegative(v.tolerance_mm) &&
    measurement(v.load_kg) &&
    Array.isArray(v.constraints) &&
    v.constraints.every(string)
  );
}

export function stage(v: unknown): v is Stage {
  return (
    record(v) &&
    stageNumber(v.index) &&
    (v.model === undefined || string(v.model)) &&
    string(v.detail) &&
    nonnegative(v.elapsed_ms) &&
    (v.status === "done" || v.status === "running" || v.status === "error" || v.status === "skipped")
  );
}
export function repair(v: unknown): v is Repair {
  return record(v) && stageNumber(v.stage) && positiveInt(v.round) && v.round <= 3 &&
    string(v.trace) && locationInfo(v);
}

const jobId = (v: unknown) => string(v) && /^[a-f0-9]{12}$/.test(v);
const locationInfo = (v: Record<string, unknown>) =>
  (v.reason === undefined || (string(v.reason) && /^[A-Za-z_]{1,48}$/.test(v.reason))) &&
  (v.line === undefined || v.line === null || (positiveInt(v.line) && v.line <= 32769));

export function failure(v: unknown): v is Failure & { index: number } {
  return record(v) && stageNumber(v.index) && string(v.message) && locationInfo(v) &&
    (v.trace === undefined || string(v.trace)) &&
    (v.job_id === undefined || jobId(v.job_id)) &&
    (v.saved === undefined || (flag(v.saved) && jobId(v.job_id)));
}

function failedEntry(v: unknown): v is FailedEntry {
  return record(v) && jobId(v.job_id) && stageNumber(v.index) && kind(v.mode) &&
    string(v.reason) && locationInfo(v) && positiveInt(v.created) &&
    positiveInt(v.expires) && v.expires > v.created && v.expires < 8.64e15;
}

export function failedEntries(v: unknown): v is FailedEntry[] {
  return Array.isArray(v) && v.length <= 5 && v.every(failedEntry) &&
    new Set(v.map((e: FailedEntry) => e.job_id)).size === v.length;
}

function retries(v: unknown) {
  return Array.isArray(v) && v.every(
    (r: unknown) => record(r) && stageNumber(r.stage) && positiveInt(r.attempt) && string(r.message),
  );
}

export function failedBuild(v: unknown): v is FailedBuild {
  return record(v) && string(v.prompt) && string(v.code) &&
    record(v.params) && (Object.keys(v.params).length === 0 || parameters(v.params)) &&
    natural(v.llm_calls) && Array.isArray(v.stages) && v.stages.length <= 4 &&
    v.stages.every(stage) && Array.isArray(v.repairs) && v.repairs.length <= 3 &&
    v.repairs.every(repair) && retries(v.retries) && failure(v) && failedEntry(v);
}

function strength(v: unknown): v is Strength {
  return (
    record(v) &&
    (v.level === "none" || v.level === "high" || v.level === "review") &&
    flag(v.thin_load_conflict) &&
    flag(v.load_requested) &&
    flag(v.reinforcement_requested) &&
    measurement(v.load_kg) &&
    measurement(v.measured_min_mm) &&
    natural(v.sample_count) &&
    nonnegative(v.screen_mm)
  );
}

function dfm(d: unknown): d is DFM {
  if (record(d) && d.load_check !== undefined) {
    const c = d.load_check;
    if (
      !record(c) ||
      !materialCase(c) ||
      !axis(c.fixed) ||
      !axis(c.direction) ||
      !finite(c.load_kg) ||
      c.load_kg <= 0 ||
      c.load_kg > 5000 ||
      !finite(c.allowable_mpa) ||
      c.allowable_mpa <= 0 ||
      c.allowable_mpa > 1000000 ||
      !finite(c.reduction_pct) ||
      !record(c.before) ||
      !record(c.after) ||
      ![c.before, c.after].every(
        (summary) =>
          positiveInt(summary.nodes) &&
          positiveInt(summary.elements) &&
          nonnegative(summary.displacement_mm),
      ) ||
      !finite(c.before.peak_mpa) ||
      !finite(c.after.peak_mpa) ||
      c.before.peak_mpa <= c.allowable_mpa ||
      c.after.peak_mpa <= 0 ||
      c.after.peak_mpa > c.allowable_mpa ||
      Math.abs(c.reduction_pct - (1 - c.after.peak_mpa / c.before.peak_mpa) * 100) > 0.00051
    )
      return false;
  }
  if (
    !record(d) ||
    [
      "step_max_bound_error_mm",
      "step_volume_error_mm3",
      "stl_max_bound_error_mm",
      "stl_volume_error_mm3",
    ].some((key) => d[key] !== undefined && !nonnegative(d[key]))
  )
    return false;
  if (
    !record(d) ||
    d.step_valid !== true ||
    (d.stl_refined !== undefined && !flag(d.stl_refined)) ||
    (d.step_self_interference !== undefined && d.step_self_interference !== false) ||
    d.watertight !== true ||
    d.manifold !== true ||
    d.consistent_winding !== true ||
    d.self_intersections !== false ||
    d.solid_count !== 1 ||
    !positiveInt(d.triangles) ||
    d.stl_bytes !== 84 + 50 * d.triangles ||
    !positiveInt(d.step_bytes)
  )
    return false;
  if (
    !vec(d.dimensions_mm) ||
    !vec(d.step_dimensions_mm) ||
    !Array.isArray(d.bounds_mm) ||
    d.bounds_mm.length !== 2 ||
    !d.bounds_mm.every(vec) ||
    !flag(d.fits_bed) ||
    !flag(d.needs_attention) ||
    !numbers(
      d,
      "vertices surface_mm2 volume_cm3 mass_g seconds bed_contact_mm2 step_volume_cm3 collapsed_removed",
    ) ||
    !record(d.print) ||
    !numbers(d.print, "density_g_cm3 infill layer_mm layers flow_mm3_s wall_mm skin_mm")
  )
    return false;
  if (
    d.inspection !== undefined &&
    (!record(d.inspection) ||
      !Object.entries(d.inspection).every(([k, x]) =>
        k === "gap_axis" || k === "opens" ? string(x) : finite(x),
      ))
  )
    return false;
  const { wall, overhang, triangles } = d;
  return (
    record(wall) &&
    flag(wall.thin) &&
    natural(wall.sample_count) &&
    measurement(wall.min_mm) &&
    measurement(wall.p05_mm) &&
    nonnegative(wall.threshold_mm) &&
    indexed(wall.thin_faces, triangles) &&
    record(overhang) &&
    flag(overhang.severe) &&
    numbers(overhang, "threshold_deg area_mm2 area_pct max_deg") &&
    indexed(overhang.faces, triangles) &&
    (d.strength === undefined ||
      (strength(d.strength) &&
        d.strength.measured_min_mm === wall.min_mm &&
        d.strength.sample_count === wall.sample_count))
  );
}

const modelId = (v: unknown): v is string => string(v) && v.length > 0 && v.length <= 192;
const routingMode = (v: unknown): v is ModelRouting["mode"] =>
  v === "aihubmix" || v === "direct" || v === "gateway" || v === "single";
function validRouting(v: unknown): v is ModelRouting {
  return (
    record(v) &&
    routingMode(v.mode) &&
    (v.provider === undefined || v.provider === "single" || providerNames.some((p) => p === v.provider)) &&
    Array.isArray(v.targets) &&
    v.targets.length === 2 &&
    v.targets.every(
      (t: unknown, index: number) =>
        record(t) &&
        t.role === (index === 0 ? "planner" : "worker") &&
        modelId(t.model) &&
        flag(t.configured),
    )
  );
}
function modelOptions(v: unknown): v is Record<string, unknown> {
  return record(v) && routingMode(v.routing) && string(v.base_url) && string(v.worker_url) &&
    modelId(v.planner_model) && modelId(v.worker_model) && flag(v.json_mode) && natural(v.max_tokens) &&
    !["api_key", "openai_api_key", "anthropic_api_key"].some((k) => k in v);
}
export function connection(v: unknown): v is Connection {
  if (
    !record(v) ||
    !validRouting(v.routing) ||
    !maybeText(v.model) ||
    (v.source !== "none" && v.source !== "environment" && v.source !== "session" && v.source !== "unavailable") ||
    Boolean(v.model) !== (v.source === "session" || v.source === "environment") ||
    v.routing.targets.every((t) => t.configured) !== Boolean(v.model)
  ) return false;
  const { config, presets, routing } = v;
  if (!modelOptions(config) || !record(presets) || config.routing !== routing.mode ||
    config.provider !== routing.provider || !routing.provider ||
    config.planner_model !== routing.targets[0].model || config.worker_model !== routing.targets[1].model ||
    config.has_key !== Boolean(v.model) || !flag(config.checked) ||
    !flag(config.has_openai_key) || !flag(config.has_anthropic_key) ||
    (config.revision !== null && !id(config.revision)) ||
    !providerNames.every((name) => {
      const p = presets[name];
      return modelOptions(p) && p.provider === name && p.routing !== "single" && positiveInt(p.max_tokens);
    })) return false;
  const saved = v.candidate;
  if (saved != null && (!record(saved) || !id(saved.id) || !natural(saved.expires) ||
      !natural(saved.verified) || saved.verified > 2 ||
      Object.keys(saved).some((k) => !["id", "expires", "verified"].includes(k)))) return false;
  const c = v.check;
  if (c === null) return true;
  if (
    !record(c) || !id(c.id) ||
    (c.kind !== "local" && c.kind !== "live") ||
    (c.status !== "running" && c.status !== "passed" && c.status !== "failed" && c.status !== "cancelled") ||
    !checkStages.some((s) => s === c.stage) ||
    (c.stage === "done") !== (c.status === "passed") ||
    !string(c.detail) || !natural(c.calls) || !natural(c.repairs) ||
    !Array.isArray(c.outputs) || c.outputs.length > 2
  ) return false;
  const live = c.kind === "live";
  const reusedCalls = c.reused_calls ?? 0;
  const reusedRepairs = c.reused_repairs ?? 0;
  if (!natural(reusedCalls) || !natural(reusedRepairs) || reusedRepairs > reusedCalls) return false;
  const diagnostic = c.identity;
  if (diagnostic != null && (
    !live || c.status !== "failed" || !record(diagnostic) ||
    !modelIssues.some((issue) => issue === diagnostic.issue) ||
    !modelId(diagnostic.requested) ||
    ![diagnostic.gateway, diagnostic.body, diagnostic.changed].every((v) => v === null || modelId(v))
  )) return false;
  if (!live && (c.calls || c.repairs || reusedCalls || reusedRepairs || c.outputs.length > 1)) return false;
  if (c.status === "passed" && (live
    ? !v.model || c.outputs.length !== 2 || c.calls + reusedCalls < 3 || c.repairs + reusedRepairs < 1
    : c.outputs.length !== 1)) return false;
  return c.outputs.every((out: unknown, index: number) => {
    if (!record(out) || !id(out.id) || out.name !== (index ? "fillet" : "washer") ||
        !vec(out.dimensions) || !(out.reused === undefined || flag(out.reused)) ||
        (!live && out.reused)) return false;
    const { models, gateway_only: gatewayOnly } = out;
    if (!Array.isArray(models) || !models.every(modelId) ||
        models.length !== (live ? (index ? 1 : 2) : 0)) return false;
    return gatewayOnly === undefined || (
      Array.isArray(gatewayOnly) && gatewayOnly.length <= models.length &&
      new Set(gatewayOnly).size === gatewayOnly.length &&
      gatewayOnly.every((name: unknown) => modelId(name) && models.includes(name))
    );
  });
}

function validCall(v: unknown): v is ModelCall {
  return (
    record(v) &&
    (v.role === "planner" || v.role === "worker") &&
    modelId(v.model) &&
    (v.reported_model === null || modelId(v.reported_model)) &&
    (v.gateway_model == null || modelId(v.gateway_model)) &&
    (v.gateway_fallback === undefined || flag(v.gateway_fallback)) &&
    (v.opaque_body === undefined || flag(v.opaque_body)) &&
    (!v.opaque_body || (v.gateway_model === v.model && v.reported_model === null && !v.gateway_fallback)) &&
    !(v.status === "received" && v.gateway_fallback) &&
    natural(v.repair_round) &&
    v.repair_round <= 3 &&
    (v.role === "worker" || v.repair_round === 0) &&
    (v.status === "error" || v.status === "received")
  );
}

export function validPart(v: unknown): v is Part {
  return (
    record(v) &&
    id(v.id) &&
    (v.parent_id === null || id(v.parent_id)) &&
    kind(v.kind) &&
    natural(v.created) &&
    string(v.prompt) &&
    string(v.code) &&
    spec(v.spec) &&
    parameters(v.defaults) &&
    maybeText(v.model) &&
    natural(v.llm_calls) &&
    (v.llm_routing === undefined || (v.llm_calls ? routingMode(v.llm_routing) : v.llm_routing === null)) &&
    (v.model_calls === undefined ||
      (Array.isArray(v.model_calls) &&
        v.model_calls.length === v.llm_calls &&
        v.model_calls.every(validCall))) &&
    natural(v.elapsed_ms) &&
    record(v.sha256) &&
    hash(v.sha256.stl) &&
    hash(v.sha256.step) &&
    Array.isArray(v.stages) &&
    v.stages.length === 4 &&
    v.stages.every(
      (s: unknown, i) =>
        stage(s) && s.index === i + 1 && (s.status === "done" || (i < 2 && s.status === "skipped")),
    ) &&
    Array.isArray(v.repairs) &&
    v.repairs.every(repair) &&
    (v.retries === undefined || retries(v.retries)) &&
    dfm(v.dfm)
  );
}

/** Even a well-formed completion must belong to this exact operation and revision. */
export function matchesBuild(input: Build, part: Part): boolean {
  if (part.kind !== input.mode) return false;
  if ((input.mode === "generate" || input.mode === "reinforce") && input.approval &&
    (part.spec.concept?.plan_id !== input.approval.plan_id || part.spec.concept?.version !== input.approval.version))
    return false;
  if (input.mode === "generate")
    return (
      part.parent_id === null &&
      part.prompt === input.prompt.trim() &&
      (!input.strengthen || part.dfm.strength?.reinforcement_requested === true)
    );
  if (part.parent_id !== (input.parent_id ?? null) || part.id === input.parent_id) return false;
  if ((input.mode === "tune" || input.mode === "code") && !input.auto_repair && part.llm_calls !== 0)
    return false;
  if (input.mode === "tune")
    return Object.entries(input.params).every(([key, value]) => part.spec.params[key] === value);
  if (input.mode === "reinforce" && input.load_check) {
    const measured = part.dfm.load_check;
    const requested = input.load_check;
    return (
      !!measured &&
      measured.fixed === requested.fixed &&
      measured.direction === requested.direction &&
      measured.load_kg === requested.load_kg &&
      measured.material === requested.material &&
      measured.reference_divisor === requested.reference_divisor &&
      measured.allowable_mpa === requested.allowable_mpa
    );
  }
  return true;
}

export function entries(v: unknown): v is Entry[] {
  return (
    Array.isArray(v) &&
    v.every(
      (item: unknown) =>
        record(item) &&
        id(item.id) &&
        string(item.title) &&
        kind(item.kind) &&
        natural(item.created) &&
        (item.published === 0 || item.published === 1),
    )
  );
}
export function bootstrap(v: unknown): v is Boot {
  return (
    record(v) &&
    (v.stress_materials === undefined ||
      (Array.isArray(v.stress_materials) && v.stress_materials.every(stressMaterial) &&
       new Set(v.stress_materials.map((m: StressMaterial) => m.name)).size === v.stress_materials.length)) &&
    record(v.kernel) &&
    flag(v.kernel.ready) &&
    maybeText(v.kernel.cadquery) &&
    maybeText(v.kernel.trimesh) &&
    maybeText(v.model) &&
    (v.routing === undefined ||
      (validRouting(v.routing) && v.routing.targets.every((t) => t.configured) === Boolean(v.model))) &&
    positiveInt(v.retention_days) &&
    positiveInt(v.max_revisions) &&
    (v.skipped_revisions === undefined || natural(v.skipped_revisions)) &&
    entries(v.history) &&
    (v.part === null || validPart(v.part))
  );
}

const axis = (v: unknown): v is Axis => axes.some((a) => a === v);
export function stress(v: unknown): v is Stress {
  if (
    !record(v) ||
    (v.material !== undefined && !materialName(v.material)) ||
    !axis(v.fixed) ||
    !axis(v.direction) ||
    !numbers(
      v,
      "load_kg peak_mpa scale_mpa displacement_mm nodes elements fixed_nodes force_nodes young_mpa poisson force_n fixed_depth_mm loaded_depth_mm",
    ) ||
    !Array.isArray(v.face_mpa) ||
    !v.face_mpa.every(nonnegative)
  )
    return false;
  const m = v.surface;
  return (
    m === undefined ||
    (record(m) &&
      Array.isArray(m.vertices_mm) &&
      m.vertices_mm.every(finite) &&
      Array.isArray(m.node_mpa) &&
      m.node_mpa.every(nonnegative) &&
      m.node_mpa.length * 3 === m.vertices_mm.length &&
      Array.isArray(m.indices) &&
      m.indices.length % 3 === 0 &&
      indexed(m.indices, m.node_mpa.length))
  );
}
export const accepted = (v: unknown): v is { ok: true } => record(v) && v.ok === true;
