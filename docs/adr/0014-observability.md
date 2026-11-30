# ADR-0014: Observability

- Status: Accepted
- Date: 2026-11-30
- Deciders: Nisha
- Related: ADR-0013 (rules 1, 4, 5 and 7), issue #47, issue #111

## Context

Task 5 of the roadmap asks for a split between liveness and readiness, Prometheus metrics for rate, errors and duration (RED), and OpenTelemetry traces. Its gate: a dashboard shows rate, errors and duration, and one trace runs from the HTTP request down to the database queries it made.

On `main` as of b7c12c1 (after #136):

- `/healthz` always answers `ok`, and skips the request deadline and the concurrency limit (ADR-0013 rule 7). There is no readiness endpoint, so a pod that is still loading its catalog, or one that is shutting down, looks the same as a healthy one.
- Every request already writes one access line with its method, route template, status and duration (ADR-0013 rule 4). Nothing counts them.
- A 503 logs one WARNING naming its cause. Nothing counts those either, and nothing reports how much of the 5 + 5 connection pool is in use.
- `opentelemetry-api` is installed, because FastAPI 0.143 depends on it. FastAPI 0.143 ships its own telemetry layer (`fastapi/telemetry/`), which turns itself on as soon as any OpenTelemetry tracer, meter or log provider is installed in the process. Its defaults record the raw path and query string on every span (only a fixed list of cloud-signature parameter names is redacted), send validation failures with the original input values and unhandled exceptions with their messages as OpenTelemetry log records, and trust any incoming `traceparent` header. Our name search is `GET /api/v1/recipes?q=...`, so the search terms people type would land in the trace store.
- A pantry id that the pod's catalog doesn't know is a plain 422 `Invalid request`, the same as a typo. Between a catalog sync and a pod restart that is expected, and the web app can't tell it apart (#47).

## Decision

**1. Liveness and readiness answer different questions, and neither asks the database.**

| Endpoint | Question | 200 when | 503 when |
| --- | --- | --- | --- |
| `/healthz` | Should this process be restarted? | The event loop answers | Never by design: a hung process doesn't answer at all |
| `/readyz` | Should this pod get new requests? | The lifespan has loaded the catalog and opened the pool, and shutdown has not begun | Starting, or draining (rule 2) |

Neither pings Postgres. If readiness did, one database blip would mark every pod unready at the same moment. The load balancer would then have no endpoints and answer its own bare 502 or 503, so clients would lose rule 1 of ADR-0013 (a problem body with `Retry-After`), and `/api/v1/ingredients` and `/api/v1/staples`, which are served from memory, would go dark for no reason. A database outage is reported by the `recipe_app_unavailable_total` metric (rule 4) and alerted on in Task 10, not by pulling pods out of service.

Both endpoints skip the request deadline and the concurrency limit, as `/healthz` already does: a readiness probe that got shed with a 503 would pull a pod for being busy. Both are left out of tracing (rule 6) and counted in metrics like any route, so a dashboard can filter them. A ready pod answers `{"status": "ready"}`. A 503 from `/readyz` is a problem with type `/problems/not-ready`, whose detail says whether the pod is starting or draining, and no `Retry-After`, since no client but a probe calls it. uvicorn runs the lifespan before it binds its port, so under `recipe-app serve` a starting pod refuses the connection rather than answering 503; a probe treats both as not ready.

**2. On SIGTERM the pod first stops being ready, then drains.** Kubernetes sends SIGTERM and removes the pod from its Service at about the same time, not one after the other, so for a moment the load balancer still sends new requests to a pod that has stopped accepting them. `recipe-app serve` therefore holds the first SIGTERM for `READINESS_DRAIN_SECONDS` (default 5): `/readyz` answers 503 and every other request is still served. After the delay it hands the signal to uvicorn, and ADR-0013 rule 7's drain (`SHUTDOWN_GRACE_SECONDS`, default 20) runs as before. 5 + 20 = 25 s, inside Kubernetes' default 30 s before it kills the pod. A second SIGTERM, or a SIGINT, skips the delay. This lives in the app, not in a Kubernetes `preStop` hook, so it works the same under compose and is covered by the shutdown chaos test.

**3. Metrics use `prometheus-client`, served on their own port.** One small, mature library that produces exactly what Prometheus scrapes; tracing still uses OpenTelemetry (rule 5). `/metrics` is served by a second listener on `METRICS_PORT` (default 9000), never on the API port. Metrics name every route, error rate and pool size, which helps anyone sizing a load attack, so on its own port the public ingress can't route to it by mistake, and Task 8's NetworkPolicy lets only Prometheus in. The listener binds to `API_HOST`, like the API.

**4. The metrics.** All request metrics are recorded in `RequestContext`, next to the access line, from the same values, so the log, the metric and the span (rule 5) never disagree.

| Metric | Type | Labels | What it shows |
| --- | --- | --- | --- |
| `http_server_request_duration_seconds` | histogram | `method`, `route`, `status` | All of RED: rate and errors come from its `_count`, duration from its buckets |
| `http_server_active_requests` | gauge | none | Requests in flight, against the limit of 64 |
| `recipe_app_unavailable_total` | counter | `cause` | Every 503, by cause |
| `recipe_app_unknown_ingredient_total` | counter | none | Requests that named an ingredient the pod's catalog doesn't know (rule 9) |
| `recipe_app_db_pool_connections` | gauge | `state` (`in_use`, `idle`, `overflow`) | Pool headroom, against 5 + 5 |
| `recipe_app_catalog_info` | gauge, always 1 | `content_hash` | Which catalog each pod serves |
| `recipe_app_build_info` | gauge, always 1 | `version` | Which release each pod runs |

The histogram's buckets are 5, 10, 25, 50, 100, 200, 300 and 500 ms, then 1, 2, 4 and 8 s. There are edges at the search's 200 ms p95 budget (Task 3) and at the 8 s request deadline, so the dashboard can count exactly how many requests met the budget. The standard process and garbage-collector metrics of `prometheus-client` stay on.

**Labels are a closed set.** `method` and `route` are the values the access line already logs: the method from a fixed list or `OTHER`, and the route template or `unmatched`, never a raw path. `status` is the numeric status, or `aborted` for a request cut after its response started. `cause` is one of `connect`, `connection_lost`, `statement_timeout`, `pool_timeout`, `refused`, `cancelled`, `deadline` or `shed`; the detailed cause, with its SQLSTATE or class name, stays in the log line. No label ever carries an id, a path, a query, a request ID or anything a client typed. Each new label value is a time series Prometheus keeps in memory, so a junk URL must never create one.

**5. Traces use the OpenTelemetry SDK; we make the server span ourselves.**

- **Server span.** `RequestContext` starts one `SERVER` span per request, named `<method> <route template>`, with the attributes `http.request.method`, `http.route`, `http.response.status_code` and `request_id`. No `url.path`, no `url.query`, no header other than the request ID. A 5xx sets the span's status to error, and a 503 records its `cause` as an attribute.
- **FastAPI's own telemetry is off.** The app is built with `telemetry={"tracing": False, "metrics": False, "logs": False}`, and a test fails if any of the three turns back on.
- **Database spans.** The official `opentelemetry-instrumentation-sqlalchemy` instruments the engine, so each statement is a `CLIENT` span under the request's server span.
- **Logs carry the trace.** While a span is active, every log line gets `trace_id` and `span_id` beside `request_id`, so a log line leads to its trace and a trace to its log lines.

**6. Incoming trace context is ignored unless trusted.** With `TRACE_TRUST_INCOMING=false` (the default), every request starts a new trace, whatever `traceparent` or `tracestate` it carries. The API is public, and trusting the header would let any client choose trace IDs and force every request to be sampled. When Task 9 puts an ingress we control in front, it strips outside trace headers and stamps its own, and the setting turns on. `/healthz`, `/readyz` and `/metrics` are never traced.

**7. Database spans carry the SQL text, never the values.** `db.statement` holds the parameterised SQL (`... WHERE id = $1`). It is our own code and holds no user data, and which query was slow is what the span is for. Bind parameters are never recorded: they are the pantry and the search terms. A test runs a search and checks that no pantry id appears in any span attribute. This differs from ADR-0013 rule 4, which keeps SQL text out of the logs: logs are read widely and kept long, while the trace store is a debugging tool with a short retention.

**8. Tracing is off unless configured.** With no `OTEL_EXPORTER_OTLP_ENDPOINT`, no tracer provider is installed, so tests and a laptop without a collector pay nothing. When it is set, the app exports OTLP over HTTP (`opentelemetry-exporter-otlp-proto-http`), not gRPC, which keeps the large compiled `grpcio` package out of the image (Task 6 has a size budget). Sampling is parent-based on a ratio, `OTEL_TRACES_SAMPLER_ARG`, default 1.0: traffic is small, so every trace is kept for now, and the share can drop with a setting. The standard `OTEL_*` variable names are used so any OpenTelemetry guide applies; `OTEL_SERVICE_NAME` defaults to `recipe-app-api`. Spans are batched and exported off the request path; the exporter's queue is bounded, and a dead collector drops spans rather than slowing requests. Shutdown flushes for at most 2 s.

**9. An unknown ingredient has its own problem type** (#47, second half). When every problem in a pantry error is an ingredient id the pod's catalog doesn't know, the answer is a 422 with type `/problems/unknown-ingredient`, title `Unknown ingredient`, and the same `errors` list as today, so existing clients keep working. A mix with other problems (a duplicate id, say) stays the generic invalid-request 422. Each such request adds one to `recipe_app_unknown_ingredient_total`. The deck shows "The recipe list is updating. Try again in a minute." for it.

**10. A local stack proves the gate.** `docker compose --profile observability up` adds Prometheus, Grafana and Jaeger (all pinned by version) to the usual app. Grafana is provisioned from files in the repo: a Prometheus data source, a Jaeger data source, and one dashboard as JSON, so every change to the dashboard is reviewed like code. The dashboard shows request rate by route, error ratio and 503s by cause, p50/p95/p99 latency against the 200 ms line, in-flight requests against 64, pool use against 10, and the catalog hash per pod. Without the profile, compose runs exactly as before.

**11. The gate is proved by tests in CI and a drill.**

- **A trace spans API to DB:** a search runs against real Postgres with an in-memory span exporter. The test checks one server span with the route template, child spans for its SQL statements in the same trace, the access line carrying that `trace_id`, and no pantry value in any attribute.
- **Rate, errors, duration:** a scrape after a scripted mix of requests (200s, a 422, a 503 from the chaos proxy) gives exact counts per status and cause, and 1,000 junk URLs add one `unmatched` series, not 1,000.
- **Readiness:** 503 while starting, 200 when ready, 503 during the drain while other requests still get 200, and the process exits within 25 s. While the chaos proxy holds the database down, `/readyz` stays 200.
- **Drill:** the run guide walks through the compose profile, a traffic script, the dashboard, a trace found by its request ID, and `docker compose kill postgres` with the 503 panel rising by cause `connect` while readiness stays green. The PR that adds the stack carries screenshots of both.

## Consequences

- **Easier:** rate, errors and duration per route are a query away, a 503 burst says its cause on a graph, a slow request can be opened as a trace down to the SQL statement, and Task 9's probes and Task 10's alerts have the endpoints and metrics they need.
- **Harder:** four runtime dependencies (`prometheus-client`, `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-http`, `opentelemetry-instrumentation-sqlalchemy`), kept in step with FastAPI's own `opentelemetry-api` pin. Every deploy is 5 s slower per pod because of the drain delay. A FastAPI upgrade can change its telemetry defaults; the test in rule 5 catches that.
- **Cost:** recording a metric and a span is a few microseconds per request, well inside the 200 ms budget. Tracing at ratio 1.0 stores every request's spans; the sampler setting is the lever when traffic grows.
- **Watch in production:** the 5xx share over 5 minutes, 503s by cause, p95 against 200 ms, readiness flapping outside deploys, two catalog hashes for longer than a deploy, and the number of series per metric.
- **Deferred:** alert rules, SLOs and error budgets (Task 10); a production trace and log store such as Tempo and Loki, and tail sampling that keeps every error trace (Task 10); trusting incoming trace context behind our own ingress (Task 9); a Postgres metrics exporter (Task 10).
