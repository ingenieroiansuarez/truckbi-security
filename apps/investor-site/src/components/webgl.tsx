import { Component, useEffect, useState, type ReactNode } from "react";

/** true si el visitante pidió reducir el movimiento. Sigue los cambios en vivo. */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const q = window.matchMedia("(prefers-reduced-motion: reduce)");
    const update = () => setReduced(q.matches);
    update();
    q.addEventListener("change", update);
    return () => q.removeEventListener("change", update);
  }, []);
  return reduced;
}

function hasWebGL(): boolean {
  try {
    const c = document.createElement("canvas");
    return Boolean(c.getContext("webgl2") ?? c.getContext("webgl"));
  } catch {
    return false;
  }
}

interface BoundaryProps {
  readonly fallback: ReactNode;
  readonly children: ReactNode;
}

class Boundary extends Component<BoundaryProps, { failed: boolean }> {
  override state = { failed: false };
  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }
  override render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

/**
 * Monta una escena 3D solo si el navegador tiene WebGL, y la aísla: si el contexto falla al
 * crearse, se muestra el respaldo en lugar de tumbar el resto de la isla.
 */
export function WebGLGuard({ fallback, children }: BoundaryProps) {
  const [supported, setSupported] = useState<boolean | null>(null);
  useEffect(() => setSupported(hasWebGL()), []);
  if (supported === null) return null;
  if (!supported) return <>{fallback}</>;
  return <Boundary fallback={fallback}>{children}</Boundary>;
}
