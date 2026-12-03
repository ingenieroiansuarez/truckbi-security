import { useState, type CSSProperties } from "react";
import { PORTS } from "../data/content";

type Mode = "sim" | "hw";

/**
 * El núcleo en el centro y sus diez puertos alrededor, cada uno con el adaptador enchufado. Al cambiar de fase, los
 * adaptadores salen y entran uno tras otro mientras el núcleo no se mueve: eso es lo que hay que ver.
 */
export default function PortsSwap() {
  const [mode, setMode] = useState<Mode>("sim");
  const half = Math.ceil(PORTS.length / 2);
  const sides = [PORTS.slice(0, half), PORTS.slice(half)] as const;

  const card = (p: (typeof PORTS)[number], i: number, side: 0 | 1) => (
    <li key={p.port} className="port" data-side={side} style={{ "--i": i } as CSSProperties}>
      <span className="port-name data">{p.port}</span>
      <span className="port-role">{p.role}</span>
      <span className="port-plug" data-mode={mode} key={`${p.port}-${mode}`}>
        <span className="port-kind">{mode === "sim" ? "Simulado" : "Hardware"}</span>
        <span className="port-impl">{mode === "sim" ? p.simulated : p.physical}</span>
      </span>
    </li>
  );

  return (
    <div className="ports" data-mode={mode}>
      <div className="ports-toggle" role="group" aria-label="Implementación de los adaptadores">
        <button type="button" className="btn" aria-pressed={mode === "sim"} onClick={() => setMode("sim")}>
          Fase 1: simulado
        </button>
        <button type="button" className="btn" aria-pressed={mode === "hw"} onClick={() => setMode("hw")}>
          Fase 2 y 3: hardware real
        </button>
      </div>
      <div className="ports-board">
        <ul className="ports-col" aria-label="Puertos del núcleo, primera mitad">
          {sides[0].map((p, i) => card(p, i, 0))}
        </ul>
        <div className="ports-core">
          <svg viewBox="0 0 120 120" aria-hidden="true">
            <rect x="22" y="22" width="76" height="76" rx="10" fill="var(--asphalt-high)" stroke="var(--secure)" strokeWidth="2.5" />
            {Array.from({ length: 6 }, (_, i) => (
              <g key={i}>
                <path d={`M${32 + i * 11} 22V10M${32 + i * 11} 98v12M22 ${32 + i * 11}H10M98 ${32 + i * 11}h12`} stroke="var(--secure)" strokeWidth="2" />
              </g>
            ))}
            <rect className="ports-core-pulse" x="38" y="38" width="44" height="44" rx="6" fill="var(--secure)" opacity=".18" />
          </svg>
          <strong>Núcleo de decisión</strong>
          <span>Reloj, reducer de estados y reglas. Idéntico en las tres fases.</span>
          <span className="ports-same data">Cambiar de adaptador no cambia ninguna regla</span>
        </div>
        <ul className="ports-col" aria-label="Puertos del núcleo, segunda mitad">
          {sides[1].map((p, i) => card(p, i + half, 1))}
        </ul>
      </div>
      <style>{`
        .ports { display: grid; gap: 1rem; min-width: 0; }
        .ports-toggle { display: flex; flex-wrap: wrap; gap: .5rem; }
        .ports-toggle .btn[aria-pressed="true"] { background: var(--marking); border-color: var(--marking); color: var(--marking-ink); }
        .ports-board { display: grid; gap: 1rem; grid-template-columns: minmax(0, 1fr); align-items: center; }
        @media (min-width: 900px) { .ports-board { grid-template-columns: minmax(0, 1fr) 13rem minmax(0, 1fr); } }
        .ports-col { list-style: none; margin: 0; padding: 0; display: grid; gap: .5rem; }
        .port { position: relative; display: grid; grid-template-columns: minmax(0, 1fr); gap: .15rem; padding: .65rem .8rem; border-radius: var(--radius-m); background: var(--asphalt); border: 1px solid var(--asphalt-line); overflow: hidden; }
        @media (min-width: 900px) {
          .port::after { content: ""; position: absolute; top: 50%; width: 1rem; height: 2px; background: var(--secure); }
          .port[data-side="0"]::after { right: 0; }
          .port[data-side="1"]::after { left: 0; }
        }
        .port-name { color: var(--secure); font-weight: 700; }
        .port-role { font-size: var(--step--1); color: var(--fog-dim); }
        .port-plug { display: flex; flex-wrap: wrap; gap: .1rem .5rem; align-items: baseline; margin-top: .3rem; padding: .35rem .55rem; border-radius: var(--radius-s); border: 1px dashed var(--apricot); color: var(--fog); font-size: var(--step--1); }
        .port-plug[data-mode="hw"] { border-style: solid; border-color: var(--marking); background: color-mix(in srgb, var(--marking) 12%, transparent); }
        .port-kind { font-weight: 700; color: var(--apricot); }
        .port-plug[data-mode="hw"] .port-kind { color: var(--marking); }
        .ports-core { display: grid; justify-items: center; text-align: center; gap: .3rem; padding: 1rem; border-radius: var(--radius-l); border: 1px dashed var(--secure); }
        .ports-core svg { width: 7rem; height: 7rem; }
        .ports-core span { color: var(--fog-dim); font-size: var(--step--1); }
        .ports-same { color: var(--secure) !important; font-weight: 700; }
        @media (prefers-reduced-motion: no-preference) {
          .port-plug { animation: plug-in 520ms var(--ease-expo) both; animation-delay: calc(var(--i) * 60ms); }
          @keyframes plug-in { from { opacity: 0; transform: translateX(var(--from, 24px)) scale(.96); } to { opacity: 1; transform: none; } }
          .port[data-side="1"] .port-plug { --from: -24px; }
          .ports-core-pulse { animation: core 2.4s ease-in-out infinite; transform-box: fill-box; transform-origin: center; }
          @keyframes core { 50% { transform: scale(1.25); opacity: .35; } }
          html[data-motion-paused] .ports-core-pulse { animation-play-state: paused; }
        }
      `}</style>
    </div>
  );
}
