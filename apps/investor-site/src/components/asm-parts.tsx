import { RoundedBox } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useRef, type ReactNode } from "react";
import * as THREE from "three";

/**
 * Modelos de las piezas del gabinete, hechos con primitivas para que se reconozcan sin modelos externos:
 * placas con sus chips y conectores, celdas de batería, disipador con aletas, antenas. Son esquemas, no
 * réplicas de un producto concreto. Las medidas son relativas (1 unidad ≈ 2,5 cm).
 */

export const PART_COLORS = {
  pcbGreen: "#1d6b45",
  pcbBlue: "#1b3d73",
  pcbBlack: "#15181f",
  metal: "#9aa4b5",
  alu: "#b8c0cc",
  steel: "#3a4a5e",
  gold: "#d8b25a",
  chip: "#1b1d24",
  cell: "#2d5fa8",
  red: "#d9534f",
  terminal: "#2f8f5b",
  rubber: "#22262f",
} as const;

interface MatProps {
  readonly color: string;
  readonly metal?: number;
  readonly rough?: number;
  readonly glow?: string;
  readonly glowI?: number;
  readonly opacity?: number;
}

function Mat({ color, metal = 0.2, rough = 0.6, glow, glowI = 0, opacity }: MatProps) {
  return (
    <meshStandardMaterial
      color={color}
      metalness={metal}
      roughness={rough}
      emissive={glow ?? "#000000"}
      emissiveIntensity={glowI}
      transparent={opacity !== undefined}
      opacity={opacity ?? 1}
    />
  );
}

type V3 = [number, number, number];

function Box({ p, s, color, metal, rough, glow, glowI }: { p: V3; s: V3 } & MatProps) {
  return (
    <mesh position={p}>
      <boxGeometry args={s} />
      <Mat color={color} {...(metal !== undefined && { metal })} {...(rough !== undefined && { rough })} {...(glow !== undefined && { glow })} {...(glowI !== undefined && { glowI })} />
    </mesh>
  );
}

function Cyl({ p, r, h, color, rot, metal, rough }: { p: V3; r: number; h: number; rot?: V3 } & MatProps) {
  return (
    <mesh position={p} rotation={rot ?? [0, 0, 0]}>
      <cylinderGeometry args={[r, r, h, 20]} />
      <Mat color={color} {...(metal !== undefined && { metal })} {...(rough !== undefined && { rough })} />
    </mesh>
  );
}

/** Placa de circuito: sustrato con borde dorado leve y la cara superior en y = 0. */
function Pcb({ w, d, color, children }: { w: number; d: number; color: string; children?: ReactNode }) {
  return (
    <group>
      <RoundedBox args={[w, 0.06, d]} radius={0.02} smoothness={2} position={[0, -0.03, 0]}>
        <Mat color={color} rough={0.5} />
      </RoundedBox>
      {/* Pistas: líneas finas que delatan que es una placa. */}
      {[-0.3, -0.1, 0.1, 0.3].map((z) => (
        <Box key={z} p={[w * 0.05, 0.002, z * d]} s={[w * 0.6, 0.004, 0.012]} color={PART_COLORS.gold} metal={0.8} rough={0.3} />
      ))}
      {children}
    </group>
  );
}

/** Led que parpadea; quieto si la escena está en pausa o con movimiento reducido. */
function Led({ p, color, period, live }: { p: V3; color: string; period: number; live: boolean }) {
  const mat = useRef<THREE.MeshStandardMaterial>(null);
  useFrame(({ clock }) => {
    if (!mat.current) return;
    mat.current.emissiveIntensity = live ? (Math.sin((clock.elapsedTime * Math.PI * 2) / period) > 0 ? 2.4 : 0.2) : 1.4;
  });
  return (
    <mesh position={p}>
      <boxGeometry args={[0.07, 0.04, 0.05]} />
      <meshStandardMaterial ref={mat} color={color} emissive={color} emissiveIntensity={1.4} />
    </mesh>
  );
}

/** Bornera de tornillo: bloque con tornillos plateados. */
function Terminal({ p, n, color = PART_COLORS.terminal }: { p: V3; n: number; color?: string }) {
  const w = n * 0.16;
  return (
    <group position={p}>
      <Box p={[0, 0.09, 0]} s={[w, 0.18, 0.2]} color={color} />
      {Array.from({ length: n }, (_, i) => (
        <Cyl key={i} p={[-w / 2 + 0.08 + i * 0.16, 0.19, 0]} r={0.045} h={0.03} color={PART_COLORS.metal} metal={0.9} rough={0.25} />
      ))}
    </group>
  );
}

export function BaseTray() {
  const W = 4.4;
  const D = 3;
  const H = 0.55;
  const t = 0.08;
  return (
    <group>
      <RoundedBox args={[W, t, D]} radius={0.03} smoothness={2} position={[0, t / 2, 0]}>
        <Mat color={PART_COLORS.steel} metal={0.6} rough={0.4} />
      </RoundedBox>
      <Box p={[0, H / 2, -D / 2 + t / 2]} s={[W, H, t]} color={PART_COLORS.steel} metal={0.6} rough={0.4} />
      <Box p={[0, H / 2, D / 2 - t / 2]} s={[W, H, t]} color={PART_COLORS.steel} metal={0.6} rough={0.4} />
      <Box p={[-W / 2 + t / 2, H / 2, 0]} s={[t, H, D]} color={PART_COLORS.steel} metal={0.6} rough={0.4} />
      <Box p={[W / 2 - t / 2, H / 2, 0]} s={[t, H, D]} color={PART_COLORS.steel} metal={0.6} rough={0.4} />
      {/* Prensaestopas del arnés en la pared derecha. */}
      {[-0.7, 0, 0.7].map((z) => (
        <Cyl key={z} p={[W / 2 + 0.08, 0.3, z]} r={0.13} h={0.18} rot={[0, 0, Math.PI / 2]} color={PART_COLORS.rubber} />
      ))}
      {/* Interruptor de tamper: cuerpo negro con pulsador rojo. */}
      <Box p={[-W / 2 + 0.45, 0.25, D / 2 - 0.4]} s={[0.35, 0.3, 0.25]} color={PART_COLORS.chip} />
      <Cyl p={[-W / 2 + 0.45, 0.45, D / 2 - 0.4]} r={0.07} h={0.12} color={PART_COLORS.red} />
      {/* Separadores donde se atornillan las placas. */}
      {[[-1.6, -1.1], [1.6, -1.1], [-1.6, 1.1], [1.6, 1.1]].map(([x, z]) => (
        <Cyl key={`${x}${z}`} p={[x ?? 0, 0.15, z ?? 0]} r={0.06} h={0.2} color={PART_COLORS.gold} metal={0.8} rough={0.3} />
      ))}
    </group>
  );
}

export function Battery() {
  return (
    <group>
      {/* Ocho celdas cilíndricas acostadas en su soporte. */}
      <Box p={[0, 0.04, 0]} s={[3.2, 0.08, 1.5]} color={PART_COLORS.chip} />
      {[-0.42, 0.42].map((z) =>
        [-1.05, -0.35, 0.35, 1.05].map((x) => (
          <group key={`${x}${z}`}>
            <Cyl p={[x, 0.36, z]} r={0.3} h={0.62} rot={[Math.PI / 2, 0, 0]} color={PART_COLORS.cell} rough={0.35} />
            <Cyl p={[x, 0.36, z + 0.32]} r={0.16} h={0.03} rot={[Math.PI / 2, 0, 0]} color={PART_COLORS.metal} metal={0.9} rough={0.2} />
          </group>
        )),
      )}
      {/* BMS: placa pequeña con sus MOSFET y cables. */}
      <group position={[0, 0.72, 0]}>
        <Pcb w={1.5} d={0.6} color={PART_COLORS.pcbBlue}>
          {[-0.45, -0.15, 0.15, 0.45].map((x) => (
            <Box key={x} p={[x, 0.04, 0]} s={[0.18, 0.08, 0.22]} color={PART_COLORS.chip} />
          ))}
        </Pcb>
      </group>
      <Box p={[1.4, 0.75, 0.2]} s={[0.5, 0.05, 0.06]} color={PART_COLORS.red} />
      <Box p={[1.4, 0.75, 0.32]} s={[0.5, 0.05, 0.06]} color={PART_COLORS.chip} />
    </group>
  );
}

export function DcDc() {
  return (
    <group>
      {/* Cuerpo de aluminio con aletas de disipación. */}
      <RoundedBox args={[1.9, 0.32, 1.2]} radius={0.04} smoothness={2} position={[0, 0.16, 0]}>
        <Mat color={PART_COLORS.alu} metal={0.85} rough={0.3} />
      </RoundedBox>
      {Array.from({ length: 9 }, (_, i) => (
        <Box key={i} p={[-0.8 + i * 0.2, 0.42, 0]} s={[0.05, 0.22, 1.15]} color={PART_COLORS.alu} metal={0.85} rough={0.3} />
      ))}
      <Terminal p={[-1.25, 0, 0]} n={2} color={PART_COLORS.chip} />
      <Terminal p={[1.25, 0, 0]} n={2} color={PART_COLORS.chip} />
      {/* Portafusible con fusible de cuchilla amarillo. */}
      <group position={[0, 0, 0.95]}>
        <Box p={[0, 0.08, 0]} s={[0.5, 0.16, 0.25]} color={PART_COLORS.chip} />
        <Box p={[0, 0.24, 0]} s={[0.3, 0.16, 0.08]} color="#e6c040" />
      </group>
    </group>
  );
}

export function IoBoard({ live }: { live: boolean }) {
  return (
    <Pcb w={3.4} d={2.2} color={PART_COLORS.pcbGreen}>
      {/* Módulo ESP32-S3: blindaje metálico y antena impresa. */}
      <group position={[-0.9, 0, -0.45]}>
        <Box p={[0, 0.03, 0.12]} s={[0.75, 0.06, 0.95]} color={PART_COLORS.pcbBlack} />
        <Box p={[0, 0.09, 0.22]} s={[0.62, 0.08, 0.62]} color={PART_COLORS.metal} metal={0.9} rough={0.25} />
        <Box p={[0, 0.07, -0.25]} s={[0.55, 0.01, 0.12]} color={PART_COLORS.gold} metal={0.8} rough={0.3} />
      </group>
      {/* Optoacopladores: fila de chips DIP. */}
      {[0, 1, 2, 3, 4, 5].map((i) => (
        <Box key={i} p={[0.25 + i * 0.22, 0.05, -0.2]} s={[0.14, 0.1, 0.26]} color={PART_COLORS.chip} />
      ))}
      {/* Borneras para puertas, tamper y pánico. */}
      <Terminal p={[0.55, 0, 0.85]} n={8} />
      <Terminal p={[-1.2, 0, 0.85]} n={3} />
      <Led p={[1.45, 0.03, -0.85]} color="#9ed0b1" period={1.2} live={live} />
    </Pcb>
  );
}

export function Pi5({ live }: { live: boolean }) {
  return (
    <Pcb w={2.6} d={1.75} color={PART_COLORS.pcbGreen}>
      {/* SoC con disipador y ventilador. */}
      <group position={[-0.3, 0, 0]}>
        <Box p={[0, 0.06, 0]} s={[0.55, 0.12, 0.55]} color={PART_COLORS.alu} metal={0.85} rough={0.3} />
        <Cyl p={[0, 0.2, 0]} r={0.32} h={0.12} color={PART_COLORS.chip} />
        <Cyl p={[0, 0.27, 0]} r={0.08} h={0.02} color={PART_COLORS.metal} metal={0.9} />
      </group>
      <Box p={[0.35, 0.03, -0.35]} s={[0.4, 0.06, 0.3]} color={PART_COLORS.chip} />
      {/* Puertos: dos USB dobles y Ethernet en el borde. */}
      <Box p={[1.05, 0.22, -0.55]} s={[0.55, 0.44, 0.42]} color={PART_COLORS.metal} metal={0.9} rough={0.25} />
      <Box p={[1.05, 0.22, 0]} s={[0.55, 0.44, 0.42]} color={PART_COLORS.metal} metal={0.9} rough={0.25} />
      <Box p={[1.05, 0.2, 0.55]} s={[0.55, 0.4, 0.5]} color={PART_COLORS.metal} metal={0.9} rough={0.25} />
      {/* Conector GPIO de 40 pines. */}
      <Box p={[-0.25, 0.06, -0.78]} s={[1.6, 0.12, 0.14]} color={PART_COLORS.chip} />
      {Array.from({ length: 20 }, (_, i) => (
        <Box key={i} p={[-1.0 + i * 0.079, 0.16, -0.78]} s={[0.02, 0.1, 0.1]} color={PART_COLORS.gold} metal={0.9} rough={0.2} />
      ))}
      {/* Pila del RTC y elemento seguro. */}
      <Cyl p={[-1.0, 0.04, 0.55]} r={0.18} h={0.06} color={PART_COLORS.metal} metal={0.9} rough={0.2} />
      <Box p={[-0.55, 0.03, 0.6]} s={[0.16, 0.05, 0.16]} color={PART_COLORS.chip} glow="#a7b0f4" glowI={0.3} />
      <Led p={[-1.15, 0.03, -0.45]} color="#9ed0b1" period={0.7} live={live} />
      <Led p={[-1.15, 0.03, -0.3]} color={PART_COLORS.red} period={10} live={false} />
    </Pcb>
  );
}

export function Ssd() {
  return (
    <group>
      <Pcb w={1.7} d={0.9} color={PART_COLORS.pcbBlack}>
        {/* Tarjeta M.2: dos chips de memoria, controlador y peine dorado. */}
        <group position={[0, 0.02, 0]}>
          <Box p={[0, 0.02, 0]} s={[1.4, 0.03, 0.42]} color="#2a2f3a" />
          <Box p={[-0.35, 0.06, 0]} s={[0.36, 0.05, 0.34]} color={PART_COLORS.chip} />
          <Box p={[0.1, 0.06, 0]} s={[0.36, 0.05, 0.34]} color={PART_COLORS.chip} />
          <Box p={[0.5, 0.06, 0]} s={[0.2, 0.05, 0.2]} color={PART_COLORS.chip} />
          <Box p={[0.75, 0.02, 0]} s={[0.08, 0.02, 0.4]} color={PART_COLORS.gold} metal={0.9} rough={0.2} />
        </group>
      </Pcb>
    </group>
  );
}

export function Modem({ live }: { live: boolean }) {
  return (
    <Pcb w={1.6} d={1.05} color={PART_COLORS.pcbBlue}>
      <Box p={[-0.15, 0.06, 0]} s={[0.8, 0.1, 0.7]} color={PART_COLORS.metal} metal={0.9} rough={0.25} />
      {/* Ranura SIM. */}
      <Box p={[0.55, 0.03, 0.25]} s={[0.35, 0.05, 0.3]} color={PART_COLORS.alu} metal={0.8} />
      {/* Antenas LTE y GNSS. */}
      {[[0.55, -0.3, 1.1], [0.3, -0.3, 0.8]].map(([x, z, h]) => (
        <group key={`${x}`} position={[x ?? 0, 0, z ?? 0]}>
          <Cyl p={[0, 0.06, 0]} r={0.05} h={0.12} color={PART_COLORS.gold} metal={0.9} />
          <Cyl p={[0, 0.12 + (h ?? 1) / 2, 0]} r={0.045} h={h ?? 1} color={PART_COLORS.rubber} />
          <Cyl p={[0, 0.12 + (h ?? 1), 0]} r={0.06} h={0.06} color={PART_COLORS.rubber} />
        </group>
      ))}
      <Led p={[-0.65, 0.03, 0.4]} color="#7aa7f5" period={2} live={live} />
    </Pcb>
  );
}

export function Lid() {
  return (
    <group>
      <RoundedBox args={[4.4, 0.1, 3.0]} radius={0.04} smoothness={2} position={[0, 0.05, 0]}>
        <Mat color="#4a5b75" metal={0.3} rough={0.2} opacity={0.42} />
      </RoundedBox>
      {/* Bisagra, imán del sensor de apertura y franja luminosa. */}
      <Cyl p={[0, 0.05, -1.52]} r={0.06} h={4.2} rot={[0, 0, Math.PI / 2]} color={PART_COLORS.steel} metal={0.7} />
      <Box p={[-1.75, -0.05, 1.1]} s={[0.25, 0.1, 0.25]} color={PART_COLORS.chip} />
      <Box p={[0, 0.11, 1.35]} s={[2.4, 0.02, 0.05]} color="#a7b0f4" glow="#a7b0f4" glowI={1.2} />
    </group>
  );
}
