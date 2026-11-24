import { Canvas, useFrame, useThree } from "@react-three/fiber";
import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type MutableRefObject,
} from "react";
import * as THREE from "three";
import { WebGLGuard, usePrefersReducedMotion } from "./webgl";
import {
  SHOTS,
  chapterProgress,
  monotonicAnchors,
  shotAt,
  type ShotFx,
} from "../lib/journey";

/**
 * Escena de fondo de todo el sitio: un tractocamión avanza de noche y la cámara viaja con el scroll.
 * En cada capítulo la escena explica una idea: el camión se vuelve holograma para ver los sensores,
 * una cúpula muestra que todo se decide dentro del vehículo, los datos suben a la nube y al operador
 * (y ninguna flecha vuelve), el gabinete sale de la cabina y se separa en capas, y tres arcos sobre
 * la vía marcan los MVP. El guion de cámara está en src/lib/journey.ts. Todo se dibuja con primitivas:
 * no se carga ningún modelo, textura ni fuente externa.
 */

const NIGHT = "#10131c";
const HOLO = "#a7b0f4";
const APRICOT = "#f4c08e";
const SAGE = "#9ed0b1";

/** Evento que emite el botón "Pausar animación" de la portada (index.astro). */
export const HERO_MOTION_EVENT = "guardian:hero-motion";

/** false con movimiento reducido o cuando el visitante pausa la escena (WCAG 2.2.2). */
const MotionContext = createContext(true);

const FX_START: ShotFx = { holo: 0, explode: 0, beams: 0, dome: 0, gates: 0 };
const FxContext = createContext<MutableRefObject<ShotFx>>({ current: FX_START });

/* ---------- Materiales ---------- */

const HOLO_VERTEX = /* glsl */ `
  varying vec3 vNormal;
  varying vec3 vView;
  varying float vY;
  void main() {
    vec4 world = modelMatrix * vec4(position, 1.0);
    vY = world.y;
    vec4 mv = viewMatrix * world;
    vView = normalize(-mv.xyz);
    vNormal = normalize(normalMatrix * normal);
    gl_Position = projectionMatrix * mv;
  }
`;

const HOLO_FRAGMENT = /* glsl */ `
  uniform vec3 uColor;
  uniform float uOpacity;
  uniform float uTime;
  varying vec3 vNormal;
  varying vec3 vView;
  varying float vY;
  void main() {
    float rim = pow(1.0 - abs(dot(normalize(vNormal), normalize(vView))), 2.2);
    float lines = step(0.9, fract(vY * 7.0 - uTime * 0.55));
    float a = (rim * 0.95 + lines * 0.22 + 0.05) * uOpacity;
    gl_FragColor = vec4(uColor * (0.55 + rim), a);
  }
`;

function makeHoloMaterial(color: string) {
  return new THREE.ShaderMaterial({
    vertexShader: HOLO_VERTEX,
    fragmentShader: HOLO_FRAGMENT,
    uniforms: {
      uColor: { value: new THREE.Color(color) },
      uOpacity: { value: 0 },
      uTime: { value: 0 },
    },
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
}

/** Textura de brillo radial dibujada en un canvas: sirve de "bloom" barato para luces y sensores. */
function useGlowTexture() {
  return useMemo(() => {
    const c = document.createElement("canvas");
    c.width = c.height = 64;
    const g = c.getContext("2d");
    if (g) {
      const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
      grad.addColorStop(0, "rgba(255,255,255,1)");
      grad.addColorStop(0.25, "rgba(255,255,255,0.55)");
      grad.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = grad;
      g.fillRect(0, 0, 64, 64);
    }
    const t = new THREE.CanvasTexture(c);
    t.colorSpace = THREE.SRGBColorSpace;
    return t;
  }, []);
}

/* ---------- Vía ---------- */

const GRID_FRAGMENT = /* glsl */ `
  uniform vec3 uColor;
  uniform float uOffset;
  varying vec2 vXZ;
  void main() {
    vec2 p = vec2(vXZ.x + uOffset, vXZ.y);
    vec2 g = abs(fract(p / 4.0 - 0.5) - 0.5) / fwidth(p / 4.0);
    float line = 1.0 - min(min(g.x, g.y), 1.0);
    float fade = 1.0 - smoothstep(18.0, 70.0, length(vXZ));
    float road = 1.0 - step(7.0, abs(vXZ.y));
    gl_FragColor = vec4(uColor, line * fade * 0.28 * (1.0 - road * 0.7));
  }
`;
const GRID_VERTEX = /* glsl */ `
  varying vec2 vXZ;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vXZ = w.xz;
    gl_Position = projectionMatrix * viewMatrix * w;
  }
`;

function Road() {
  const moving = useContext(MotionContext);
  const dashes = useRef<THREE.InstancedMesh>(null);
  const pylons = useRef<THREE.InstancedMesh>(null);
  const DASHES = 30;
  const PYLONS = 32;
  const spacing = 6;
  const offset = useRef(0);
  const dummy = useMemo(() => new THREE.Object3D(), []);
  const grid = useMemo(
    () =>
      new THREE.ShaderMaterial({
        vertexShader: GRID_VERTEX,
        fragmentShader: GRID_FRAGMENT,
        uniforms: { uColor: { value: new THREE.Color(HOLO) }, uOffset: { value: 0 } },
        transparent: true,
        depthWrite: false,
      }),
    [],
  );

  useFrame((_, delta) => {
    if (moving) offset.current = (offset.current + delta * 14) % 24;
    const z0 = offset.current % spacing;
    grid.uniforms.uOffset!.value = offset.current;
    if (dashes.current) {
      for (let i = 0; i < DASHES; i++) {
        dummy.position.set(-80 + i * spacing + z0, 0.011, 0);
        dummy.updateMatrix();
        dashes.current.setMatrixAt(i, dummy.matrix);
      }
      dashes.current.instanceMatrix.needsUpdate = true;
    }
    if (pylons.current) {
      for (let i = 0; i < PYLONS; i++) {
        const side = i % 2 === 0 ? 1 : -1;
        dummy.position.set(-80 + Math.floor(i / 2) * 11 + ((offset.current * 11) / 24) % 11, 0.7, side * 7.4);
        dummy.updateMatrix();
        pylons.current.setMatrixAt(i, dummy.matrix);
      }
      pylons.current.instanceMatrix.needsUpdate = true;
    }
  });

  return (
    <group>
      <mesh rotation-x={-Math.PI / 2}>
        <planeGeometry args={[220, 14]} />
        <meshStandardMaterial color="#161b27" roughness={0.6} metalness={0.3} />
      </mesh>
      <mesh rotation-x={-Math.PI / 2} position-y={-0.02}>
        <planeGeometry args={[220, 160]} />
        <meshStandardMaterial color="#0b0e15" roughness={1} />
      </mesh>
      <mesh rotation-x={-Math.PI / 2} position-y={0.005} material={grid}>
        <planeGeometry args={[220, 160]} />
      </mesh>
      {[-6.6, 6.6].map((z) => (
        <mesh key={z} rotation-x={-Math.PI / 2} position={[0, 0.012, z]}>
          <planeGeometry args={[220, 0.12]} />
          <meshBasicMaterial color={HOLO} toneMapped={false} transparent opacity={0.55} />
        </mesh>
      ))}
      <instancedMesh ref={dashes} args={[undefined, undefined, DASHES]}>
        <boxGeometry args={[3, 0.01, 0.16]} />
        <meshBasicMaterial color="#dfe3f5" toneMapped={false} />
      </instancedMesh>
      <instancedMesh ref={pylons} args={[undefined, undefined, PYLONS]}>
        <boxGeometry args={[0.08, 1.4, 0.08]} />
        <meshBasicMaterial color={HOLO} toneMapped={false} transparent opacity={0.75} />
      </instancedMesh>
    </group>
  );
}

/* ---------- Camión ---------- */

type MatKey = "paint" | "trim" | "chrome" | "glass" | "trailer";
interface Part {
  readonly geo: THREE.BufferGeometry;
  readonly pos: readonly [number, number, number];
  readonly rot?: readonly [number, number, number];
  readonly mat: MatKey;
}

const box = (w: number, h: number, d: number) => new THREE.BoxGeometry(w, h, d);
const cyl = (r: number, h: number, s = 18) => new THREE.CylinderGeometry(r, r, h, s);

/** El tractocamión de trompa larga, en piezas: se dibuja dos veces, sólido y como holograma. */
function useTruckParts(): readonly Part[] {
  return useMemo(() => {
    const parts: Part[] = [
      { geo: box(8.2, 0.35, 1.6), pos: [1.8, 0.75, 0], mat: "trim" },
      { geo: box(2.2, 1.25, 2.1), pos: [5.1, 1.55, 0], mat: "paint" },
      { geo: box(0.08, 1.0, 1.55), pos: [6.22, 1.45, 0], mat: "chrome" },
      { geo: box(1.5, 2.3, 2.4), pos: [3.35, 2.15, 0], mat: "paint" },
      { geo: box(0.1, 0.85, 2.1), pos: [4.06, 2.65, 0], mat: "glass" },
      { geo: box(1.4, 2.9, 2.4), pos: [1.95, 2.45, 0], mat: "paint" },
      { geo: box(12.5, 3.1, 2.5), pos: [-5.2, 2.55, 0], mat: "trailer" },
    ];
    for (const z of [-1.21, 1.21]) parts.push({ geo: box(0.9, 0.7, 0.02), pos: [3.45, 2.55, z], mat: "glass" });
    for (const z of [-1.3, 1.3]) parts.push({ geo: cyl(0.09, 3.6, 10), pos: [2.75, 2.9, z], mat: "chrome" });
    for (const z of [-1.0, 1.0]) parts.push({ geo: cyl(0.38, 1.3), pos: [3.3, 0.95, z], rot: [0, 0, Math.PI / 2], mat: "chrome" });
    for (const x of [5.0, 2.2, 0.95, -8.3, -9.55])
      for (const z of [-1.05, 1.05]) parts.push({ geo: cyl(0.55, 0.42, 22), pos: [x, 0.55, z], rot: [Math.PI / 2, 0, 0], mat: "trim" });
    return parts;
  }, []);
}

function Truck({ glow }: { glow: THREE.Texture }) {
  const moving = useContext(MotionContext);
  const fx = useContext(FxContext);
  const group = useRef<THREE.Group>(null);
  const parts = useTruckParts();
  const solid = useMemo<Record<MatKey, THREE.MeshStandardMaterial>>(
    () => ({
      paint: new THREE.MeshStandardMaterial({ color: "#e7eaf2", metalness: 0.2, roughness: 0.35, transparent: true }),
      trim: new THREE.MeshStandardMaterial({ color: "#262c3a", metalness: 0.6, roughness: 0.45, transparent: true }),
      chrome: new THREE.MeshStandardMaterial({ color: "#c7cdda", metalness: 1, roughness: 0.15, transparent: true }),
      glass: new THREE.MeshStandardMaterial({ color: "#0d1220", metalness: 0.9, roughness: 0.08, transparent: true }),
      trailer: new THREE.MeshStandardMaterial({ color: "#3a4362", metalness: 0.2, roughness: 0.55, transparent: true }),
    }),
    [],
  );
  const holo = useMemo(() => makeHoloMaterial(HOLO), []);
  const edgeMat = useMemo(
    () => new THREE.LineBasicMaterial({ color: HOLO, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending }),
    [],
  );
  const edges = useMemo(() => parts.map((p) => new THREE.EdgesGeometry(p.geo, 25)), [parts]);
  const elapsed = useRef(0);

  useFrame((_, delta) => {
    if (moving) elapsed.current += delta;
    const h = fx.current.holo;
    const solidOpacity = 1 - h * 0.92;
    for (const m of Object.values(solid)) {
      m.opacity = solidOpacity;
      m.depthWrite = solidOpacity > 0.95;
    }
    holo.uniforms.uOpacity!.value = h;
    holo.uniforms.uTime!.value = elapsed.current;
    edgeMat.opacity = 0.15 + h * 0.85;
    if (group.current) group.current.position.y = moving ? Math.sin(elapsed.current * 11) * 0.012 : 0;
  });

  return (
    <group ref={group}>
      {parts.map((p, i) => (
        <group key={i} position={p.pos as [number, number, number]} rotation={(p.rot ?? [0, 0, 0]) as [number, number, number]}>
          <mesh geometry={p.geo} material={solid[p.mat]} />
          <mesh geometry={p.geo} material={holo} />
          <lineSegments geometry={edges[i]!} material={edgeMat} />
        </group>
      ))}
      {/* Faros y pilotos */}
      {[-0.82, 0.82].map((z) => (
        <sprite key={`h${z}`} position={[6.3, 1.18, z]} scale={1.4}>
          <spriteMaterial map={glow} color="#fff3d8" transparent depthWrite={false} blending={THREE.AdditiveBlending} toneMapped={false} />
        </sprite>
      ))}
      {[-0.9, 0.9].map((z) => (
        <sprite key={`t${z}`} position={[-11.55, 1.2, z]} scale={0.8}>
          <spriteMaterial map={glow} color="#ff5a4a" transparent depthWrite={false} blending={THREE.AdditiveBlending} toneMapped={false} />
        </sprite>
      ))}
      <spotLight position={[6.4, 1.3, 0]} angle={0.5} penumbra={0.6} intensity={60} distance={30} color="#fff1cc" target-position={[20, 0, 0]} />
      <Sensors glow={glow} />
      <ScanPlane />
      {moving && [0, 1.2, 2.4].map((d) => <Pulse key={d} delay={d} />)}
    </group>
  );
}

/** Sensores de Guardian: puertas de cabina, cámara, gabinete y puertas del remolque. */
const SENSORS: readonly (readonly [number, number, number])[] = [
  [3.35, 1.7, 1.25],
  [3.35, 1.7, -1.25],
  [4.12, 3.05, 0.6],
  [2.4, 1.35, 1.25],
  [-11.55, 2.2, 0.7],
  [-11.55, 2.2, -0.7],
];

function Sensors({ glow }: { glow: THREE.Texture }) {
  const moving = useContext(MotionContext);
  const fx = useContext(FxContext);
  const refs = useRef<(THREE.Sprite | null)[]>([]);
  const elapsed = useRef(0);
  useFrame((_, delta) => {
    if (moving) elapsed.current += delta;
    const boost = 1 + fx.current.holo * 0.8 + fx.current.dome * 0.6;
    refs.current.forEach((s, i) => {
      if (!s) return;
      const beat = moving ? 0.35 * Math.max(0, Math.sin(elapsed.current * 2.4 + i * 0.6)) : 0;
      s.scale.setScalar(0.75 * boost * (1 + beat));
    });
  });
  return (
    <>
      {SENSORS.map((p, i) => (
        <sprite key={i} ref={(el) => void (refs.current[i] = el)} position={p as [number, number, number]} scale={0.75}>
          <spriteMaterial map={glow} color={SAGE} transparent depthWrite={false} blending={THREE.AdditiveBlending} toneMapped={false} />
        </sprite>
      ))}
    </>
  );
}

/** Plano de escaneo que recorre el camión cuando se vuelve holograma. */
function ScanPlane() {
  const fx = useContext(FxContext);
  const moving = useContext(MotionContext);
  const ref = useRef<THREE.Mesh>(null);
  const mat = useRef<THREE.MeshBasicMaterial>(null);
  const elapsed = useRef(0);
  useFrame((_, delta) => {
    if (moving) elapsed.current += delta;
    const t = (elapsed.current * 0.22) % 1;
    if (ref.current) ref.current.position.x = -12 + t * 19;
    if (mat.current) mat.current.opacity = fx.current.holo * 0.22 * Math.sin(t * Math.PI);
  });
  return (
    <mesh ref={ref} position={[0, 2.2, 0]} rotation-y={Math.PI / 2}>
      <planeGeometry args={[3.4, 4.6]} />
      <meshBasicMaterial ref={mat} color={HOLO} transparent opacity={0} depthWrite={false} blending={THREE.AdditiveBlending} side={THREE.DoubleSide} toneMapped={false} />
    </mesh>
  );
}

function Pulse({ delay }: { delay: number }) {
  const ref = useRef<THREE.Mesh>(null);
  const mat = useRef<THREE.MeshBasicMaterial>(null);
  const fx = useContext(FxContext);
  const elapsed = useRef(delay);
  useFrame((_, delta) => {
    elapsed.current += delta;
    const t = (elapsed.current % 3.6) / 3.6;
    if (ref.current) ref.current.scale.setScalar(0.4 + t * 9);
    if (mat.current) mat.current.opacity = (0.45 + fx.current.dome * 0.4) * (1 - t);
  });
  return (
    <mesh ref={ref} position={[2.4, 0.05, 0]} rotation-x={-Math.PI / 2}>
      <ringGeometry args={[0.96, 1, 64]} />
      <meshBasicMaterial ref={mat} color={SAGE} transparent opacity={0.4} toneMapped={false} side={THREE.DoubleSide} depthWrite={false} />
    </mesh>
  );
}

/* ---------- Capítulos ---------- */

/** Cúpula de sensores: todo se decide dentro de este perímetro, sin la nube. */
function Dome() {
  const fx = useContext(FxContext);
  const moving = useContext(MotionContext);
  const group = useRef<THREE.Group>(null);
  const mat = useMemo(
    () => new THREE.LineBasicMaterial({ color: SAGE, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending }),
    [],
  );
  const geo = useMemo(() => new THREE.WireframeGeometry(new THREE.SphereGeometry(9.5, 28, 12, 0, Math.PI * 2, 0, Math.PI / 2)), []);
  useFrame((_, delta) => {
    const d = fx.current.dome;
    mat.opacity = d * 0.32;
    if (group.current) {
      group.current.visible = d > 0.01;
      group.current.scale.setScalar(0.85 + d * 0.15);
      if (moving) group.current.rotation.y += delta * 0.05;
    }
  });
  return (
    <group ref={group} position={[-2.5, 0, 0]}>
      <lineSegments geometry={geo} material={mat} />
    </group>
  );
}

/** Gabinete Guardian en capas: sale de la cabina y se separa, de la base a la tapa. */
const LAYERS = [
  { w: 1.5, h: 0.12, d: 1.0, color: HOLO },
  { w: 1.3, h: 0.18, d: 0.8, color: APRICOT },
  { w: 1.1, h: 0.14, d: 0.75, color: SAGE },
  { w: 1.2, h: 0.2, d: 0.8, color: HOLO },
  { w: 1.5, h: 0.1, d: 1.0, color: HOLO },
] as const;

function Cabinet() {
  const fx = useContext(FxContext);
  const moving = useContext(MotionContext);
  const group = useRef<THREE.Group>(null);
  const layerRefs = useRef<(THREE.Group | null)[]>([]);
  const mats = useMemo(() => LAYERS.map((l) => makeHoloMaterial(l.color)), []);
  const lines = useMemo(
    () => LAYERS.map((l) => new THREE.LineBasicMaterial({ color: l.color, transparent: true, opacity: 0, depthWrite: false })),
    [],
  );
  const geos = useMemo(() => LAYERS.map((l) => new THREE.BoxGeometry(l.w, l.h, l.d)), []);
  const edges = useMemo(() => geos.map((g) => new THREE.EdgesGeometry(g)), [geos]);
  const elapsed = useRef(0);
  useFrame((_, delta) => {
    if (moving) elapsed.current += delta;
    const e = fx.current.explode;
    const visible = Math.min(1, e * 3);
    if (group.current) {
      group.current.visible = e > 0.01;
      group.current.position.y = 1.35 + e * 3.2;
      group.current.scale.setScalar(1 + e * 0.6);
      group.current.rotation.y = moving ? elapsed.current * 0.25 : 0.5;
    }
    layerRefs.current.forEach((g, i) => {
      if (g) g.position.y = i * (0.2 + e * 0.5);
    });
    mats.forEach((m) => {
      m.uniforms.uOpacity!.value = visible;
      m.uniforms.uTime!.value = elapsed.current;
    });
    lines.forEach((m) => (m.opacity = visible));
  });
  return (
    <group ref={group} position={[2.4, 1.35, 0]}>
      {LAYERS.map((_, i) => (
        <group key={i} ref={(el) => void (layerRefs.current[i] = el)}>
          <mesh geometry={geos[i]!} material={mats[i]!} />
          <lineSegments geometry={edges[i]!} material={lines[i]!} />
        </group>
      ))}
    </group>
  );
}

/** Datos del camión a la nube y al operador. La escena muestra lo que sube; nada de lo que baja actúa sobre el vehículo. */
function Beams({ glow }: { glow: THREE.Texture }) {
  const fx = useContext(FxContext);
  const moving = useContext(MotionContext);
  const curves = useMemo(
    () => [
      new THREE.QuadraticBezierCurve3(new THREE.Vector3(3.3, 3.4, 0), new THREE.Vector3(3, 12, -1), new THREE.Vector3(8, 14, -5)),
      new THREE.QuadraticBezierCurve3(new THREE.Vector3(8, 14, -5), new THREE.Vector3(14, 16, -6), new THREE.Vector3(18, 10, -9)),
    ],
    [],
  );
  const lineGeos = useMemo(() => curves.map((c) => new THREE.BufferGeometry().setFromPoints(c.getPoints(48))), [curves]);
  const lineMat = useMemo(
    () => new THREE.LineDashedMaterial({ color: HOLO, dashSize: 0.4, gapSize: 0.3, transparent: true, opacity: 0, depthWrite: false }),
    [],
  );
  const lineObjs = useMemo(
    () =>
      lineGeos.map((g) => {
        const l = new THREE.Line(g, lineMat);
        l.computeLineDistances();
        return l;
      }),
    [lineGeos, lineMat],
  );
  const packets = useRef<(THREE.Sprite | null)[]>([]);
  const nodes = useRef<THREE.Group>(null);
  const nodeMat = useMemo(() => makeHoloMaterial(HOLO), []);
  const elapsed = useRef(0);
  const COUNT = 6;
  useFrame((_, delta) => {
    if (moving) elapsed.current += delta;
    const b = fx.current.beams;
    lineMat.opacity = b * 0.8;
    nodeMat.uniforms.uOpacity!.value = b;
    nodeMat.uniforms.uTime!.value = elapsed.current;
    if (nodes.current) {
      nodes.current.visible = b > 0.01;
      nodes.current.children[0]!.rotation.y = elapsed.current * 0.4;
    }
    packets.current.forEach((s, i) => {
      if (!s) return;
      const raw = (elapsed.current * 0.18 + i / COUNT) % 2;
      const curve = curves[raw < 1 ? 0 : 1]!;
      curve.getPoint(raw % 1, s.position);
      (s.material as THREE.SpriteMaterial).opacity = b;
    });
  });
  return (
    <group>
      {lineObjs.map((l, i) => (
        <primitive key={i} object={l} />
      ))}
      <group ref={nodes}>
        {/* Nube de prueba */}
        <mesh position={[8, 14, -5]} material={nodeMat}>
          <icosahedronGeometry args={[1.4, 1]} />
        </mesh>
        {/* Consola del operador */}
        <mesh position={[18, 10, -9]} rotation-y={-0.6} material={nodeMat}>
          <boxGeometry args={[3.2, 2, 0.12]} />
        </mesh>
      </group>
      {Array.from({ length: COUNT }, (_, i) => (
        <sprite key={i} ref={(el) => void (packets.current[i] = el)} scale={0.9}>
          <spriteMaterial map={glow} color={HOLO} transparent opacity={0} depthWrite={false} blending={THREE.AdditiveBlending} toneMapped={false} />
        </sprite>
      ))}
    </group>
  );
}

/** Tres arcos sobre la vía: MVP 1 (software, en curso), MVP 2 (banco) y MVP 3 (camión). */
function Gates() {
  const fx = useContext(FxContext);
  const group = useRef<THREE.Group>(null);
  const mats = useMemo(
    () =>
      [APRICOT, HOLO, HOLO].map(
        (c) => new THREE.MeshBasicMaterial({ color: c, transparent: true, opacity: 0, depthWrite: false, toneMapped: false, blending: THREE.AdditiveBlending }),
      ),
    [],
  );
  useFrame(() => {
    const g = fx.current.gates;
    if (group.current) group.current.visible = g > 0.01;
    mats.forEach((m, i) => (m.opacity = g * (i === 0 ? 0.95 : 0.55)));
  });
  return (
    <group ref={group}>
      {[16, 28, 40].map((x, i) => (
        <mesh key={x} position={[x, 0, 0]} rotation-y={Math.PI / 2} material={mats[i]!}>
          <torusGeometry args={[6.2, 0.06, 8, 64, Math.PI]} />
        </mesh>
      ))}
    </group>
  );
}

/** Polvo en suspensión: da profundidad a las tomas lejanas. */
function Dust() {
  const moving = useContext(MotionContext);
  const ref = useRef<THREE.Points>(null);
  const geo = useMemo(() => {
    const n = 700;
    const p = new Float32Array(n * 3);
    let seed = 7;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    for (let i = 0; i < n; i++) {
      p[i * 3] = (rnd() - 0.5) * 140;
      p[i * 3 + 1] = rnd() * 30;
      p[i * 3 + 2] = (rnd() - 0.5) * 90;
    }
    return new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(p, 3));
  }, []);
  useFrame((_, delta) => {
    if (moving && ref.current) ref.current.rotation.y += delta * 0.006;
  });
  return (
    <points ref={ref} geometry={geo}>
      <pointsMaterial color={HOLO} size={0.07} transparent opacity={0.5} depthWrite={false} />
    </points>
  );
}

/* ---------- Cámara ---------- */

/** Posiciones de scroll en las que cada toma queda completa. */
function measureAnchors(): number[] {
  const vh = window.innerHeight;
  return monotonicAnchors(
    SHOTS.map((s) => {
      const el = document.getElementById(s.id);
      return el ? el.getBoundingClientRect().top + window.scrollY - vh * 0.35 : 0;
    }),
  );
}

function CameraRig({ travel }: { travel: boolean }) {
  const moving = useContext(MotionContext);
  const fx = useContext(FxContext);
  const { camera, size, invalidate } = useThree();
  const pointer = useRef({ x: 0, y: 0 });
  const anchors = useRef<number[]>([0]);
  const scroll = useRef(0);
  const look = useRef(new THREE.Vector3(...SHOTS[0]!.target));
  const elapsed = useRef(0);
  const lastShot = useRef("");
  const lastCam = useRef("");

  useEffect(() => {
    const cam = camera as THREE.PerspectiveCamera;
    if (size.width >= 900) cam.setViewOffset(size.width, size.height, -size.width * 0.14, 0, size.width, size.height);
    // En pantallas angostas el texto va abajo: el camión sube al tercio superior.
    else cam.setViewOffset(size.width, size.height, 0, size.height * 0.22, size.width, size.height);
    cam.updateProjectionMatrix();
  }, [camera, size.width, size.height]);

  useEffect(() => {
    const measure = () => {
      anchors.current = measureAnchors();
      invalidate();
    };
    const onScroll = () => {
      scroll.current = window.scrollY;
      invalidate();
    };
    const onMove = (e: PointerEvent) => {
      pointer.current.x = e.clientX / window.innerWidth - 0.5;
      pointer.current.y = e.clientY / window.innerHeight - 0.5;
    };
    measure();
    onScroll();
    const ro = new ResizeObserver(measure);
    ro.observe(document.body);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      ro.disconnect();
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("pointermove", onMove);
    };
  }, [invalidate]);

  useFrame(({ camera }, delta) => {
    if (moving) elapsed.current += delta;
    // Con movimiento reducido la cámara no viaja: la escena queda en la toma de portada.
    const { index, t } = travel ? chapterProgress(anchors.current, scroll.current) : { index: 0, t: 0 };
    const shot = shotAt(SHOTS, index, t);
    // La toma vigente queda a la vista del DOM (data-shot) para que las pruebas E2E sigan el viaje.
    if (shot.id !== lastShot.current) {
      lastShot.current = shot.id;
      document.querySelector<HTMLElement>(".hero-canvas")?.setAttribute("data-shot", shot.id);
    }
    // Suavizado independiente de los cuadros por segundo; quieta (pausa o movimiento reducido) va directo.
    const k = moving ? 1 - Math.exp(-4 * delta) : 1;
    const f = fx.current;
    fx.current = {
      holo: f.holo + (shot.holo - f.holo) * k,
      explode: f.explode + (shot.explode - f.explode) * k,
      beams: f.beams + (shot.beams - f.beams) * k,
      dome: f.dome + (shot.dome - f.dome) * k,
      gates: f.gates + (shot.gates - f.gates) * k,
    };
    const sway = moving ? Math.sin(elapsed.current * 0.07) * 0.6 : 0;
    const px = moving ? pointer.current.x * 1.6 : 0;
    const py = moving ? pointer.current.y * 0.9 : 0;
    camera.position.x += (shot.camera[0] + sway + px - camera.position.x) * k;
    camera.position.y += (shot.camera[1] - py - camera.position.y) * k;
    camera.position.z += (shot.camera[2] + sway - camera.position.z) * k;
    look.current.x += (shot.target[0] - look.current.x) * k;
    look.current.y += (shot.target[1] - look.current.y) * k;
    look.current.z += (shot.target[2] - look.current.z) * k;
    camera.lookAt(look.current);
    // La posición de la cámara también queda a la vista, redondeada, para que un E2E compruebe que no se mueve
    // (movimiento reducido y pausa, ADV-0014-89). Solo se escribe cuando cambia.
    const cam = `${camera.position.x.toFixed(2)},${camera.position.y.toFixed(2)},${camera.position.z.toFixed(2)}`;
    if (cam !== lastCam.current) {
      lastCam.current = cam;
      document.querySelector<HTMLElement>(".hero-canvas")?.setAttribute("data-cam", cam);
    }
  });
  return null;
}

export default function JourneyScene() {
  const reduced = usePrefersReducedMotion();
  // Si el visitante pausó antes de que la escena cargara, el botón ya lo dice (ADV-0014-70).
  const [paused, setPaused] = useState(
    () => document.getElementById("hero-pause")?.getAttribute("aria-pressed") === "true",
  );
  useEffect(() => {
    const onToggle = (e: Event) => setPaused((e as CustomEvent<{ paused: boolean }>).detail.paused);
    window.addEventListener(HERO_MOTION_EVENT, onToggle);
    return () => window.removeEventListener(HERO_MOTION_EVENT, onToggle);
  }, []);
  const moving = !reduced && !paused;
  const fx = useRef<ShotFx>(FX_START);
  return (
    <MotionContext.Provider value={moving}>
      <FxContext.Provider value={fx}>
        <WebGLGuard fallback={null}>
          <Canvas
            frameloop={moving ? "always" : "demand"}
            dpr={[1, 1.5]}
            camera={{ position: [14.3, 6, 21.9], fov: 34, near: 0.5, far: 260 }}
            gl={{ antialias: false, powerPreference: "high-performance" }}
            aria-hidden="true"
          >
            <SceneContent travel={!reduced} />
          </Canvas>
        </WebGLGuard>
      </FxContext.Provider>
    </MotionContext.Provider>
  );
}

/**
 * Calidad adaptable: si el equipo no sostiene 30 cuadros por segundo, baja la resolución del lienzo
 * hasta un mínimo. Así un portátil modesto o un teléfono no se traban mientras se lee la página.
 * Solo mide con la escena en movimiento (cuadro a cuadro). Con pausa o movimiento reducido se dibuja a pedido y el
 * tiempo entre cuadros es tiempo de lectura, no lentitud (ADV-0014-87); por eso no se monta y se descartan los
 * saltos de más de 100 ms.
 */
function AdaptiveQuality() {
  const setDpr = useThree((s) => s.setDpr);
  const dpr = useRef(Math.min(window.devicePixelRatio, 1.5));
  const acc = useRef({ t: 0, n: 0 });
  useFrame((_, delta) => {
    if (delta > 0.1) return;
    const a = acc.current;
    a.t += delta;
    a.n += 1;
    if (a.n < 40) return;
    const fps = a.n / a.t;
    a.t = 0;
    a.n = 0;
    if (fps < 30 && dpr.current > 0.5) {
      dpr.current = Math.max(0.5, dpr.current * 0.6);
      setDpr(dpr.current);
    }
  });
  return null;
}

function SceneContent({ travel }: { travel: boolean }) {
  const glow = useGlowTexture();
  const moving = useContext(MotionContext);
  return (
    <>
      <color attach="background" args={[NIGHT]} />
      <fog attach="fog" args={[NIGHT, 30, 110]} />
      <hemisphereLight args={["#9aa6d6", "#141826", 1.3]} />
      <ambientLight intensity={0.3} />
      <directionalLight position={[-8, 14, 10]} intensity={2} color="#c9d0f0" />
      <pointLight position={[-14, 6, -10]} intensity={40} color={APRICOT} distance={34} />
      <Road />
      <Truck glow={glow} />
      <Dome />
      <Cabinet />
      <Beams glow={glow} />
      <Gates />
      <Dust />
      <CameraRig travel={travel} />
      {moving && <AdaptiveQuality />}
    </>
  );
}
