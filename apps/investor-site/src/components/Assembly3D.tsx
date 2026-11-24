import { OrbitControls, RoundedBox } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useRef, useState } from "react";
import { WebGLGuard, usePrefersReducedMotion } from "./webgl";
import * as THREE from "three";

/**
 * Vista explosionada del gabinete Guardian propuesto. Las capas siguen el orden de armado.
 * Es un esquema conceptual: la BOM se aprueba en el Sprint H0 y la disposición física no se
 * congela hasta la revisión eléctrica y la inspección del camión (H5).
 */

interface Layer {
  readonly name: string;
  readonly detail: string;
  readonly size: [number, number, number];
  readonly color: string;
  readonly emissive?: string;
}

export const LAYERS: readonly Layer[] = [
  {
    name: "Base del gabinete",
    detail: "Carcasa metálica con interruptor de tamper y entradas de arnés",
    size: [4.4, 0.35, 3.0],
    color: "#3a4a5e",
  },
  {
    name: "Batería de respaldo y BMS",
    detail: "Pensada para mantener el equipo con el camión apagado; la autonomía se mide en banco (F2-06)",
    size: [3.2, 0.55, 1.6],
    color: "#c49a6c",
  },
  {
    name: "Fuente DC-DC automotriz",
    detail: "Protección contra load dump y transitorios, fusibles",
    size: [2.2, 0.4, 1.3],
    color: "#5f6f82",
  },
  {
    name: "Placa de E/S aislada + ESP32-S3",
    detail: "Optoacopladores, antirrebote y supervisión de líneas",
    size: [3.4, 0.14, 2.2],
    color: "#1f6b62",
    emissive: "#9ed0b1",
  },
  {
    name: "Raspberry Pi 5 + RTC + elemento seguro",
    detail: "El núcleo de decisión; las llaves irán en el elemento seguro, no en el disco",
    size: [2.6, 0.18, 1.8],
    color: "#2f7a52",
    emissive: "#9ed0b1",
  },
  { name: "SSD de datos", detail: "Journal y clips (cifrado previsto en el Sprint 7)", size: [1.6, 0.16, 0.9], color: "#202a36" },
  {
    name: "Módem LTE y GNSS",
    detail: "O datos del Teltonika, según su modelo",
    size: [1.5, 0.16, 1.0],
    color: "#4b5a6d",
  },
  {
    name: "Tapa con sensor de apertura",
    detail: "Abrirla genera un evento de tamper",
    size: [4.4, 0.18, 3.0],
    color: "#2b394b",
  },
];

const GAP = 0.95;

function Stack({ explode, focus, instant }: { explode: number; focus: number | null; instant: boolean }) {
  const group = useRef<THREE.Group>(null);
  const targets = useRef(LAYERS.map(() => 0));
  const current = useRef(LAYERS.map(() => 0));
  const meshes = useRef<(THREE.Group | null)[]>([]);

  let base = 0;
  const closed: number[] = LAYERS.map((l) => {
    const y = base + l.size[1] / 2;
    base += l.size[1] + 0.04;
    return y;
  });

  useFrame((_, delta) => {
    LAYERS.forEach((_l, i) => {
      targets.current[i] = (closed[i] ?? 0) + explode * i * GAP;
      const c = current.current[i] ?? 0;
      const next = c + ((targets.current[i] ?? 0) - c) * (instant ? 1 : Math.min(1, delta * 6));
      current.current[i] = next;
      const m = meshes.current[i];
      if (m) m.position.y = next;
    });
  });

  return (
    <group ref={group} position={[0, -2.6, 0]}>
      {LAYERS.map((l, i) => {
        const active = focus === i;
        return (
          <group
            key={l.name}
            ref={(el) => {
              meshes.current[i] = el;
            }}
          >
            <RoundedBox args={l.size} radius={Math.min(0.06, l.size[1] / 2.5)} smoothness={3} castShadow>
              <meshStandardMaterial
                color={l.color}
                metalness={0.45}
                roughness={0.45}
                emissive={active ? "#a7b0f4" : (l.emissive ?? "#000000")}
                emissiveIntensity={active ? 0.55 : l.emissive ? 0.12 : 0}
                transparent={i === LAYERS.length - 1}
                opacity={i === LAYERS.length - 1 ? 0.85 : 1}
              />
            </RoundedBox>
          </group>
        );
      })}
    </group>
  );
}

export default function Assembly3D() {
  const [explode, setExplode] = useState(0.75);
  const [selected, setSelected] = useState<number | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [paused, setPaused] = useState(false);
  const reduced = usePrefersReducedMotion();
  const rotating = !reduced && !paused;
  const focus = hover ?? selected;

  return (
    <div className="asm">
      <div className="asm-stage">
        <WebGLGuard
          fallback={
            <p className="asm-fallback">
              Este navegador no puede mostrar la vista 3D. La lista describe las mismas capas en el orden de armado.
            </p>
          }
        >
          <Canvas
            shadows
            dpr={[1, 1.75]}
            camera={{ position: [7.5, 5.5, 8.5], fov: 38 }}
            role="img"
            aria-label="Vista 3D del gabinete Guardian; arrastre para girar"
          >
            <color attach="background" args={["#10131c"]} />
            <hemisphereLight args={["#9aa6d6", "#0b0e15", 0.9]} />
            <directionalLight position={[6, 10, 6]} intensity={1.6} castShadow />
            <pointLight position={[-6, 3, -4]} intensity={30} color="#a7b0f4" distance={20} />
            <Stack explode={explode} focus={focus} instant={reduced} />
            <OrbitControls
              enablePan={false}
              enableZoom={false}
              autoRotate={rotating}
              autoRotateSpeed={0.6}
              minPolarAngle={0.5}
              maxPolarAngle={1.45}
            />
          </Canvas>
        </WebGLGuard>
        <div className="asm-slider">
          <label htmlFor="asm-explode">Separar capas</label>
          <input
            id="asm-explode"
            type="range"
            min={0}
            max={1}
            step={0.01}
            value={explode}
            onChange={(e) => setExplode(Number(e.target.value))}
          />
          {reduced ? null : (
            <button type="button" className="asm-pause" aria-pressed={paused} onClick={() => setPaused(!paused)}>
              {paused ? "Reanudar giro" : "Pausar giro"}
            </button>
          )}
        </div>
      </div>
      <ol className="asm-list">
        {LAYERS.map((l, i) => (
          <li key={l.name}>
            <button
              type="button"
              aria-pressed={selected === i}
              data-highlight={focus === i}
              onClick={() => setSelected(selected === i ? null : i)}
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(i)}
              onBlur={() => setHover(null)}
            >
              <span className="asm-n data">{i + 1}</span>
              <span>
                <strong>{l.name}</strong>
                <span className="muted">{l.detail}</span>
              </span>
            </button>
          </li>
        ))}
      </ol>
      <style>{`
        .asm { display: grid; gap: 1.5rem; grid-template-columns: minmax(0, 1fr); }
        @media (min-width: 900px) { .asm { grid-template-columns: minmax(0, 7fr) minmax(0, 5fr); align-items: start; } }
        .asm-stage { position: relative; aspect-ratio: 4 / 3.4; max-width: 100%; border-radius: var(--radius-m); overflow: hidden; border: 1px solid var(--asphalt-line); background: var(--asphalt); touch-action: pan-y; }
        .asm-slider { position: absolute; left: 1rem; right: 1rem; bottom: 1rem; display: flex; gap: .75rem; align-items: center; padding: .5rem .8rem; border-radius: var(--radius-s); background: var(--night-86); font-size: var(--step--1); }
        .asm-slider input { flex: 1; min-width: 0; accent-color: var(--marking); min-height: 32px; }
        .asm-pause { font: inherit; font-size: var(--step--1); min-height: 32px; padding: .3rem .7rem; border-radius: var(--radius-s); border: 1px solid var(--asphalt-line); background: var(--asphalt-raised); color: var(--fog); cursor: pointer; white-space: nowrap; }
        .asm-pause[aria-pressed="true"] { border-color: var(--marking); }
        .asm-fallback { position: absolute; inset: 0; display: grid; place-items: center; padding: 2rem; margin: 0; text-align: center; color: var(--fog-dim); }
        .asm-list { list-style: none; margin: 0; padding: 0; display: grid; gap: .25rem; }
        .asm-list button { width: 100%; display: grid; grid-template-columns: 2rem minmax(0, 1fr); gap: .75rem; text-align: left; padding: .6rem .7rem; background: none; border: 1px solid transparent; border-radius: var(--radius-s); color: var(--fog); font: inherit; cursor: pointer; }
        .asm-list button:hover, .asm-list button[data-highlight="true"], .asm-list button[aria-pressed="true"] { border-color: var(--asphalt-line); background: var(--asphalt-raised); }
        .asm-list strong { display: block; font-weight: 650; }
        .asm-list .muted { display: block; font-size: var(--step--1); line-height: 1.45; }
        .asm-n { color: var(--marking); font-size: var(--step-1); line-height: 1.2; }
      `}</style>
    </div>
  );
}
