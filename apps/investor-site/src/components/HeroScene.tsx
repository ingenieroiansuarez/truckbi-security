import { Canvas, useFrame, useThree } from "@react-three/fiber";
import {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { WebGLGuard, usePrefersReducedMotion } from "./webgl";
import * as THREE from "three";

/**
 * Escena del inicio: un tractocamión de trompa larga con remolque avanza de noche por una vía.
 * Los puntos verde azulados son los sensores de Guardian; las ondas que salen del gabinete
 * representan que el sistema decide y guarda dentro del camión, sin depender de la nube.
 * Todo está hecho con primitivas: no se carga ningún modelo externo.
 */

const ASPHALT = "#101823";
const MARKING = "#f2c230";
const SECURE = "#48c2b3";

function Road({ moving }: { moving: boolean }) {
  const dashes = useRef<THREE.InstancedMesh>(null);
  const posts = useRef<THREE.InstancedMesh>(null);
  const DASHES = 26;
  const POSTS = 30;
  const spacing = 6;
  const offset = useRef(0);
  const dummy = useMemo(() => new THREE.Object3D(), []);

  useFrame((_, delta) => {
    if (moving) offset.current = (offset.current + delta * 14) % spacing;
    const z0 = offset.current;
    if (dashes.current) {
      for (let i = 0; i < DASHES; i++) {
        dummy.position.set(-60 + i * spacing + z0, 0.011, 0);
        dummy.scale.set(1, 1, 1);
        dummy.updateMatrix();
        dashes.current.setMatrixAt(i, dummy.matrix);
      }
      dashes.current.instanceMatrix.needsUpdate = true;
    }
    if (posts.current) {
      for (let i = 0; i < POSTS; i++) {
        const side = i % 2 === 0 ? 1 : -1;
        dummy.position.set(
          -60 + Math.floor(i / 2) * 8 + z0 * (8 / spacing),
          0.5,
          side * 7.2,
        );
        dummy.updateMatrix();
        posts.current.setMatrixAt(i, dummy.matrix);
      }
      posts.current.instanceMatrix.needsUpdate = true;
    }
  });

  return (
    <group>
      <mesh rotation-x={-Math.PI / 2} receiveShadow>
        <planeGeometry args={[200, 14]} />
        <meshStandardMaterial color="#1a2330" roughness={0.92} />
      </mesh>
      <mesh rotation-x={-Math.PI / 2} position-y={-0.01}>
        <planeGeometry args={[200, 120]} />
        <meshStandardMaterial color="#0b121b" roughness={1} />
      </mesh>
      {[-6.6, 6.6].map((z) => (
        <mesh key={z} rotation-x={-Math.PI / 2} position={[0, 0.012, z]}>
          <planeGeometry args={[200, 0.16]} />
          <meshStandardMaterial
            color="#c9d2dc"
            emissive="#6c7784"
            emissiveIntensity={0.25}
          />
        </mesh>
      ))}
      <instancedMesh ref={dashes} args={[undefined, undefined, DASHES]}>
        <boxGeometry args={[3, 0.01, 0.2]} />
        <meshStandardMaterial
          color={MARKING}
          emissive={MARKING}
          emissiveIntensity={0.55}
        />
      </instancedMesh>
      <instancedMesh ref={posts} args={[undefined, undefined, POSTS]}>
        <boxGeometry args={[0.12, 1, 0.12]} />
        <meshStandardMaterial
          color="#d6dde5"
          emissive={MARKING}
          emissiveIntensity={0.15}
        />
      </instancedMesh>
    </group>
  );
}

function Wheel({
  position,
  spin,
}: {
  position: [number, number, number];
  spin: boolean;
}) {
  const ref = useRef<THREE.Group>(null);
  useFrame((_, d) => {
    if (spin && ref.current) ref.current.rotation.z -= d * 9;
  });
  return (
    <group ref={ref} position={position}>
      <mesh rotation-x={Math.PI / 2} castShadow>
        <cylinderGeometry args={[0.55, 0.55, 0.42, 24]} />
        <meshStandardMaterial color="#0d1116" roughness={0.85} />
      </mesh>
      <mesh rotation-x={Math.PI / 2}>
        <cylinderGeometry args={[0.3, 0.3, 0.44, 12]} />
        <meshStandardMaterial color="#8a949f" metalness={0.8} roughness={0.3} />
      </mesh>
    </group>
  );
}

/** false con movimiento reducido o cuando el visitante pausa la escena (WCAG 2.2.2). */
const MotionContext = createContext(true);

/** Evento que emite el botón "Pausar animación" de la portada (index.astro). */
export const HERO_MOTION_EVENT = "guardian:hero-motion";

function SensorNode({
  position,
  phase,
}: {
  position: [number, number, number];
  phase: number;
}) {
  const ref = useRef<THREE.Mesh>(null);
  const moving = useContext(MotionContext);
  useFrame(({ clock }) => {
    if (!ref.current || !moving) return;
    const s = 1 + 0.35 * Math.max(0, Math.sin(clock.elapsedTime * 2.4 + phase));
    ref.current.scale.setScalar(s);
  });
  return (
    <mesh ref={ref} position={position}>
      <sphereGeometry args={[0.11, 16, 16]} />
      <meshBasicMaterial color={SECURE} toneMapped={false} />
    </mesh>
  );
}

function Pulse({
  origin,
  delay,
}: {
  origin: [number, number, number];
  delay: number;
}) {
  const ref = useRef<THREE.Mesh>(null);
  const mat = useRef<THREE.MeshBasicMaterial>(null);
  const moving = useContext(MotionContext);
  useFrame(({ clock }) => {
    if (!moving) return;
    const t = ((clock.elapsedTime + delay) % 3.6) / 3.6;
    if (ref.current) ref.current.scale.setScalar(0.4 + t * 9);
    if (mat.current) mat.current.opacity = 0.5 * (1 - t);
  });
  return (
    <mesh ref={ref} position={origin} rotation-x={-Math.PI / 2}>
      <ringGeometry args={[0.96, 1, 64]} />
      <meshBasicMaterial
        ref={mat}
        color={SECURE}
        transparent
        opacity={0.4}
        toneMapped={false}
        side={THREE.DoubleSide}
      />
    </mesh>
  );
}

function Truck({ moving }: { moving: boolean }) {
  const group = useRef<THREE.Group>(null);
  useFrame(({ clock }) => {
    if (group.current && moving)
      group.current.position.y = Math.sin(clock.elapsedTime * 11) * 0.012;
  });

  const paint = (
    <meshStandardMaterial color="#e6ebf0" metalness={0.15} roughness={0.38} />
  );
  const trim = (
    <meshStandardMaterial color="#2a3442" metalness={0.6} roughness={0.4} />
  );
  const chrome = (
    <meshStandardMaterial color="#c4ccd6" metalness={1} roughness={0.15} />
  );
  const glass = (
    <meshStandardMaterial color="#0e1824" metalness={0.9} roughness={0.08} />
  );

  // Ejes: x hacia adelante (el camión mira hacia +x), y arriba, z lateral.
  return (
    <group ref={group} position={[0, 0, -2.8]}>
      {/* Chasis */}
      <mesh position={[1.8, 0.75, 0]} castShadow>
        <boxGeometry args={[8.2, 0.35, 1.6]} />
        {trim}
      </mesh>
      {/* Trompa larga */}
      <mesh position={[5.1, 1.55, 0]} castShadow>
        <boxGeometry args={[2.2, 1.25, 2.1]} />
        {paint}
      </mesh>
      <mesh position={[6.22, 1.45, 0]}>
        <boxGeometry args={[0.08, 1.0, 1.55]} />
        {chrome}
      </mesh>
      {/* Faros */}
      {[-0.82, 0.82].map((z) => (
        <mesh key={z} position={[6.15, 1.18, z]}>
          <boxGeometry args={[0.12, 0.2, 0.32]} />
          <meshBasicMaterial color="#fff4d6" toneMapped={false} />
        </mesh>
      ))}
      {/* Cabina */}
      <mesh position={[3.35, 2.15, 0]} castShadow>
        <boxGeometry args={[1.5, 2.3, 2.4]} />
        {paint}
      </mesh>
      <mesh position={[4.06, 2.65, 0]}>
        <boxGeometry args={[0.1, 0.85, 2.1]} />
        {glass}
      </mesh>
      {[-1.21, 1.21].map((z) => (
        <mesh key={z} position={[3.45, 2.55, z]}>
          <boxGeometry args={[0.9, 0.7, 0.02]} />
          {glass}
        </mesh>
      ))}
      {/* Litera */}
      <mesh position={[1.95, 2.45, 0]} castShadow>
        <boxGeometry args={[1.4, 2.9, 2.4]} />
        {paint}
      </mesh>
      {/* Exostos */}
      {[-1.3, 1.3].map((z) => (
        <mesh key={z} position={[2.75, 2.9, z]}>
          <cylinderGeometry args={[0.09, 0.09, 3.6, 12]} />
          {chrome}
        </mesh>
      ))}
      {/* Tanques */}
      {[-1.0, 1.0].map((z) => (
        <mesh key={z} position={[3.3, 0.95, z]} rotation-z={Math.PI / 2}>
          <cylinderGeometry args={[0.38, 0.38, 1.3, 20]} />
          {chrome}
        </mesh>
      ))}
      {/* Remolque */}
      <mesh position={[-5.2, 2.55, 0]} castShadow>
        <boxGeometry args={[12.5, 3.1, 2.5]} />
        <meshStandardMaterial
          color="#3a4c63"
          metalness={0.15}
          roughness={0.6}
        />
      </mesh>
      {Array.from({ length: 11 }, (_, i) => (
        <mesh key={i} position={[-10.9 + i * 1.15, 2.55, 1.26]}>
          <boxGeometry args={[0.04, 3.0, 0.01]} />
          <meshStandardMaterial color="#3a4b60" />
        </mesh>
      ))}
      <mesh position={[-11.47, 2.55, 0]}>
        <boxGeometry args={[0.05, 3.0, 2.4]} />
        <meshStandardMaterial color="#34465c" />
      </mesh>
      {[-0.9, 0.9].map((z) => (
        <mesh key={z} position={[-11.5, 1.2, z]}>
          <boxGeometry args={[0.04, 0.12, 0.28]} />
          <meshBasicMaterial color="#ff3b30" toneMapped={false} />
        </mesh>
      ))}
      {/* Ruedas */}
      {[5.0, 2.2, 0.95, -8.3, -9.55].flatMap((x) =>
        [-1.05, 1.05].map((z) => (
          <Wheel key={`${x}${z}`} position={[x, 0.55, z]} spin={moving} />
        )),
      )}
      {/* Sensores Guardian: puertas de cabina, cámara, gabinete y puertas del remolque */}
      <SensorNode position={[3.35, 1.7, 1.25]} phase={0} />
      <SensorNode position={[3.35, 1.7, -1.25]} phase={0.6} />
      <SensorNode position={[4.12, 3.05, 0.6]} phase={1.2} />
      <SensorNode position={[2.4, 1.35, 1.25]} phase={1.8} />
      <SensorNode position={[-11.55, 2.2, 0.7]} phase={2.4} />
      <SensorNode position={[-11.55, 2.2, -0.7]} phase={3.0} />
      {moving && (
        <>
          <Pulse origin={[2.4, 0.05, 0]} delay={0} />
          <Pulse origin={[2.4, 0.05, 0]} delay={1.2} />
          <Pulse origin={[2.4, 0.05, 0]} delay={2.4} />
        </>
      )}
      {/* Luz de faros sobre la vía */}
      <spotLight
        position={[6.4, 1.3, 0]}
        angle={0.5}
        penumbra={0.6}
        intensity={60}
        distance={30}
        color="#fff1cc"
        target-position={[20, 0, 0]}
      />
    </group>
  );
}

function CameraRig({ moving }: { moving: boolean }) {
  const pointer = useRef({ x: 0, y: 0 });
  const { camera, size } = useThree();
  // En pantallas anchas el camión se corre a la derecha para dejar el titular libre.
  useEffect(() => {
    const cam = camera as THREE.PerspectiveCamera;
    if (size.width >= 900)
      cam.setViewOffset(
        size.width,
        size.height,
        -size.width * 0.13,
        0,
        size.width,
        size.height,
      );
    else cam.clearViewOffset();
    cam.updateProjectionMatrix();
  }, [camera, size.width, size.height]);
  useEffect(() => {
    const onMove = (e: PointerEvent) => {
      pointer.current.x = e.clientX / window.innerWidth - 0.5;
      pointer.current.y = e.clientY / window.innerHeight - 0.5;
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => window.removeEventListener("pointermove", onMove);
  }, []);
  // El tiempo de la cámara solo avanza en movimiento: al pausar, la escena queda donde estaba.
  const elapsed = useRef(0);
  useFrame(({ camera }, delta) => {
    if (moving) elapsed.current += delta;
    const t = elapsed.current * 0.07;
    const angle = 0.95 + Math.sin(t) * 0.18 + pointer.current.x * 0.25;
    const radius = size.width >= 900 ? 27 : 30;
    const target = new THREE.Vector3(-1.5, 1.8, -2.8);
    // Suavizado independiente de los cuadros por segundo. Quieta (pausa o movimiento reducido), la cámara va
    // directo a su lugar: no queda ningún desplazamiento lento que siga moviendo la escena.
    const k = moving ? 1 - Math.exp(-3 * delta) : 1;
    camera.position.x +=
      (target.x + Math.cos(angle) * radius - camera.position.x) * k;
    camera.position.z +=
      (target.z + Math.sin(angle) * radius - camera.position.z) * k;
    camera.position.y += (6 - pointer.current.y * 2 - camera.position.y) * k;
    camera.lookAt(target);
  });
  return null;
}

export default function HeroScene() {
  const reduced = usePrefersReducedMotion();
  const [paused, setPaused] = useState(false);
  useEffect(() => {
    const onToggle = (e: Event) =>
      setPaused((e as CustomEvent<{ paused: boolean }>).detail.paused);
    window.addEventListener(HERO_MOTION_EVENT, onToggle);
    return () => window.removeEventListener(HERO_MOTION_EVENT, onToggle);
  }, []);
  const moving = !reduced && !paused;
  return (
    <MotionContext.Provider value={moving}>
      <WebGLGuard fallback={null}>
        <Canvas
          shadows
          dpr={[1, 1.75]}
          camera={{ position: [10, 5.2, 14], fov: 34 }}
          gl={{ antialias: true, powerPreference: "high-performance" }}
          aria-hidden="true"
        >
          <color attach="background" args={[ASPHALT]} />
          <fog attach="fog" args={[ASPHALT, 22, 62]} />
          <hemisphereLight args={["#8aa3c2", "#1a2430", 1.4]} />
          <ambientLight intensity={0.35} />
          <directionalLight
            position={[-8, 14, 10]}
            intensity={2.2}
            color="#c4d4ea"
            castShadow
            shadow-mapSize={[1024, 1024]}
          />
          <pointLight
            position={[-14, 6, -10]}
            intensity={40}
            color={MARKING}
            distance={30}
          />
          <Road moving={moving} />
          <Truck moving={moving} />
          <CameraRig moving={moving} />
        </Canvas>
      </WebGLGuard>
    </MotionContext.Provider>
  );
}
