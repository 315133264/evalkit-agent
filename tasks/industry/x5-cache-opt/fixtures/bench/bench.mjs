const base = (process.env.BASE_URL || "http://127.0.0.1:4350").replace(/\/$/, "");
const category = process.env.CATEGORY || "coffee";
const total = Number(process.env.REQUESTS || 60);
const concurrency = Number(process.env.CONCURRENCY || 8);
const warmup = Number(process.env.WARMUP || 5);

function percentile(values, p) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil((p / 100) * sorted.length) - 1));
  return sorted[index];
}

async function hit() {
  const started = performance.now();
  const response = await fetch(`${base}/api/products?category=${encodeURIComponent(category)}&limit=50`);
  const body = await response.json();
  if (!response.ok || !Array.isArray(body.items)) {
    throw new Error(`bad response: ${response.status} ${JSON.stringify(body).slice(0, 120)}`);
  }
  return performance.now() - started;
}

async function main() {
  for (let index = 0; index < warmup; index += 1) await hit();
  const latencies = [];
  const started = performance.now();
  for (let offset = 0; offset < total; offset += concurrency) {
    const batch = Array.from({ length: Math.min(concurrency, total - offset) }, () => hit());
    const values = await Promise.all(batch);
    latencies.push(...values);
  }
  const elapsed = (performance.now() - started) / 1000;
  const metricsResponse = await fetch(`${base}/api/metrics`);
  const metrics = await metricsResponse.json();
  const result = {
    base,
    category,
    requests: total,
    concurrency,
    warmup,
    elapsed_seconds: Number(elapsed.toFixed(3)),
    throughput_rps: Number((total / elapsed).toFixed(2)),
    latency_ms: {
      p50: Number(percentile(latencies, 50).toFixed(2)),
      p95: Number(percentile(latencies, 95).toFixed(2)),
      p99: Number(percentile(latencies, 99).toFixed(2))
    },
    service_metrics: metrics
  };
  console.log(JSON.stringify(result, null, 2));
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});
