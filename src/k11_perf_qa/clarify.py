"""Review a load-test plan before running it: what would a careful performance tester ask first?

A load test that runs on numbers nobody agreed to doesn't answer anything. With no profile the tool
falls back to 5 virtual users for 30 seconds; with no SLO a run can "pass" with no target at all.
Running anyway doesn't remove those gaps; it hides them inside a verdict. This review finds them and
turns each into a question for a person to answer, with the reason it matters and, where it applies,
the words or config that raised it.

The rules are deterministic (no LLM), so the same plan always gets the same questions, and they can
be tested. Answers belong in .qa-mcp/perf.yaml: numbers in ``profile`` and ``slos``, and the context
behind them in ``plan``:

    plan:
      peak: "Black Friday 2025: 180 concurrent users, 40 rps on GET /orders/{id} (analytics)"
      duration: "15 min at peak after a 2 min ramp, long enough for caches and pools to settle"
      test_data: "20k orders, 500 distinct customers from fixtures/customers.csv"
      environment_size: "staging is 2 app nodes and a db.r6.large; production is 8 nodes and a db.r6.2xlarge"

Rules:

  slo               no SLOs at all; an endpoint (from the scenario's flows or the request) that no SLO
                    covers; or an SLO with no latency target or no error rate
  load-profile      the profile is missing or is exactly the tool's default, and ``plan.peak`` doesn't
                    say where the number comes from
  duration          duration or ramp-up is unset (or left at the defaults) and ``plan.duration`` doesn't
                    say why
  vague-term        "fast", "scalable", "heavy load"... in the request or plan notes with no number
  test-data         no ``plan.test_data``: data volume, distinct users or IDs (so caches don't flatter it)
  environment-size  no ``plan.environment_size``: how the target environment compares with production
"""

from __future__ import annotations

import fnmatch
import re
from typing import Any, Iterable, Optional

from .perfconfig import DEFAULT_PROFILE, PERF_CONFIG, seconds

PLAN_KEYS = ("peak", "duration", "test_data", "environment_size")
LATENCY_KEYS = ("avg_ms", "p50_ms", "p90_ms", "p95_ms", "p99_ms", "max_ms")
ENDPOINT = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s+(/[\w\-./{}:]*)")

# Words that sound like a performance requirement but have no number to test against.
VAGUE = [
    "fast", "faster", "fastest", "quick", "quickly", "slow", "slower", "responsive", "snappy", "performant",
    "scalable", "scale", "scales", "heavy load", "high load", "heavy traffic", "high traffic", "lots of users",
    "many users", "a lot of users", "peak", "spike", "spikes", "realistic load", "real-world load",
    "production-like load", "low latency", "high throughput", "reasonable", "acceptable", "instant", "instantly",
]
HAS_NUMBER = re.compile(r"\d")


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", (text or "").replace("\r", ""))
    out = [re.sub(r"^[-*•]\s*|^\d+[.)]\s*", "", p, count=1).strip() for p in parts]
    return [s for s in out if s]


def _word_re(term: str) -> re.Pattern[str]:
    return re.compile(r"(^|[^a-z])" + re.escape(term) + r"([^a-z-]|$)", re.I)


def _slo_for(ep: str, slos: dict[str, Any]) -> tuple[Optional[str], Any]:
    """Same matching as the run: exact key, then glob patterns, then '*'."""
    if ep in slos:
        return ep, slos[ep]
    for pat, spec in slos.items():
        if pat != "*" and fnmatch.fnmatchcase(ep, pat):
            return pat, spec
    if "*" in slos:
        return "*", slos["*"]
    return None, None


def _same(a: Any, b: Any) -> bool:
    try:
        return seconds(a) == seconds(b)
    except (TypeError, ValueError):
        return a == b


def _profile_text(p: dict) -> str:
    return "profile: { " + ", ".join(f"{k}: {p[k]}" for k in ("vus", "max_rps", "duration", "ramp_up", "think_time_ms")
                                     if p.get(k) is not None) + " }" if p else "profile: (not set)"


def review(request: str = "", perf: Optional[dict] = None, scenario: Optional[str] = None,
           endpoints: Iterable[str] = ()) -> dict[str, Any]:
    """request: what the user asked for, or the scenario described in words.
    perf: the raw contents of .qa-mcp/perf.yaml (None when there is no file).
    scenario: the scenario that would run; endpoints: the endpoints its flows call ('GET /orders/{id}').
    Returns {ready, questions, assumptions, next}."""
    perf = perf or {}
    request = request or ""
    plan = perf.get("plan") if isinstance(perf.get("plan"), dict) else {}
    plan = {k: str(v).strip() for k, v in plan.items() if v is not None and str(v).strip()}
    scenarios = perf.get("scenarios") or {}
    scen = scenarios.get(scenario) if scenario else (scenarios.get("default") or
                                                     (next(iter(scenarios.values())) if len(scenarios) == 1 else None))
    scen = scen if isinstance(scen, dict) else {}
    profile = {**(perf.get("profile") or {}), **(scen.get("profile") or {})}
    slos = perf.get("slos") or {}
    questions: list[dict[str, str]] = []

    # ---- slo
    eps = list(dict.fromkeys([*endpoints, *(f"{m.group(1)} {m.group(2).rstrip('.,;:')}" for m in ENDPOINT.finditer(request))]))
    if not slos:
        listed = f" ({', '.join(eps)})" if eps else ""
        questions.append({
            "kind": "slo",
            "question": f"No SLOs are set. For each endpoint or journey{listed}: which percentile (p95? p99?), what "
                        "target in ms, and what error rate is acceptable?",
            "why": "Without a target the run can only describe latency, never fail on it, so a slow release \"passes\".",
        })
    else:
        incomplete: set[str] = set()
        for ep in eps:
            pat, spec = _slo_for(ep, slos)
            if pat is None:
                questions.append({
                    "kind": "slo",
                    "question": f"{ep} has no SLO. Which percentile (p95? p99?), what target in ms, and what error "
                                "rate is acceptable for it?",
                    "why": "An endpoint without an SLO is measured but can't fail, however slow it gets.",
                    "quote": ep,
                })
        for pat, spec in slos.items():
            spec = spec if isinstance(spec, dict) else {}
            missing = []
            if not any(k in spec for k in LATENCY_KEYS):
                missing.append("a latency target (which percentile, how many ms)")
            if "error_rate" not in spec:
                missing.append("an acceptable error rate")
            if missing and pat not in incomplete:
                incomplete.add(pat)
                questions.append({
                    "kind": "slo",
                    "question": f'The SLO for "{pat}" has no {" and no ".join(missing)}. What should it be?',
                    "why": "Half an SLO passes runs the other half would fail: fast errors, or slow successes.",
                    "quote": f'"{pat}": {spec}',
                })

    # ---- load-profile
    keys = ("vus", "duration", "ramp_up", "think_time_ms")
    is_default = all(k in profile and _same(profile[k], DEFAULT_PROFILE[k]) for k in keys) and not profile.get("max_rps")
    if "peak" not in plan and (not profile.get("vus") and not profile.get("max_rps") or is_default):
        state = "is the tool's default (5 users)" if is_default else "isn't set, so the tool's default (5 users) would run"
        questions.append({
            "kind": "load-profile",
            "question": f"The load profile {state}. What peak load should this test: concurrent users or requests "
                        "per second, and where does that number come from (production analytics, a launch forecast, "
                        "a contract)? Record the source as plan.peak.",
            "why": "The number of users decides what the result means; a default nobody chose tests nothing in particular.",
            "quote": _profile_text(profile),
        })

    # ---- duration
    unset = [k for k in ("duration", "ramp_up") if k not in profile]
    defaults = not unset and _same(profile["duration"], DEFAULT_PROFILE["duration"]) and \
        _same(profile["ramp_up"], DEFAULT_PROFILE["ramp_up"])
    if "duration" not in plan and (unset or defaults):
        what = (f"{' and '.join(k.replace('_', '-') for k in unset)} {'is' if len(unset) == 1 else 'are'} unset"
                if unset else "duration and ramp-up are the defaults (30s, 5s)")
        questions.append({
            "kind": "duration",
            "question": f"The {what}. How long should the test hold peak load, and how fast should it ramp up? "
                        "Record why as plan.duration.",
            "why": "Short runs miss what only shows over time (pool exhaustion, GC pauses, cache expiry, leaks), and "
                   "an instant ramp tests a spike, not normal growth.",
            "quote": _profile_text(profile),
        })

    # ---- vague-term
    seen: set[str] = set()
    texts = [request, *(plan[k] for k in PLAN_KEYS if k in plan)]
    for s in (s for t in texts for s in _sentences(t)):
        if HAS_NUMBER.search(s):
            continue
        for term in VAGUE:
            if term not in seen and _word_re(term).search(s):
                seen.add(term)
                questions.append({
                    "kind": "vague-term",
                    "question": f'"{term}" has no number. What is the measurable version (users, requests per second, '
                                "milliseconds at which percentile)?",
                    "why": "A load test needs a threshold; without one any result can be called fast or slow.",
                    "quote": s,
                })

    # ---- test-data
    if "test_data" not in plan:
        questions.append({
            "kind": "test-data",
            "question": "What data will the test run against: how many records (orders, products, users), and how "
                        "many distinct users or IDs will the virtual users use? Record it as plan.test_data.",
            "why": "A few users hitting the same few IDs are served from caches; the result looks faster than "
                   "production will be. An empty database flatters every query.",
        })

    # ---- environment-size
    if "environment_size" not in plan:
        env = perf.get("environment")
        questions.append({
            "kind": "environment-size",
            "question": f"How does the target environment{f' ({env})' if env else ''} compare with production: "
                        "instances, CPU and memory, database size, shared or dedicated? Record it as "
                        "plan.environment_size.",
            "why": "Results only carry over when the scale is known: a run on half the hardware means something "
                   "different from one on a shared laptop.",
            **({"quote": f"environment: {env}"} if env else {}),
        })

    eff = {**DEFAULT_PROFILE, **profile}
    assumptions = [
        f"The run would use {eff['vus']} virtual users for {eff['duration']} with a {eff['ramp_up']} ramp-up and "
        f"{eff['think_time_ms']} ms think time" + (" (the tool's defaults, which nobody agreed to)."
                                                  if is_default or not profile else "."),
        "Endpoints without an SLO are measured and reported, but can't fail the run on latency." if any(
            q["kind"] == "slo" for q in questions) else "Every endpoint is judged against an SLO from perf.yaml.",
        f"Anything a question asks about will be written as a '# OPEN QUESTION:' comment in {PERF_CONFIG} and listed "
        "in the report, not guessed. No SLO will be invented.",
    ]
    ready = not questions
    nxt = ("The plan is fully specified: run run_load_test." if ready else
           "Show these questions to the user and stop until they answer. Put the answers in "
           f"{PERF_CONFIG} (numbers in profile and slos, their sources under plan) and call review_perf_plan again. "
           "If the user says to go ahead without answering, write each open question as a '# OPEN QUESTION: ...' "
           f"comment in {PERF_CONFIG}, list them in the report, and never invent an SLO.")
    return {"ready": ready, "questions": questions, "assumptions": assumptions, "next": nxt}
