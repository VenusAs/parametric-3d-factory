"use client";
import { verifiedBinary } from "@/lib/api";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { ContactShadows, Environment, OrbitControls } from "@react-three/drei";
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ComponentRef,
} from "react";
import * as T from "three";
import { HDRLoader } from "three/examples/jsm/loaders/HDRLoader.js";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import { toCreasedNormals } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import {
  type ViewMode,
  type MaterialName,
  type Stress,
  type Part,
  type Vec3,
  type HeatMode,
} from "@/lib/types";
import { Projector, axes, type CameraAction, type OverlayRefs } from "./Annotations";
import { Bed } from "./Bed";

export async function readGeometry(part: Part, signal: AbortSignal) {
  const bytes = await verifiedBinary(part, "stl", signal);
  const geometry = new STLLoader().parse(bytes);
  if (geometry.getAttribute("position").count !== part.dfm.triangles * 3) {
    geometry.dispose();
    throw new Error("三角面索引与 DFM 报告不一致");
  }
  // A rigid change of basis only. No scaling, handedness change or face reordering.
  geometry.rotateX(-Math.PI / 2);
  toCreasedNormals(geometry, Math.PI / 6);
  geometry.computeBoundingSphere();
  return geometry;
}

type CameraCommand = { action: CameraAction; id: number };
const home = new T.Vector3(0.97, 0.87, 1.5).normalize();
const emptySize: Vec3 = [210, 210, 20];
const viewVector = (a: CameraAction) => {
  if (a === "underside") return new T.Vector3(1.35, -0.74, 0.93).normalize();
  return a in axes ? new T.Vector3(...axes[a as keyof typeof axes]) : home.clone();
};
function Rig({ dims, command, part }: { dims: Vec3; command: CameraCommand; part: Part | null }) {
  const orbit = useRef<ComponentRef<typeof OrbitControls>>(null);
  const { size, invalidate, get, gl } = useThree();
  const softwareRendering = useMemo(() => {
    const context = gl.getContext();
    const info = context.getExtension("WEBGL_debug_renderer_info");
    if (!info) return false;
    const renderer = context.getParameter(info.UNMASKED_RENDERER_WEBGL);
    return typeof renderer === "string" && /SwiftShader|llvmpipe|softpipe|Software Rasterizer|Microsoft Basic Render Driver/i.test(renderer);
  }, [gl]);
  const motion = useRef({
    changed: false,
    dragging: false,
    slow: 0,
    scale: 1,
    delay: 240,
    timer: 0,
  });
  const restoreAfterMotion = useCallback(() => {
    const sample = motion.current;
    if (sample.scale === 1 || sample.dragging) return;
    window.clearTimeout(sample.timer);
    sample.timer = window.setTimeout(() => {
      sample.scale = 1;
      sample.slow = 0;
      const state = get();
      state.setDpr(state.viewport.initialDpr);
      state.invalidate();
    }, sample.delay);
  }, [get]);
  useEffect(() => {
    const sample = motion.current;
    return () => window.clearTimeout(sample.timer);
  }, []);
  const markMovement = useCallback(() => {
    motion.current.changed = true;
    restoreAfterMotion();
  }, [restoreAfterMotion]);
  useFrame((_, delta) => {
    // Drei advances the orbit at priority -1. Keep the same damping time
    // constant across refresh rates, even with very slow software WebGL.
    const controls = orbit.current;
    if (!controls) return;
    const seconds = delta > 0 && delta <= 1 ? delta : 1 / 60;
    controls.dampingFactor = seconds >= 0.16 ? 1 : 1 - Math.pow(0.87, 60 * seconds);
  }, -2);
  useFrame((state, delta) => {
    // Sample only frames where the camera actually moved. Change resolution
    // at most once per gesture so a slow software renderer cannot oscillate.
    const sample = motion.current;
    if (!sample.changed) return;
    sample.changed = false;
    if (sample.scale !== 1) return;
    // On a CPU rasterizer the first few full-size frames can stall a drag.
    // Limit their pixel count immediately. Unknown devices still use frame timing.
    const pixels = state.size.width * state.size.height * state.viewport.initialDpr ** 2;
    if (softwareRendering && sample.dragging && pixels > 240_000) {
      sample.scale = Math.max(0.38, Math.sqrt(160_000 / pixels));
      sample.delay = 240;
    } else {
      sample.slow = delta > 0.021 && delta < 2 ? sample.slow + 1 : 0;
      if (sample.slow < 3) return;
      sample.delay = T.MathUtils.clamp(delta * 2300, 220, 1050);
      sample.scale = T.MathUtils.clamp(Math.sqrt(0.018 / delta), 0.38, 0.82);
    }
    state.setDpr(state.viewport.initialDpr * sample.scale);
    restoreAfterMotion();
  });
  const previous = useRef<{ part: string; command: number; width: number; height: number } | null>(null);
  const transition = useRef<{
    from: T.Vector3;
    to: T.Vector3;
    fromZoom: number;
    toZoom: number;
    start: number;
    fromTarget: T.Vector3;
    target: T.Vector3;
  } | null>(null);
  useLayoutEffect(() => {
    const controls = orbit.current;
    if (!controls || size.width < 2 || size.height < 2) return;
    const camera = controls.object as T.OrthographicCamera;
    const existing = previous.current;
    const changed = !!existing && command.id !== existing.command;
    const resize = !!existing && (size.width !== existing.width || size.height !== existing.height);
    if (existing && !changed && !resize && existing.part === (part?.id ?? "")) return;
    previous.current = {
      part: part?.id ?? "",
      command: command.id,
      width: size.width,
      height: size.height,
    };
    const [x, y, z] = dims;
    const current = camera.position.clone().sub(controls.target).normalize();
    const act = command.action;
    const zoomOnly = changed && (act === "in" || act === "out");
    const preserve =
      existing &&
      (!changed
        ? resize || part?.kind === "tune" || part?.kind === "code" || part?.kind === "reinforce"
        : act === "fit" || zoomOnly);
    // The narrow lip lies at +Y in CadQuery, which maps to -Z in this view.
    // Face that edge on first fit so the tall back does not hide the opening.
    const hook =
      part?.dfm.inspection?.hook_sections === 3 ||
      (!!part &&
        ["width_mm", "height_mm", "opening_mm", "wall_thickness_mm", "lip_rise_mm"].every((key) =>
          Object.hasOwn(part.spec.params, key),
        ) &&
        Object.keys(part.spec.params).length === 5);
    const openView =
      hook && (changed ? act === "home" : !existing?.part || (!resize && part?.kind === "generate"));
    const dir = openView
      ? new T.Vector3(1.45, 0.88, -0.96).normalize()
      : preserve
        ? current
        : viewVector(changed ? act : "home");
    if (Math.abs(dir.y) > 0.99999) {
      dir.z = 0.0004;
      dir.normalize();
    }
    const target = zoomOnly ? controls.target.clone() : new T.Vector3(0, z * 0.45, 0);
    const h = new T.Vector3().crossVectors(camera.up, dir).normalize();
    const v = new T.Vector3().crossVectors(dir, h).normalize();
    const width = Math.abs(h.x) * x + Math.abs(h.z) * y + Math.abs(h.y) * z;
    const height = Math.abs(v.x) * x + Math.abs(v.z) * y + Math.abs(v.y) * z;
    // Allow room on each side for dimension callouts and the view controls.
    const marginX = Math.min(242, size.width * 0.42, Math.max(134, size.width * 0.32));
    const marginY = Math.min(254, size.height * 0.36);
    let zoom = Math.max(
      0.04,
      Math.min(
        (size.width - marginX) / Math.max(width, 0.1),
        (size.height - marginY) / Math.max(height, 0.1),
      ),
    );
    if (zoomOnly) zoom = T.MathUtils.clamp(camera.zoom * (act === "in" ? 1.26 : 1 / 1.26), 0.03, 2000);
    if (!changed && !resize && part?.kind === "tune" && existing?.part) {
      zoom = Math.min(camera.zoom, zoom * 1.18);
    }
    const pos = dir.clone().multiplyScalar(3100).add(target);
    if (!existing || resize || !changed || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      transition.current = null;
      controls.target.copy(target);
      camera.position.copy(pos);
      camera.zoom = zoom;
      camera.updateProjectionMatrix();
      controls.update();
    } else {
      transition.current = {
        from: camera.position.clone(),
        to: pos,
        fromZoom: camera.zoom,
        toZoom: zoom,
        start: performance.now(),
        fromTarget: controls.target.clone(),
        target,
      };
    }
    invalidate();
  }, [size, dims, command, part, invalidate]);
  useFrame(() => {
    const m = transition.current;
    if (!m || !orbit.current) return;
    const camera = orbit.current.object as T.OrthographicCamera;
    const t = Math.min((performance.now() - m.start) / 310, 1);
    const ease = 1 - Math.pow(1 - t, 3);
    const target = orbit.current.target.lerpVectors(m.fromTarget, m.target, ease);
    const a = m.from.clone().sub(m.fromTarget).normalize(),
      b = m.to.clone().sub(m.target).normalize();
    const q = new T.Quaternion().setFromUnitVectors(a, b);
    const rot = new T.Quaternion().slerp(q, ease);
    camera.position.copy(a.applyQuaternion(rot).multiplyScalar(3100)).add(target);
    camera.zoom = T.MathUtils.lerp(m.fromZoom, m.toZoom, ease);
    camera.updateProjectionMatrix();
    orbit.current.update();
    if (t < 1) invalidate();
    else transition.current = null;
  }, -0.5);
  return (
    <OrbitControls
      ref={orbit}
      makeDefault
      enableDamping
      dampingFactor={0.13}
      rotateSpeed={0.76}
      panSpeed={0.88}
      minZoom={0.03}
      maxZoom={2000}
      zoomSpeed={1.1}
      onChange={markMovement}
      onStart={() => {
        motion.current.dragging = true;
        window.clearTimeout(motion.current.timer);
        transition.current = null;
      }}
      onEnd={() => {
        motion.current.dragging = false;
        restoreAfterMotion();
      }}
    />
  );
}

const surfaces = {
  orange: { color: "#ff721a", roughness: 0.27, metalness: 0.11 },
  silver: { color: "#d9e2ed", roughness: 0.28, metalness: 0.83 },
  carbon: { color: "#373d46", roughness: 0.54, metalness: 0.18 },
  resin: { color: "#a1e6e9", roughness: 0.15, metalness: 0.05 },
};

// Millimetre-space print striations attenuate when smaller than a screen pixel.
const printFinish: T.MeshStandardMaterial["onBeforeCompile"] = (shader) => {
  shader.vertexShader =
    "varying float buildHeight;\n" +
    shader.vertexShader.replace(
      "#include <begin_vertex>",
      "#include <begin_vertex>\nbuildHeight = position.y;",
    );
  shader.fragmentShader =
    "varying float buildHeight;\n" +
    shader.fragmentShader.replace(
      "#include <color_fragment>",
      `#include <color_fragment>
    float h = buildHeight / 0.2;
    float attenuation = 1.0 - smoothstep(0.45,1.65,fwidth(h));
    diffuseColor.rgb *= .995 + .047*attenuation*cos(h*6.283185);
  `,
    );
};
function Surface({ material }: { material: MaterialName }) {
  if (material === "resin")
    return (
      <meshPhysicalMaterial
        {...surfaces.resin}
        transparent
        opacity={0.63}
        transmission={0.28}
        thickness={4}
        ior={1.46}
        clearcoat={0.5}
        side={T.DoubleSide}
        depthWrite={false}
      />
    );
  return <meshStandardMaterial {...surfaces[material]} onBeforeCompile={printFinish} />;
}
// Preserve the diagnostic colours in shadow. Keep some directional shading
// for depth cues, while bounding the influence of highlights and occlusion.
const diagnosticFinish: T.MeshStandardMaterial["onBeforeCompile"] = (shader) => {
  shader.fragmentShader = shader.fragmentShader.replace(
    "#include <opaque_fragment>",
    `outgoingLight = diffuseColor.rgb * 0.67 + min(outgoingLight, diffuseColor.rgb * 1.65) * 0.33;
    #include <opaque_fragment>`,
  );
};
const palette = ["#1e70c5", "#04c3d8", "#50df98", "#ffda40", "#ff4a37"].map((c) => new T.Color(c));
// Interpolate the scalar field before applying the colour ramp. Clamping
// vertex colours first would suppress local peaks within a triangle.
const stressFinish: T.MeshStandardMaterial["onBeforeCompile"] = (shader, renderer) => {
  diagnosticFinish(shader, renderer);
  shader.uniforms.stressPalette = { value: palette };
  shader.vertexShader =
    "attribute float sigmaRatio; varying float vStressRatio;\n" +
    shader.vertexShader.replace(
      "#include <begin_vertex>",
      "#include <begin_vertex>\n vStressRatio = sigmaRatio;",
    );
  shader.fragmentShader =
    "uniform vec3 stressPalette[5]; varying float vStressRatio;\n" +
    shader.fragmentShader.replace(
      "#include <color_fragment>",
      `#include <color_fragment>
      float stressValue = clamp(vStressRatio, 0.0, 1.0) * 4.0;
      int band = min(int(floor(stressValue)), 3);
      diffuseColor.rgb = mix(stressPalette[band], stressPalette[band + 1], stressValue - float(band));`,
    );
};

function stressGeometry(surface: NonNullable<Stress["surface"]>, scale: number) {
  const indexed = new T.BufferGeometry();
  indexed.setAttribute("position", new T.Float32BufferAttribute(surface.vertices_mm, 3));
  const ratios = Float32Array.from(surface.node_mpa, (v) => v / Math.max(1e-12, scale));
  indexed.setAttribute("sigmaRatio", new T.BufferAttribute(ratios, 1));
  indexed.setIndex(surface.indices);
  indexed.rotateX(-Math.PI / 2);
  const geometry = toCreasedNormals(indexed, Math.PI / 6);
  indexed.dispose();
  geometry.computeBoundingSphere();
  return geometry;
}

function heatColors(part: Part, stress: Stress | null, heat: HeatMode) {
  const n = part.dfm.triangles;
  const colors = new Float32Array(n * 9);
  const risky = new Set(heat === "wall" ? part.dfm.wall.thin_faces : part.dfm.overhang.faces);
  const normal = new T.Color("#5794b2"),
    red = new T.Color("#ff3634"),
    color = new T.Color();
  for (let face = 0; face < n; face++) {
    if (heat === "stress" && stress) {
      const value =
        T.MathUtils.clamp(
          stress.face_mpa[face] / Math.max(1e-9, stress.allowable_mpa ?? stress.scale_mpa),
          0,
          1,
        ) * 4;
      const idx = Math.min(Math.floor(value), 3);
      color.copy(palette[idx]).lerp(palette[idx + 1], value - idx);
    } else color.copy(risky.has(face) ? red : normal);
    for (let j = 0; j < 3; j++) color.toArray(colors, face * 9 + 3 * j);
  }
  return new T.BufferAttribute(colors, 3);
}

function RenderPart({
  part,
  geometry,
  mode,
  heat,
  stress,
  material,
}: {
  part: Part;
  geometry: T.BufferGeometry;
  mode: ViewMode;
  heat: HeatMode;
  stress: Stress | null;
  material: MaterialName;
}) {
  const fem = mode === "heat" && heat === "stress" ? stress?.surface : undefined;
  const heatGeometry = useMemo(() => {
    if (mode !== "heat") return null;
    if (fem && stress) return stressGeometry(fem, stress.allowable_mpa ?? stress.scale_mpa);
    const clone = geometry.clone();
    clone.setAttribute("color", heatColors(part, stress, heat));
    return clone;
  }, [geometry, mode, part, stress, heat, fem]);
  useEffect(
    () => () => {
      heatGeometry?.dispose();
    },
    [heatGeometry],
  );
  const radius = Math.max(...part.dfm.dimensions_mm) * 1.75;
  const shadow = useRef<T.DirectionalLight>(null);
  const reduced = useThree((state) => state.viewport.dpr < state.viewport.initialDpr * 0.7);
  const rim = useRef<T.DirectionalLight>(null);
  const { invalidate } = useThree();
  useLayoutEffect(() => {
    for (const light of [shadow.current, rim.current]) {
      if (!light) continue;
      light.shadow.autoUpdate = false;
      light.shadow.needsUpdate = true;
      invalidate();
    }
  }, [part, mode, material, fem, invalidate]);
  return (
    <>
      <directionalLight
        ref={shadow}
        position={[-radius * 1.4, radius * 2.15, radius * 1.4]}
        intensity={3.7}
        color="#fff4e8"
        castShadow
        shadow-mapSize-width={1536}
        shadow-mapSize-height={1536}
        shadow-camera-near={0.1}
        shadow-camera-far={Math.max(800, 4 * radius)}
        shadow-camera-left={-radius}
        shadow-camera-right={radius}
        shadow-camera-top={radius}
        shadow-camera-bottom={-radius}
        shadow-bias={-0.00012}
        shadow-normalBias={radius * 0.0007}
        shadow-radius={4}
      />
      <directionalLight
        ref={rim}
        position={[radius * 1.6, radius * 0.95, -radius * 1.7]}
        intensity={3.5}
        color="#d6e6ff"
        castShadow
        shadow-mapSize-width={1024}
        shadow-mapSize-height={1024}
        shadow-camera-near={0.1}
        shadow-camera-far={radius * 4}
        shadow-camera-left={-radius}
        shadow-camera-right={radius}
        shadow-camera-top={radius}
        shadow-camera-bottom={-radius}
        shadow-bias={-0.00015}
        shadow-normalBias={radius * 0.0007}
        shadow-radius={5}
      />
      {mode === "wire" ? (
        <group>
          <mesh geometry={geometry} castShadow>
            <meshBasicMaterial
              color="#162a35"
              polygonOffset
              polygonOffsetFactor={2}
              polygonOffsetUnits={2}
            />
          </mesh>
          <mesh geometry={geometry}>
            <meshBasicMaterial color="#5cd4f3" wireframe transparent opacity={0.82} toneMapped={false} />
          </mesh>
        </group>
      ) : (
        <mesh geometry={heatGeometry ?? geometry} receiveShadow={!reduced} castShadow>
          {mode === "heat" ? (
            <meshStandardMaterial
              key={fem ? "nodal" : "face"}
              roughness={0.62}
              metalness={0.03}
              vertexColors={!fem}
              toneMapped={false}
              onBeforeCompile={fem ? stressFinish : diagnosticFinish}
            />
          ) : (
            <Surface material={material} />
          )}
        </mesh>
      )}
      <ContactShadows
        key={part.id}
        position={[0, -0.025, 0]}
        scale={radius * 1.5}
        blur={2.6}
        far={radius * 0.34}
        opacity={0.86}
        frames={1}
        resolution={512}
        color="#05070b"
        renderOrder={-1}
      />
    </>
  );
}

// A failed reflection map must not tear down the canvas or the current part.
// Direct lights, geometry, measurements and camera controls remain usable.
function StudioLighting({ material }: { material: MaterialName }) {
  const [map, setMap] = useState<T.DataTexture | null>(null);
  const invalidate = useThree((state) => state.invalidate);
  useEffect(() => {
    let disposed = false;
    let texture: T.DataTexture | undefined;
    async function load() {
      try {
        texture = await new HDRLoader().loadAsync("/studio_small_08_1k.hdr");
        if (disposed) return texture.dispose();
        texture.mapping = T.EquirectangularReflectionMapping;
        setMap(texture);
        invalidate();
      } catch (error) {
        if (!disposed) console.warn("环境贴图加载失败，已保留基础照明和三维操作。", error);
      }
    }
    void load();
    return () => {
      disposed = true;
      texture?.dispose();
    };
  }, [invalidate]);
  return map ? (
    <Environment
      map={map}
      environmentIntensity={material === "silver" ? 0.16 : material === "resin" ? 0.15 : 0.065}
      environmentRotation={[0, 1.6, 0]}
    />
  ) : null;
}

type SceneProps = {
  model: { part: Part; geometry: T.BufferGeometry } | null;
  mode: ViewMode;
  heat: HeatMode;
  material: MaterialName;
  stress: Stress | null;
  grid: boolean;
  dimensions: boolean;
  refs: OverlayRefs;
  command: CameraCommand;
};
export default function Scene({
  model,
  mode,
  heat,
  stress,
  material,
  grid,
  dimensions,
  refs,
  command,
}: SceneProps) {
  const dims = model?.part.dfm.dimensions_mm ?? emptySize;
  return (
    <Canvas
      orthographic
      camera={{ near: 0.05, far: 9000, position: [1700, 1400, 2100], zoom: 2 }}
      shadows={{ type: T.PCFShadowMap }}
      dpr={[1, 1.8]}
      frameloop="demand"
      gl={{
        antialias: true,
        alpha: true,
        powerPreference: "high-performance",
        toneMapping: T.ACESFilmicToneMapping,
        toneMappingExposure: 1.03,
      }}
      fallback={<div className="scene-error">当前浏览器无法创建 WebGL 2 视口</div>}
    >
      <Rig dims={dims} command={command} part={model?.part ?? null} />
      <StudioLighting material={material} />
      <hemisphereLight intensity={0.32} color="#f7faff" groundColor="#414659" />
      <directionalLight position={[135, 92, 125]} intensity={1.05} color="#fff8f2" />
      <Bed visible={grid} />
      {model && (
        <RenderPart
          key={model.part.id}
          part={model.part}
          geometry={model.geometry}
          mode={mode}
          material={material}
          stress={stress}
          heat={heat}
        />
      )}
      <Projector dimensions={dims} refs={refs} show={dimensions && !!model} />
    </Canvas>
  );
}
