// P4 (QUALITY_GATES §3): reproduce el plan firmado por tools/perf/cloud_load.py, una petición por
// iteración y en su orden. Los umbrales los decide el script de Python con este resumen.
import http from "k6/http";
import exec from "k6/execution";
import { SharedArray } from "k6/data";
import { Counter, Rate, Trend } from "k6/metrics";

const plan = new SharedArray("plan", () => JSON.parse(open("/work/plan.json")));
const latency = new Trend("batch_ms", true);
const errors = new Rate("errors");
const sent = new Counter("sent");
const accepted = new Counter("accepted");

export const options = {
  discardResponseBodies: false,
  scenarios: {
    p4: {
      executor: "constant-arrival-rate",
      rate: Number(__ENV.RATE),
      timeUnit: "1s",
      duration: `${__ENV.SECONDS}s`,
      preAllocatedVUs: 60,
      maxVUs: 250,
    },
  },
};

export default function () {
  const request = plan[exec.scenario.iterationInTest];
  if (request === undefined) return;
  const response = http.request(request.method, __ENV.BASE + request.path, request.body || null, {
    headers: request.headers,
    timeout: "30s",
  });
  let ok = response.status === request.status;
  if (ok && request.status === 200) {
    const acks = response.json("acks");
    ok = acks.length > 0 && acks.every((a) => a.status === "accepted" || a.status === "duplicate");
    accepted.add(acks.filter((a) => a.status === "accepted").length);
  }
  sent.add(1);
  errors.add(!ok);
  if (request.kind !== "probe") latency.add(response.timings.duration);
}

export function handleSummary(data) {
  const ms = data.metrics.batch_ms.values;
  const summary = {
    requests: data.metrics.sent.values.count,
    accepted: data.metrics.accepted.values.count,
    error_rate: data.metrics.errors.values.rate,
    p50_ms: ms.med,
    p95_ms: ms["p(95)"],
    max_ms: ms.max,
  };
  return { "/out/summary.json": JSON.stringify(summary) };
}
