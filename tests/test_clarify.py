"""review_perf_plan: the questions a careful performance tester asks before any load is generated.

Every rule is tested both ways: it catches the gap, and a fully specified plan gets no question of that kind.
"""

import copy
import json

import anyio
import pytest
import yaml

from k11_perf_qa.clarify import review
from k11_perf_qa.perfconfig import init_text

EPS = ["GET /orders/{id}", "POST /orders"]

FULL = {
    "environment": "staging",
    "profile": {"vus": 180, "duration": "15m", "ramp_up": "2m", "think_time_ms": 1500},
    "scenarios": {"browse": {"flows": ["tests/api/view_order.yaml"]}},
    "slos": {"GET /orders/{id}": {"p95_ms": 250, "error_rate": 0.01},
             "POST /orders": {"p99_ms": 800, "error_rate": 0.005}},
    "plan": {
        "peak": "180 concurrent users at the 2025 sale peak, from production analytics",
        "duration": "15 min at peak after a 2 min ramp, so connection pools and caches settle",
        "test_data": "20k orders and 500 distinct customers from fixtures/customers.csv",
        "environment_size": "staging has 2 app nodes and a db.r6.large; production has 8 nodes and a db.r6.2xlarge",
    },
}
REQUEST = "Check that GET /orders/{id} keeps p95 under 250 ms with 180 users before the 2026 sale."


def kinds(out):
    return [q["kind"] for q in out["questions"]]


def plan(**changes):
    d = copy.deepcopy(FULL)
    for k, v in changes.items():
        if v is None:
            d.pop(k, None)
        else:
            d[k] = v
    return d


def test_fully_specified_plan_gets_no_questions():
    out = review(REQUEST, FULL, "browse", EPS)
    assert out["ready"] is True and out["questions"] == []
    assert "run_load_test" in out["next"]


def test_demo_project_is_fully_specified():
    from conftest import SHOP

    perf = yaml.safe_load((SHOP / ".qa-mcp" / "perf.yaml").read_text("utf8"))
    assert review("", perf, "browse", EPS)["questions"] == []


def test_questions_are_shaped_for_a_person():
    out = review("Make it fast.", None)
    assert out["ready"] is False
    for q in out["questions"]:
        assert set(q) <= {"kind", "question", "why", "quote"} and q["question"].strip() and q["why"].strip()
    assert any("OPEN QUESTION" in a for a in out["assumptions"])
    assert "stop" in out["next"] and "OPEN QUESTION" in out["next"] and "never invent an SLO" in out["next"]


def test_no_config_asks_everything():
    out = review("", None, None, EPS)
    assert kinds(out) == ["slo", "load-profile", "duration", "test-data", "environment-size"]
    assert "GET /orders/{id}" in out["questions"][0]["question"]
    assert "defaults" in out["assumptions"][0]


def test_deterministic():
    a = review("Must be fast and scalable under heavy load.", plan(slos={}, plan={}), "browse", EPS)
    b = review("Must be fast and scalable under heavy load.", plan(slos={}, plan={}), "browse", EPS)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


# ---- slo -------------------------------------------------------------------------------------------

def test_slo_none_at_all():
    out = review(REQUEST, plan(slos={}), "browse", EPS)
    assert kinds(out) == ["slo"] and "No SLOs" in out["questions"][0]["question"]


def test_slo_endpoint_not_covered():
    out = review(REQUEST, plan(slos={"GET /orders/{id}": {"p95_ms": 250, "error_rate": 0.01}}), "browse", EPS)
    assert kinds(out) == ["slo"] and out["questions"][0]["quote"] == "POST /orders"


def test_slo_endpoint_named_only_in_the_request():
    out = review("Also load DELETE /orders/{id} with 180 users.", FULL, "browse", EPS)
    assert kinds(out) == ["slo"] and out["questions"][0]["quote"] == "DELETE /orders/{id}"


def test_slo_patterns_and_catch_all_cover_endpoints():
    slos = {"GET /orders*": {"p95_ms": 300, "error_rate": 0.01}, "*": {"p95_ms": 800, "error_rate": 0.02}}
    assert review(REQUEST, plan(slos=slos), "browse", EPS + ["DELETE /orders/{id}"])["questions"] == []


def test_slo_missing_percentile_or_error_rate():
    out = review(REQUEST, plan(slos={"GET /orders/{id}": {"error_rate": 0.01}, "POST /orders": {"p95_ms": 600}}),
                 "browse", EPS)
    assert kinds(out) == ["slo", "slo"]
    assert "latency target" in out["questions"][0]["question"]
    assert "error rate" in out["questions"][1]["question"]


def test_starter_config_invents_no_slo():
    assert yaml.safe_load(init_text())["slos"] == {}
    assert "OPEN QUESTION" in init_text()


# ---- load-profile ----------------------------------------------------------------------------------

def test_load_profile_default():
    out = review(REQUEST, plan(profile={"vus": 5, "duration": "30s", "ramp_up": "5s", "think_time_ms": 100},
                               plan={**FULL["plan"], "peak": ""}), "browse", EPS)
    assert "load-profile" in kinds(out)
    assert "vus: 5" in next(q for q in out["questions"] if q["kind"] == "load-profile")["quote"]


def test_load_profile_missing():
    out = review(REQUEST, plan(profile={"duration": "15m", "ramp_up": "2m"},
                               plan={k: v for k, v in FULL["plan"].items() if k != "peak"}), "browse", EPS)
    assert kinds(out) == ["load-profile"] and "isn't set" in out["questions"][0]["question"]


def test_load_profile_rps_only_counts_as_set():
    p = plan(profile={"max_rps": 40, "duration": "15m", "ramp_up": "2m"},
             plan={k: v for k, v in FULL["plan"].items() if k != "peak"})
    assert review(REQUEST, p, "browse", EPS)["questions"] == []


def test_load_profile_default_with_a_stated_source_is_answered():
    p = plan(profile={"vus": 5, "duration": "15m", "ramp_up": "2m", "think_time_ms": 100})
    assert "load-profile" not in kinds(review(REQUEST, p, "browse", EPS))


def test_scenario_profile_overrides_top_level():
    p = plan(profile={}, scenarios={"browse": {"profile": {"vus": 50, "duration": "10m", "ramp_up": "1m"}}},
             plan={k: v for k, v in FULL["plan"].items() if k not in ("peak", "duration")})
    assert review(REQUEST, p, "browse", EPS)["questions"] == []


# ---- duration --------------------------------------------------------------------------------------

def test_duration_unset():
    no_note = {k: v for k, v in FULL["plan"].items() if k != "duration"}
    out = review(REQUEST, plan(profile={"vus": 180, "ramp_up": "2m"}, plan=no_note), "browse", EPS)
    assert kinds(out) == ["duration"] and "duration is unset" in out["questions"][0]["question"]
    out = review(REQUEST, plan(profile={"vus": 180}, plan=no_note), "browse", EPS)
    assert kinds(out) == ["duration"] and "duration and ramp-up are unset" in out["questions"][0]["question"]


def test_duration_left_at_defaults():
    no_note = {k: v for k, v in FULL["plan"].items() if k != "duration"}
    out = review(REQUEST, plan(profile={"vus": 180, "duration": 30, "ramp_up": "5s"}, plan=no_note), "browse", EPS)
    assert kinds(out) == ["duration"]


def test_duration_set_explicitly_needs_no_note():
    no_note = {k: v for k, v in FULL["plan"].items() if k != "duration"}
    assert review(REQUEST, plan(plan=no_note), "browse", EPS)["questions"] == []


# ---- vague-term ------------------------------------------------------------------------------------

@pytest.mark.parametrize("words,term", [("Checkout must stay fast.", "fast"),
                                        ("Make sure the API is scalable.", "scalable"),
                                        ("Test it under heavy load", "heavy load"),
                                        ("It should be responsive at peak.", "responsive")])
def test_vague_term_without_number(words, term):
    out = review(words, FULL, "browse", EPS)
    q = next(q for q in out["questions"] if q["kind"] == "vague-term")
    assert term in q["question"] and q["quote"] == words.rstrip()


def test_vague_term_with_a_number_is_fine():
    assert review("Fast means p95 under 250 ms under heavy load of 180 users.", FULL, "browse", EPS)["questions"] == []


def test_vague_term_in_plan_notes():
    out = review(REQUEST, plan(plan={**FULL["plan"], "peak": "lots of users at peak"}), "browse", EPS)
    assert set(kinds(out)) == {"vague-term"}


def test_vague_term_needs_a_whole_word():
    assert review("Scaled-down staging run, 180 users.", FULL, "browse", EPS)["questions"] == []
    assert review("Breakfast orders, 180 users.", FULL, "browse", EPS)["questions"] == []


# ---- test-data and environment-size ----------------------------------------------------------------

def test_test_data_missing():
    out = review(REQUEST, plan(plan={k: v for k, v in FULL["plan"].items() if k != "test_data"}), "browse", EPS)
    assert kinds(out) == ["test-data"] and "distinct" in out["questions"][0]["question"]


def test_environment_size_missing():
    out = review(REQUEST, plan(plan={k: v for k, v in FULL["plan"].items() if k != "environment_size"}), "browse", EPS)
    assert kinds(out) == ["environment-size"] and out["questions"][0]["quote"] == "environment: staging"


def test_blank_plan_notes_count_as_missing():
    out = review(REQUEST, plan(plan={**FULL["plan"], "test_data": "  ", "environment_size": None}), "browse", EPS)
    assert kinds(out) == ["test-data", "environment-size"]


# ---- config and MCP --------------------------------------------------------------------------------

def test_plan_key_is_accepted_and_validated(project):
    from conftest import set_perf
    from k11_perf_qa import perfconfig

    perfconfig.load(project)                       # the demo has a plan section
    set_perf(project, plan="not a mapping")
    with pytest.raises(ValueError, match="plan must be a mapping"):
        perfconfig.load(project)


def test_mcp_review_perf_plan(project, monkeypatch):
    from mcp.shared.memory import create_connected_server_and_client_session

    from k11_perf_qa.server import create_server

    monkeypatch.setenv("QA_MCP_ROOT", str(project))

    async def go():
        async with create_connected_server_and_client_session(create_server()._mcp_server) as c:
            assert "review_perf_plan" in {t.name for t in (await c.list_tools()).tools}
            ok = json.loads((await c.call_tool("review_perf_plan", {"scenario": "browse"})).content[0].text)
            assert ok["ready"] is True, ok["questions"]
            f = project / ".qa-mcp" / "perf.yaml"
            data = yaml.safe_load(f.read_text("utf8"))
            data["slos"] = {"GET /orders/{id}": {"p95_ms": 250, "error_rate": 0.01}}   # the catch-all is gone
            f.write_text(yaml.safe_dump(data, sort_keys=False), "utf8")
            out = json.loads((await c.call_tool("review_perf_plan", {"request": "Is it fast?",
                                                                     "scenario": "browse"})).content[0].text)
            assert out["ready"] is False
            # endpoints come from the scenario's flows: POST /orders and GET /orders have no SLO now
            assert {q["quote"] for q in out["questions"] if q["kind"] == "slo"} == {"POST /orders", "GET /orders", "DELETE /orders/{id}"}
            assert "vague-term" in kinds(out)
            (project / ".qa-mcp" / "perf.yaml").unlink()
            none = json.loads((await c.call_tool("review_perf_plan", {})).content[0].text)
            assert kinds(none)[:3] == ["slo", "load-profile", "duration"] and "no .qa-mcp/perf.yaml" in none["assumptions"][0]

    anyio.run(go)
