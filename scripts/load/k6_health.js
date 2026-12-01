// Bounded smoke load against the public health endpoint, driven by k6.
// Run with: k6 run -e BASE_URL=http://127.0.0.1:8011 scripts/load/k6_health.js
import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = (__ENV.BASE_URL || "http://127.0.0.1:8011").replace(/\/$/, "");

export const options = {
    vus: Number(__ENV.K6_VUS || 2),
    duration: __ENV.K6_DURATION || "30s",
    thresholds: {
        http_req_failed: ["rate<0.01"],
        http_req_duration: ["p(95)<1000"],
    },
};

export default function () {
    const response = http.get(`${BASE_URL}/health/`);
    check(response, { "health returns 200": (r) => r.status === 200 });
    // Stay under the API global 120/min limit; this probes latency, not rate limits.
    sleep(2);
}
