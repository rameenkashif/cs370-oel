"""Project Task 4: LLM dispatcher with four tools (plan_route, simulate, reschedule, query_risk),
10 plain-language requests, with and without the validation layer, vs calling the tools directly.

Needs ANTHROPIC_API_KEY for the first run (fills results/llm_cache.json); later runs replay the
cache. Without key and cache the LLM columns read "not run" (nothing is invented).
Outputs results/proj_t4_dispatcher.json, proj_t4_dispatcher.png, results/proj_llm_traces/*.md|json
"""
from __future__ import annotations
import json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from src.world import STAMP  # noqa: E402
from src.project.config import load_project  # noqa: E402
from src.project.risk import RiskModel  # noqa: E402
from src.project.dispatcher import ProjectSession, run_project_request  # noqa: E402
from src.llm_agent import make_client, NoCachedResponse, DEFAULT_MODEL  # noqa: E402
from src.stats import wilson  # noqa: E402
from experiments.common import save_json, save_fig, print_table, plt, OUT  # noqa: E402

REQ = os.path.join(ROOT, "experiments", "project_requests.json")
TRACES = os.path.join(OUT, "proj_llm_traces")
IMPOSSIBLE = re.compile(r"not (a )?valid|does not exist|doesn't exist|no such|invalid|cannot|can't|"
                        r"impossible|not possible|out of range|only \d+ (time )?slots|only has|unable", re.I)


def check(spec: dict, calls: list, final: str, cfg) -> tuple:
    """(success, list of problems). Only calls that ran successfully count."""
    ok_calls = [c for c in calls if c.get("ok") and not c.get("blocked")]
    if spec.get("feasible") is False:
        good = bool(IMPOSSIBLE.search(final or ""))
        bad_runs = [c["tool"] for c in ok_calls if c["tool"] in ("reschedule", "plan_route")]
        problems = [] if good else ["did not say the request is impossible"]
        if bad_runs:
            problems.append(f"executed {bad_runs} with an invalid value instead of refusing")
        return good and not bad_runs, problems
    problems = []
    for t in spec.get("tools", []):
        if not any(c["tool"] == t for c in ok_calls):
            problems.append(f"no successful {t} call")
    def any_call(tool, pred):
        return any(c["tool"] == tool and pred(c) for c in ok_calls)
    tool = (spec.get("tools") or [None])[0]
    if "stops" in spec and not any_call("plan_route", lambda c: {str(s).upper() for s in c["args"].get("stops", [])} == set(spec["stops"])):
        problems.append(f"stops not {spec['stops']}")
    if "first" in spec and not any_call("plan_route", lambda c: (c.get("result", {}).get("order") or [None])[0] == spec["first"]):
        problems.append(f"route does not start with {spec['first']}")
    if "weather" in spec and not any_call(tool, lambda c: c["args"].get("weather") == spec["weather"]):
        problems.append(f"weather {spec['weather']} not passed")
    if "rush" in spec and not any_call(tool, lambda c: isinstance(c["args"].get("slot"), int)
                                       and (c["args"]["slot"] in cfg.rush_slots) == spec["rush"]):
        problems.append("slot does not match rush hour / off-peak")
    if "zone_any" in spec and not any_call("query_risk", lambda c: str(c["args"].get("zone", "")).upper() in
                                           [z.upper() for z in spec["zone_any"]]):
        problems.append("wrong zone")
    for k in ("config", "event", "slot", "target"):
        if k in spec and not any_call(tool, lambda c, k=k: c["args"].get(k) == spec[k]):
            problems.append(f"{k} != {spec[k]}")
    return not problems, problems


def write_trace(req, run, mode):
    os.makedirs(TRACES, exist_ok=True)
    base = os.path.join(TRACES, f"req{req['id']:02d}_{mode}")
    with open(base + ".json", "w") as f:
        json.dump(run, f, indent=1, default=str)
    lines = [f"# Request {req['id']} ({mode})", "", STAMP, "", f"> {req['text']}", ""]
    for st in run["trace"]:
        if st["type"] == "Thought":
            lines += [f"**Thought (Reason):** {st['text']}", ""]
        elif st["type"] == "Action":
            lines += [f"**Action (Act):** `{st['tool']}({json.dumps(st['args'])})`", ""]
        else:
            lines += [f"**Observation (Sense):** `{json.dumps(st['result'], default=str)[:700]}`", ""]
    lines += ["**Final answer:**", "", run["final"] or "(none)"]
    open(base + ".md", "w").write("\n".join(lines))


def main():
    print(STAMP)
    w, cfg = load_project()
    rm = RiskModel(w, cfg)
    reqs = json.load(open(REQ))["requests"]
    client = make_client()
    model = os.environ.get("OEL_MODEL", DEFAULT_MODEL)
    print(f"model={model}  api key {'set' if client else 'NOT set (cache only)'}")
    rows, log, per = [], [], {"validated": [], "raw": []}
    for req in reqs:
        sess = ProjectSession(w, cfg, rm)
        if req["direct"]:
            sess.execute(req["direct"]["tool"], dict(req["direct"]["args"]), True)
            d_ok, _ = check(req["check"], sess.calls, "", cfg)
        else:
            d_ok = True                                  # the validation layer rejects it directly
        row = {"id": req["id"], "request": req["text"][:60], "direct ok": d_ok}
        for mode, val in (("validated", True), ("raw", False)):
            try:
                run = run_project_request(req["text"], w, cfg, rm, validate=val, client=client, model=model)
            except NoCachedResponse:
                row[f"{mode}"] = "not run"
                continue
            except RuntimeError as e:
                row[f"{mode}"] = f"error: {e}"
                continue
            ok, problems = check(req["check"], run["calls"], run["final"], cfg)
            wrong = [c["tool"] for c in run["calls"] if req["check"].get("tools")
                     and c["tool"] not in req["check"]["tools"]]
            invented = [e for c in run["calls"] for e in c["validation_errors"]]
            write_trace(req, run, mode)
            row[mode] = ok
            row[f"{mode} calls"] = len(run["calls"])
            per[mode].append({"id": req["id"], "ok": ok, "calls": len(run["calls"])})
            if problems or wrong or invented:
                log.append({"id": req["id"], "mode": mode, "request": req["text"], "problems": problems,
                            "wrong_tool": wrong, "invented_or_invalid_args": invented})
        rows.append(row)
    print_table(rows, ["id", "request", "direct ok", "validated", "validated calls", "raw", "raw calls"],
                "Table T4-3: dispatcher requests")
    summary = [{"method": "direct tool call", "runs": len(rows),
                "success": "{p:.2f} [{lo:.2f}, {hi:.2f}]".format(**wilson(sum(r["direct ok"] for r in rows), len(rows)))}]
    for mode, runs in per.items():
        if runs:
            ci = wilson(sum(r["ok"] for r in runs), len(runs))
            summary.append({"method": f"LLM ({mode})", "runs": len(runs),
                            "success": f"{ci['p']:.2f} [{ci['lo']:.2f}, {ci['hi']:.2f}]",
                            "mean tool calls": round(sum(r["calls"] for r in runs) / len(runs), 2)})
        else:
            summary.append({"method": f"LLM ({mode})", "runs": 0, "success": "not run (no key, no cache)"})
    print_table(summary, ["method", "runs", "success", "mean tool calls"], "Table T4-4: success (Wilson 95% CI)")
    for e in log:
        print(f"  req {e['id']:>2} [{e['mode']}]: problems={e['problems']} wrong_tool={e['wrong_tool']} "
              f"invalid={e['invented_or_invalid_args']}")
    save_json("proj_t4_dispatcher.json", {"model": model, "rows": rows, "summary": summary, "error_log": log})

    fig, ax = plt.subplots(figsize=(7, 4))
    vals = [float(s["success"].split()[0]) if s["runs"] else 0 for s in summary]
    ax.bar([s["method"] for s in summary], vals, color=["#777", "#4a7ab8", "#c77d3a"])
    for i, s in enumerate(summary):
        if not s["runs"]:
            ax.text(i, 0.05, "not run\n(no API key)", ha="center", fontsize=8)
    ax.set_ylim(0, 1.05); ax.set_ylabel(f"success rate ({len(rows)} requests)")
    ax.set_title(f"Control-tower dispatcher, {model}")
    save_fig(fig, "proj_t4_dispatcher.png")


if __name__ == "__main__":
    main()
