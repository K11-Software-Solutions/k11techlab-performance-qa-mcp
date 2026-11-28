---
description: Load-test this change and explain latency, errors, SLOs and regressions against the baseline
argument-hint: "[scenario] [environment]"
---

Run a performance check with the performance-qa MCP tools and explain the result.

Input: $ARGUMENTS

1. **Ask before you load.** Call `review_perf_plan` with the user's request in their own words (and the scenario, if they named one). It checks `.qa-mcp/perf.yaml` for decisions nobody has made yet: SLOs, the peak load and its source, duration and ramp-up, test data, and how the environment compares with production.
   - If `ready` is false, show every question with its `why` (and `quote`, when there is one), then **stop and wait for the answers**. Don't run a load test on defaults, and don't answer the questions yourself.
   - Put the answers in `.qa-mcp/perf.yaml`: numbers in `profile` and `slos`, where they come from under `plan` (`peak`, `duration`, `test_data`, `environment_size`). Ask before writing, then call `review_perf_plan` again.
   - If the user says to go ahead without answering, write each open question as a `# OPEN QUESTION: <question>` comment in `.qa-mcp/perf.yaml` next to the setting it's about, continue, and list the open questions in your report. **Never invent an SLO**: an endpoint without one stays without one, and the report says so.
2. Call `perf_config`. Pick the scenario and environment from the input, or the defaults. If load isn't allowed on that environment, stop and say why; never point a load test at production or raise guardrails to make it run.
3. If there's no scenario with flows yet, suggest one from the flows in `tests/api/` (read-heavy user journeys first) and offer to write `.qa-mcp/perf.yaml` with `init_perf_config`; ask before writing. The starter's profile is the tool's default, not a decision, so go back to step 1 once it exists.
4. Call `run_load_test`. If the project load-tests with JMeter instead and a results file (`.jtl`) is named or present, call `import_jmeter_results` with it (and the same scenario and environment as its baseline).
5. Explain the result in plain language:
   - the verdict, then each finding: server errors under load, SLO misses (actual vs target), and regressions (baseline → now, % slower, and that it passed the significance test);
   - for the worst endpoint, call `get_report` with that endpoint and use its status codes and error examples to suggest likely causes (a missing index, N+1 queries, a cache miss, lock contention, a slow dependency);
   - list the open questions from step 1 that are still unanswered, and what each one means for this result (for example "no SLO for POST /orders: measured, not judged");
   - say what wasn't covered: endpoints with too few samples, database checks skipped under load, or "no baseline yet".
6. If there's no baseline, explain that regressions need one and suggest `/perf-baseline` on main.

Never change SLOs, tolerances or the baseline to make a run pass. Finish with the verdict and the report path.
