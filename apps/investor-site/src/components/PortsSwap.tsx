import { useState } from "react";
import { PORTS } from "../data/content";

type Mode = "sim" | "hw";

export default function PortsSwap() {
  const [mode, setMode] = useState<Mode>("sim");
  return (
    <div className="ports">
      <div className="ports-toggle" role="group" aria-label="Implementación de los adaptadores">
        <button type="button" className="btn" aria-pressed={mode === "sim"} onClick={() => setMode("sim")}>
          Fase 1: simulado
        </button>
        <button type="button" className="btn" aria-pressed={mode === "hw"} onClick={() => setMode("hw")}>
          Fase 2 y 3: hardware real
        </button>
      </div>
      <div className="ports-core">
        <strong>Núcleo de decisión</strong>
        <span>Reloj, reducer de estados y reglas. Idéntico en las tres fases.</span>
      </div>
      <div className="scroll-x" tabIndex={0}>
        <table className="ports-table">
          <thead>
            <tr>
              <th scope="col">Puerto</th>
              <th scope="col">Para qué</th>
              <th scope="col">Adaptador conectado</th>
            </tr>
          </thead>
          <tbody>
            {PORTS.map((p) => (
              <tr key={p.port}>
                <th scope="row" className="data">
                  {p.port}
                </th>
                <td>{p.role}</td>
                <td className="ports-impl" data-mode={mode} key={`${p.port}-${mode}`}>
                  {mode === "sim" ? p.simulated : p.physical}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <style>{`
        .ports { display: grid; gap: 1rem; min-width: 0; }
        .ports-toggle { display: flex; flex-wrap: wrap; gap: .5rem; }
        .ports-toggle .btn[aria-pressed="true"] { background: var(--marking); border-color: var(--marking); color: var(--marking-ink); }
        .ports-core { display: grid; gap: .2rem; padding: 1rem 1.25rem; border-radius: var(--radius-m); border: 1px dashed var(--secure); color: var(--fog); }
        .ports-core span { color: var(--fog-dim); }
        .ports-table { width: 100%; min-width: 560px; border-collapse: collapse; }
        .ports-table th, .ports-table td { text-align: left; padding: .65rem .75rem; border-bottom: 1px solid var(--asphalt-line); vertical-align: top; }
        .ports-table thead th { color: var(--fog-dim); font-weight: 600; font-size: var(--step--1); }
        .ports-table tbody th { color: var(--secure); white-space: nowrap; }
        .ports-impl { animation: swapIn 360ms var(--ease-out); }
        .ports-impl[data-mode="hw"] { color: var(--marking); }
        @keyframes swapIn { from { opacity: .2; transform: translateX(8px); } to { opacity: 1; transform: none; } }
      `}</style>
    </div>
  );
}
