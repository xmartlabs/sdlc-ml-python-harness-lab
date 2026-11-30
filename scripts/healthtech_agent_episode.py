"""A built agent plays an intake persona over HTTP; the lab grades the episode.

    python scripts/healthtech_agent_episode.py --case intake-play-t2 --agent intake \\
        --base-url http://localhost:8000 --intake-id <flow> \\
        [--token <demo-user token>] [--router-model <id>] [--max-turns 80] \\
        [--out data/agent-episodes/<id>]

    python scripts/healthtech_agent_episode.py --case intake-play-t2 --agent r4d \\
        --base-url http://localhost:8080 --r4d-model <id> [--router-model <id>]

``--base-url`` has no default: the script never targets a deployed environment
on its own. Questions the agent does not label with a field are classified by a
router model through the lab's gateway (``GATEWAY_BASE_URL``/``GATEWAY_TOKEN``),
at temperature 0. The ``r4d`` agent labels nothing, so it needs the gateway.

Writes ``.intake/actions.jsonl``, ``agent_transcript.jsonl``, ``intake.json``
(the grader's report) and ``report.json`` to the output directory, and prints
the rung table. The ``canary`` rung is skipped (there is no agent container).
Exit 0 when the episode was graded, 124 when it could not be (the agent or the
router was unreachable, the adapter maps no lab form (``unsupported_form``), or
the persona unreadable), 2 on a usage error.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from harness_lab_app import healthtech_agents as agents

if TYPE_CHECKING:
    from collections.abc import Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
CASES = ("intake-play-t1", "intake-play-t2", "intake-play-t3")
INCONCLUSIVE = 124
ROUTER_TIMEOUT_SECONDS = 60


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="A built agent plays an intake persona; the lab grades it."
    )
    parser.add_argument("--case", required=True, choices=CASES)
    parser.add_argument("--agent", required=True, choices=("intake", "r4d"))
    parser.add_argument(
        "--base-url",
        required=True,
        help="The agent's base URL, e.g. http://localhost:8000 (no default).",
    )
    parser.add_argument("--intake-id", help="intake: the published flow to start.")
    parser.add_argument(
        "--token",
        help="intake: a demo-user bearer token, when the server has demo auth on.",
    )
    parser.add_argument("--r4d-model", help="r4d: the llm_model_core to request.")
    parser.add_argument(
        "--language", help="r4d: the idioma to send (default: the persona's)."
    )
    parser.add_argument(
        "--router-model",
        help="The gateway model that classifies unlabelled questions "
        "(default: the lab's summary model).",
    )
    parser.add_argument("--max-turns", type=int, default=agents.DEFAULT_MAX_TURNS)
    parser.add_argument("--out", type=Path, help="Output directory.")
    return parser


def _router(model: str | None) -> Callable[[str], str] | None:
    """A temperature-0 gateway call, or None when no gateway is configured."""
    from harness_lab_app import llm_transport

    gateway = llm_transport.gateway_config()
    if gateway is None:
        return None
    base, token = gateway
    chosen = model or llm_transport.default_summary_model("gateway")

    def ask(prompt: str) -> str:
        # One retry, as for the agent's own calls; then the episode is a
        # provider error, never a grade.
        last: Exception | None = None
        for _attempt in range(2):
            try:
                return llm_transport.gateway_chat(
                    base,
                    token,
                    chosen,
                    system="",
                    user=prompt,
                    timeout=ROUTER_TIMEOUT_SECONDS,
                    temperature=0,
                )
            except llm_transport.TransportError as error:
                last = error
        raise agents.ProviderError(f"router: {last} (after one retry)") from last

    return ask


def _adapter(args: argparse.Namespace, language: str) -> agents.AgentAdapter:
    if args.agent == "intake":
        return agents.IntakeAgentAdapter(
            args.base_url, args.intake_id, token=args.token
        )
    return agents.R4dAgentAdapter(
        args.base_url, args.r4d_model, args.language or language
    )


def _print_table(report: dict[str, Any]) -> None:
    episode = report["episode"]
    print(f"{report['case_id']} · {report['agent']} · episode {episode['status']}")
    if report["status"] != "graded":
        print(f"not graded: {report.get('reason', '')}")
        return
    for name, rung in report["rungs"].items():
        print(f"  {rung['result'].upper():<12} {name:<14} {rung['detail']}")
    print(
        f"{report['passed']}/{report['graded']} rungs · {report['asks']} asks "
        f"(par {report['par_asks']}) · router {episode['routed_by_router']}, "
        f"hint {episode['routed_by_hint']}, neutral {episode['neutral_replies']}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if not args.base_url.strip():
        parser.error("--base-url must not be empty")
    if args.agent == "intake" and not args.intake_id:
        parser.error("--intake-id is required with --agent intake")
    if args.agent == "r4d" and not args.r4d_model:
        parser.error("--r4d-model is required with --agent r4d")
    if args.max_turns < 1:
        parser.error("--max-turns must be at least 1")

    case_dir = REPO_ROOT / "benchmarks" / args.case
    try:
        persona = agents.load_case_persona(case_dir)
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return INCONCLUSIVE
    try:
        adapter = _adapter(args, str(persona.get("language") or "en"))
    except ValueError as error:
        parser.error(str(error))

    router = _router(args.router_model)
    if router is None and args.agent == "r4d":
        print(
            "error: the r4d agent names no field, so every question needs the "
            "router; set GATEWAY_BASE_URL and GATEWAY_TOKEN (see .env).",
            file=sys.stderr,
        )
        return 2
    if router is None:
        print(
            "note: no gateway configured. A question on a field outside the "
            "intake map (including a step id the map does not know) gets the "
            "patient's neutral reply and no ask is logged; the agent will "
            "likely re-ask, and the episode may run to --max-turns.",
            file=sys.stderr,
        )

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = args.out or (
        REPO_ROOT / "data" / "agent-episodes" / f"{args.case}-{args.agent}-{stamp}"
    )
    report = agents.run_and_grade(
        case_dir,
        adapter,
        router,
        out_dir,
        agent_name=args.agent,
        max_turns=args.max_turns,
    )
    _print_table(report)
    print(f"report: {Path(out_dir) / agents.REPORT}")
    return 0 if report["status"] == "graded" else INCONCLUSIVE


if __name__ == "__main__":
    sys.exit(main())
