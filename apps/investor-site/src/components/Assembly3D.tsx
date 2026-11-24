import { Html, OrbitControls } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { WebGLGuard, usePrefersReducedMotion } from "./webgl";
import { ASSEMBLY_LAYERS } from "../data/content";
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

/** Huella, alto y modelo de cada capa, en el orden de ASSEMBLY_LAYERS (src/data/content.ts). */
const SHAPES: readonly Pick<Layer, "size" | "model">[] = [
  { size: [4.6, 0.55, 3.0], model: () => <BaseTray /> },
  { size: [3.4, 0.8, 1.6], model: () => <Battery /> },
  { size: [3.0, 0.55, 1.4], model: () => <DcDc /> },
  { size: [3.4, 0.3, 2.2], model: (live) => <IoBoard live={live} /> },
  { size: [2.7, 0.45, 1.8], model: (live) => <Pi5 live={live} /> },
  { size: [1.7, 0.12, 0.9], model: () => <Ssd /> },
  { size: [1.6, 1.3, 1.05], model: (live) => <Modem live={live} /> },
  { size: [4.4, 0.12, 3.0], model: () => <Lid /> },
];

export const LAYERS: readonly Layer[] = ASSEMBLY_LAYERS.map((l, i) => ({ ...l, ...SHAPES[i]! }));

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
    </div>
  );
}
