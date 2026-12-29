"use client";
import { useThree } from "@react-three/fiber";

// Local plane coordinates are millimetres. Analytic antialiasing and adaptive
// subdivision avoid hundreds of grid meshes and keep line weights stable.
const vertex = `
varying vec2 coord;
void main() {
  coord=position.xy;
  gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);
}`;
const fragment = `
varying vec2 coord;
float lines(vec2 p,vec2 footprint,float spacing,float strength) {
  vec2 d=abs(fract(p/spacing+.5)-.5)*spacing/max(footprint,vec2(.0001));
  return (1.-smoothstep(0.,strength,min(d.x,d.y)))*(1.-smoothstep(.22,.65,max(footprint.x,footprint.y)/spacing));
}
void main(){
  vec2 p=coord;
  vec2 fw=fwidth(p);
  float edge=max(abs(p.x),abs(p.y));
  float outside=1.-smoothstep(127.7,128.3,edge);
  float fade=1.-smoothstep(94.,245.,length(p));
  float major=lines(p,fw,50.,1.05);
  float mid=lines(p,fw,10.,.86);
  float minor=lines(p,fw,2.,.70);
  float border=1.-smoothstep(0.,1.3,abs(edge-128.)/max(max(fw.x,fw.y),.0001));
  float crossX=1.-smoothstep(0.,1.,abs(p.x)/max(fw.x,.001));
  float crossY=1.-smoothstep(0.,1.,abs(p.y)/max(fw.y,.001));
  vec3 ink=vec3(.365,.437,.524);
  float opacity=(mid*.30+major*.22+minor*.075)*(.17+.83*outside);
  opacity+=border*.4+outside*.075;
  opacity+=.14*(crossX+crossY)*outside;
  vec3 color=mix(vec3(.16,.205,.266),ink,smoothstep(.03,.22,opacity));
  gl_FragColor=vec4(color,clamp(opacity*fade,0.,.64));
}`;
export function Bed({ visible }: { visible: boolean }) {
  const reduced = useThree((state) => state.viewport.dpr < state.viewport.initialDpr * 0.7);
  return (
    <group>
      {visible && (
        <mesh rotation-x={-Math.PI / 2} position-y={-0.19} renderOrder={-4}>
          <planeGeometry args={[550, 550]} />
          <shaderMaterial
            vertexShader={vertex}
            fragmentShader={fragment}
            transparent
            depthWrite={false}
            toneMapped={false}
          />
        </mesh>
      )}
      <mesh visible={!reduced} rotation-x={-Math.PI / 2} receiveShadow position-y={-0.09} renderOrder={-3}>
        <planeGeometry args={[256, 256]} />
        <shadowMaterial opacity={0.32} transparent depthWrite={false} />
      </mesh>
    </group>
  );
}
