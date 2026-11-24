import { Html, OrbitControls } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { WebGLGuard, usePrefersReducedMotion } from "./webgl";
import * as THREE from "three";
import { BaseTray, Battery, DcDc, IoBoard, Lid, Modem, Pi5, Ssd } from "./asm-parts";

/**
 * Vista explosionada del gabinete Guardian propuesto. Las capas siguen el orden de armado.
 * Es un esquema conceptual: la BOM se aprueba en el Sprint H0 y la disposición física no se
 * congela hasta la revisión eléctrica y la inspección del camión (H5).
 */

interface Layer {
  readonly name: string;
  readonly detail: string;
  /** Huella y alto de la pieza, para apilarla y para el contorno de resaltado. */
  readonly size: [number, number, number];
  readonly model: (live: boolean) => ReactNode;
}

export const LAYERS: readonly Layer[] = [
  { name: "Base del gabinete", detail: "Carcasa metálica con interruptor de tamper y entradas de arnés", size: [4.6, 0.55, 3.0], model: () => <BaseTray /> },
  { name: "Batería de respaldo y BMS", detail: "Pensada para mantener el equipo con el camión apagado; la autonomía se mide en banco (F2-06)", size: [3.4, 0.8, 1.6], model: () => <Battery /> },
  { name: "Fuente DC-DC automotriz", detail: "Protección contra load dump y transitorios, fusibles", size: [3.0, 0.55, 1.4], model: () => <DcDc /> },
  { name: "Placa de E/S aislada + ESP32-S3", detail: "Optoacopladores, antirrebote y supervisión de líneas", size: [3.4, 0.3, 2.2], model: (live) => <IoBoard live={live} /> },
  { name: "Raspberry Pi 5 + RTC + elemento seguro", detail: "El núcleo de decisión; las llaves irán en el elemento seguro, no en el disco", size: [2.7, 0.45, 1.8], model: (live) => <Pi5 live={live} /> },
  { name: "SSD de datos", detail: "Journal y clips (cifrado previsto en el Sprint 7)", size: [1.7, 0.12, 0.9], model: () => <Ssd /> },
  { name: "Módem LTE y GNSS", detail: "O datos del Teltonika, según su modelo", size: [1.6, 1.3, 1.05], model: (live) => <Modem live={live} /> },
  { name: "Tapa con sensor de apertura", detail: "Abrirla genera un evento de tamper", size: [4.4, 0.12, 3.0], model: () => <Lid /> },
];

const GAP = 0.95;

function Outline({ size }: { size: [number, number, number] }) {
  const geo = useMemo(() => new THREE.EdgesGeometry(new THREE.BoxGeometry(size[0] + 0.2, size[1] + 0.2, size[2] + 0.2)), [size]);
  return (
    <lineSegments geometry={geo} position={[0, size[1] / 2, 0]}>
      <lineBasicMaterial color="#a7b0f4" />
    </lineSegments>
  );
}

interface StackProps {
  readonly explode: number;
  readonly focus: number | null;
  readonly instant: boolean;
  readonly live: boolean;
  readonly onHover: (i: number | null) => void;
  readonly onPick: (i: number) => void;
}

function Stack({ explode, focus, instant, live, onHover, onPick }: StackProps) {
  const current = useRef(LAYERS.map(() => 0));
  const meshes = useRef<(THREE.Group | null)[]>([]);

  // Cerrado, cada pieza se apoya sobre la anterior; al separar, sube en proporción a su orden de armado.
  let base = 0;
  const closed: number[] = LAYERS.map((l) => {
    const y = base;
    base += l.size[1] * 0.55;
    return y;
  });

  useFrame((_, delta) => {
    LAYERS.forEach((_l, i) => {
      const target = (closed[i] ?? 0) + explode * i * GAP;
      const c = current.current[i] ?? 0;
      const next = c + (target - c) * (instant ? 1 : Math.min(1, delta * 6));
      current.current[i] = next;
      const m = meshes.current[i];
      if (m) m.position.y = next;
    });
  });

  return (
    <group position={[0, -3, 0]}>
      {LAYERS.map((l, i) => (
        <group
          key={l.name}
          ref={(el) => {
            meshes.current[i] = el;
          }}
          onPointerOver={(e) => {
            e.stopPropagation();
            onHover(i);
          }}
          onPointerOut={() => onHover(null)}
          onClick={(e) => {
            e.stopPropagation();
            onPick(i);
          }}
        >
          {l.model(live)}
          {focus === i && <Outline size={l.size} />}
          {explode > 0.35 && (
            <Html position={[l.size[0] / 2 + 0.45, l.size[1] / 2, 0]} center zIndexRange={[5, 0]}>
              <span className="asm-tag" data-on={focus === i} aria-hidden="true">
                {i + 1}
                {focus === i && <span className="asm-tag-name">{l.name}</span>}
              </span>
            </Html>
          )}
        </group>
      ))}
    </group>
  );
}

export default function Assembly3D() {
  const [explode, setExplode] = useState(0.75);
  const [selected, setSelected] = useState<number | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const [paused, setPaused] = useState(false);
  const reduced = usePrefersReducedMotion();
  // Si la pausa de la página se pulsó antes de que cargara la escena, se respeta (ADV-0014-99, como ADV-0014-70).
  const [pagePaused, setPagePaused] = useState(() => typeof document !== "undefined" && document.documentElement.hasAttribute("data-motion-paused"));
  useEffect(() => {
    const onMotion = (e: Event) => setPagePaused(Boolean((e as CustomEvent<{ paused: boolean }>).detail?.paused));
    window.addEventListener("guardian:hero-motion", onMotion);
    return () => window.removeEventListener("guardian:hero-motion", onMotion);
  }, []);
  const rotating = !reduced && !paused && !pagePaused;
  const focus = hover ?? selected;
  // Fuera de pantalla la escena no dibuja: libera la GPU para la escena de fondo y el resto de la página.
  const stage = useRef<HTMLDivElement>(null);
  const [onScreen, setOnScreen] = useState(true);
  useEffect(() => {
    const el = stage.current;
    if (!el || !("IntersectionObserver" in window)) return;
    const io = new IntersectionObserver(([e]) => setOnScreen(Boolean(e?.isIntersecting)), { rootMargin: "120px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  return (
    <div className="asm">
      <div className="asm-stage" ref={stage}>
        <WebGLGuard
          fallback={
            <p className="asm-fallback">
              Este navegador no puede mostrar la vista 3D. La lista describe las mismas capas en el orden de armado.
            </p>
          }
        >
          <Canvas
            frameloop={onScreen ? "always" : "never"}
            dpr={[1, 1.75]}
            camera={{ position: [6.8, 5.4, 7.8], fov: 40 }}
            role="img"
            aria-label="Vista 3D del gabinete Guardian con sus ocho piezas; arrastre para girar"
          >
            <color attach="background" args={["#10131c"]} />
            <hemisphereLight args={["#9aa6d6", "#0b0e15", 0.9]} />
            <directionalLight position={[6, 10, 6]} intensity={1.8} />
            <pointLight position={[-6, 3, -4]} intensity={30} color="#a7b0f4" distance={20} />
            <Stack explode={explode} focus={focus} instant={reduced} live={rotating} onHover={setHover} onPick={(i) => setSelected(selected === i ? null : i)} />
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
        .asm-tag { display: inline-flex; align-items: center; gap: .4rem; padding: .15rem .5rem; border-radius: 999px; background: var(--night-86); border: 1px solid var(--asphalt-line); color: var(--marking); font-size: .75rem; font-weight: 700; white-space: nowrap; pointer-events: none; }
        .asm-tag[data-on="true"] { border-color: var(--marking); color: var(--fog); }
        .asm-tag-name { font-weight: 600; }
      `}</style>
    </div>
  );
}
