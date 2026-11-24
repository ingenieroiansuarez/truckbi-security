import { useMemo, useState } from "react";
import { DEFAULT_COP_PER_USD, PHASES, PROFILES, findProfile, monthlyBurn, projectTotals } from "../data/costs";
import { formatMoney, type Currency } from "../lib/format";

const PHASE_COLORS = ["var(--secure)", "var(--state-recovery)", "var(--marking)"] as const;

export default function CostExplorer() {
  const [currency, setCurrency] = useState<Currency>("COP");
  const [rateText, setRateText] = useState(String(DEFAULT_COP_PER_USD));
  const rate = Number(rateText);
  const rateValid = Number.isFinite(rate) && rate >= 1000 && rate <= 10000;
  const effectiveRate = rateValid ? rate : DEFAULT_COP_PER_USD;
  const totals = useMemo(() => projectTotals(), []);
  const money = (m: number) => formatMoney(m, currency, effectiveRate);
  const max = totals.total.high;
  const pct = (v: number) => `${(v / max) * 100}%`;

  return (
    <div className="cost">
      <div className="cost-bar">
        <div className="cost-toggle" role="group" aria-label="Moneda">
          {(["COP", "USD"] as const).map((c) => (
            <button key={c} type="button" className="btn" aria-pressed={currency === c} onClick={() => setCurrency(c)}>
              {c === "COP" ? "Pesos (COP)" : "Dólares (USD)"}
            </button>
          ))}
        </div>
        <div className="cost-rate">
          <label htmlFor="cost-rate">Tasa de cambio supuesta, COP por USD</label>
          <input
            id="cost-rate"
            inputMode="numeric"
            value={rateText}
            aria-invalid={!rateValid}
            aria-describedby="cost-rate-help"
            onChange={(e) => setRateText(e.target.value.replace(/[^\d]/g, ""))}
          />
          <span id="cost-rate-help" className="muted">
            {rateValid ? "Cambie la tasa para recalcular en dólares." : "Escriba una tasa entre 1.000 y 10.000. Mientras tanto se usa 4.000."}
          </span>
        </div>
      </div>

      <div className="cost-total" data-testid="cost-total">
        <span className="muted">Proyecto completo, tres fases, {totals.months.low} a {totals.months.high} meses</span>
        <strong>
          {money(totals.total.low)} <span className="muted">a</span> {money(totals.total.high)}
        </strong>
        <span className="muted">M son millones de pesos. Incluye 15 a 20 % de contingencia. Antes de IVA (19 % sobre servicios).</span>
      </div>

      <figure className="cost-chart" aria-label="Rango de costo por fase">
        {totals.phases.map((p, i) => (
          <div key={p.id} className="cost-row">
            <span className="cost-label">
              <strong>Fase {i + 1}</strong> <span className="muted">{p.name}</span>
            </span>
            <span className="cost-track">
              <span
                className="cost-range"
                style={{ left: pct(p.total.low), width: pct(p.total.high - p.total.low), background: PHASE_COLORS[i] }}
              />
              <span className="cost-tick" style={{ left: pct(p.total.low), background: PHASE_COLORS[i] }} />
            </span>
            <span className="cost-val data">
              {money(p.total.low)} a {money(p.total.high)}
            </span>
          </div>
        ))}
        <figcaption className="muted">
          Cada barra va del escenario bajo al alto, en la misma escala. La contingencia se suma solo al total.
        </figcaption>
      </figure>

      <div className="cost-phases">
        {PHASES.map((phase, i) => {
          const t = totals.phases[i];
          if (!t) return null;
          const burn = monthlyBurn(phase);
          return (
            <details key={phase.id} className="cost-detail">
              <summary>
                <span>
                  <strong>Fase {i + 1}: {phase.name}</strong>
                  <span className="muted">
                    {phase.months[0]} a {phase.months[1]} meses, equipo de {t.fte.toLocaleString("es-CO")} personas equivalentes, {money(burn.low)} a {money(burn.high)} por mes
                  </span>
                </span>
                <span className="data">
                  {money(t.total.low)} a {money(t.total.high)}
                </span>
              </summary>
              <div className="scroll-x" tabIndex={0}>
                <table>
                  <caption className="sr-only">Detalle de la fase {i + 1}</caption>
                  <thead>
                    <tr>
                      <th scope="col">Concepto</th>
                      <th scope="col">Supuesto</th>
                      <th scope="col">Bajo</th>
                      <th scope="col">Alto</th>
                    </tr>
                  </thead>
                  <tbody>
                    {phase.team.map((slot) => {
                      const prof = findProfile(slot.profile);
                      return (
                        <tr key={slot.profile}>
                          <td>{prof.name}</td>
                          <td className="muted">
                            {slot.fte.toLocaleString("es-CO")} × {money(prof.low)} a {money(prof.high)} por mes
                          </td>
                          <td className="data">{money(slot.fte * prof.low * phase.months[0])}</td>
                          <td className="data">{money(slot.fte * prof.high * phase.months[1])}</td>
                        </tr>
                      );
                    })}
                    {phase.extras.map((e) => (
                      <tr key={e.name}>
                        <td>{e.name}</td>
                        <td className="muted">{e.note}</td>
                        <td className="data">{money(e.low)}</td>
                        <td className="data">{money(e.high)}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot>
                    <tr>
                      <th scope="row" colSpan={2}>
                        Total de la fase
                      </th>
                      <td className="data">{money(t.total.low)}</td>
                      <td className="data">{money(t.total.high)}</td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            </details>
          );
        })}
      </div>

      <details className="cost-detail">
        <summary>
          <span>
            <strong>Tarifas por perfil</strong>
            <span className="muted">Lo que factura la empresa por mes de tiempo completo, no el salario</span>
          </span>
        </summary>
        <div className="scroll-x" tabIndex={0}>
          <table>
            <thead>
              <tr>
                <th scope="col">Perfil</th>
                <th scope="col">Bajo</th>
                <th scope="col">Alto</th>
              </tr>
            </thead>
            <tbody>
              {PROFILES.map((p) => (
                <tr key={p.id}>
                  <td>{p.name}</td>
                  <td className="data">{money(p.low)}</td>
                  <td className="data">{money(p.high)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>

      <style>{`
        .cost { display: grid; gap: 1.75rem; min-width: 0; }
        .cost-bar { display: flex; flex-wrap: wrap; gap: 1rem 2rem; align-items: end; justify-content: space-between; }
        .cost-toggle { display: flex; flex-wrap: wrap; gap: .5rem; }
        .cost-toggle .btn[aria-pressed="true"] { background: var(--marking); border-color: var(--marking); color: var(--marking-ink); }
        .cost-rate { display: grid; gap: .3rem; font-size: var(--step--1); max-width: 22rem; }
        .cost-rate input { font: inherit; font-size: var(--step-0); padding: .55rem .75rem; min-height: 44px; border-radius: var(--radius-s); border: 1px solid var(--asphalt-line); background: var(--asphalt-raised); color: var(--fog); width: 10rem; }
        .cost-rate input[aria-invalid="true"] { border-color: var(--state-alert); }
        .cost-total { display: grid; gap: .35rem; padding-block: 1.25rem; border-block: 1px solid var(--asphalt-line); }
        .cost-total strong { font-stretch: 125%; font-weight: 800; font-size: clamp(var(--step-3), 5vw, var(--step-5)); line-height: 1.05; letter-spacing: -0.02em; }
        .cost-total strong .muted { font-weight: 400; font-stretch: 100%; font-size: .5em; }
        .cost-chart { margin: 0; display: grid; gap: 1rem; }
        .cost-row { display: grid; gap: .4rem 1rem; grid-template-columns: minmax(0, 1fr); }
        @media (min-width: 760px) { .cost-row { grid-template-columns: minmax(0, 18rem) minmax(0, 1fr) minmax(0, 13rem); align-items: center; } }
        .cost-label .muted { font-size: var(--step--1); }
        .cost-track { position: relative; height: 14px; border-radius: 7px; background: var(--asphalt-high); }
        .cost-range { position: absolute; top: 0; bottom: 0; border-radius: 7px; opacity: .85; }
        .cost-tick { position: absolute; top: -4px; bottom: -4px; width: 2px; }
        .cost-val { text-align: left; }
        @media (min-width: 760px) { .cost-val { text-align: right; } }
        .cost-chart figcaption { font-size: var(--step--1); }
        .cost-phases { display: grid; gap: .5rem; }
        .cost-detail { border: 1px solid var(--asphalt-line); border-radius: var(--radius-m); background: var(--asphalt-raised); }
        .cost-detail summary { cursor: pointer; display: flex; flex-wrap: wrap; justify-content: space-between; gap: .5rem 1rem; padding: 1rem 1.25rem; list-style-position: inside; }
        .cost-detail summary > span:first-child { display: grid; gap: .15rem; min-width: 0; flex: 1 1 18rem; }
        .cost-detail summary .muted { font-size: var(--step--1); }
        .cost-detail table { width: 100%; min-width: 560px; border-collapse: collapse; font-size: var(--step--1); }
        .cost-detail th, .cost-detail td { padding: .55rem 1.25rem; text-align: left; border-top: 1px solid var(--asphalt-line); vertical-align: top; }
        .cost-detail td.data, .cost-detail th:nth-last-child(-n+2) { white-space: nowrap; }
        .cost-detail thead th { color: var(--fog-dim); font-weight: 600; }
        .cost-detail tfoot th, .cost-detail tfoot td { font-weight: 700; color: var(--fog); }
      `}</style>
    </div>
  );
}
