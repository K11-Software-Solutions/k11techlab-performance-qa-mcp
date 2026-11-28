# Changelog

## 0.2.0 (27 November 2026)

- **Ask before you load:** new `review_perf_plan` tool. Before a load test it checks the request and `.qa-mcp/perf.yaml` and returns the questions a person has to answer, each with why it matters and the words or config that raised it. No LLM: the same plan always gets the same questions. Rules:
  - `slo`: no SLOs at all, an endpoint (from the scenario's flows or the request) no SLO covers, or an SLO without a latency target or an error rate;
  - `load-profile`: the profile is missing or is the tool's default (5 users), with no `plan.peak` saying where the number comes from;
  - `duration`: duration or ramp-up unset or left at the defaults (30s, 5s), with no `plan.duration`;
  - `vague-term`: "fast", "scalable", "heavy load" and similar with no number;
  - `test-data`: no `plan.test_data` (data volume, distinct users or IDs, so caches don't flatter the result);
  - `environment-size`: no `plan.environment_size` (the target environment compared with production).
- `/perf-check` starts with `review_perf_plan` and stops for answers. If you say go ahead, each open question becomes a `# OPEN QUESTION:` comment in `.qa-mcp/perf.yaml` and is listed in the report; an SLO is never invented.
- New optional `plan:` section in `.qa-mcp/perf.yaml` (`peak`, `duration`, `test_data`, `environment_size`) for where the numbers come from. The run ignores it.
- `init_perf_config` no longer writes a catch-all SLO (`"*": { p95_ms: 800 }`) nobody agreed to; the starter has empty `slos` and `plan` with `# OPEN QUESTION:` comments.

## 0.1.0 (15 November 2026)

- First release: load tests from API Functional QA flows (weighted scenarios, fixtures, chained values, auth).
- Per-endpoint p50/p90/p95/p99/max, error rate, 5xx and throughput; SLOs per endpoint or pattern.
- Baselines and regressions that need size, a minimum delta and statistical significance (Mann-Whitney U).
- Guardrails: no production load, write rules, caps on users, duration and rate, abort on high error rate.
- Engines: k6 (when installed) and builtin; MCP tools, CLI for CI, `/perf-check` and `/perf-baseline` commands.
- **JMeter import:** analyse existing JMeter results (`.jtl`, CSV or XML) with the same SLOs, baselines, regressions and report (`import` command, `import_jmeter_results` tool).
- `perf-report.json` is read by k11 Release Gate 0.3.0.
