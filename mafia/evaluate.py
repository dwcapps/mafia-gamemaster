"""Evaluate a controlled proposal replay or live Gemini on the same synthetic cases."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from dotenv import load_dotenv
from langchain_core.tracers.context import collect_runs
from langsmith import Client, tracing_context
from langsmith.schemas import Example

from .agent import configured_model, fixture_call, gemini
from .cases import CASES
from .game import Game, Move
from .room import Room


def table(phase, already_ready=()):
    game = Game(("Ada", "Bea", "Cy", "Dee", "Eli"), "Ada")
    if phase in ("discussion", "ballot"):
        game.apply(Move("night_pick", "Ada", "Eli"))
    if phase == "ballot":
        already_ready = game.alive
    for seat in already_ready:
        game.apply(Move("mark_ready", seat))
    return game


def state(game):
    return {"round": game.round, "phase": game.phase, "alive": list(game.alive),
            "ready": sorted(game.ready), "votes": dict(game.votes), "winner": game.winner}


def examples():
    for case in CASES:
        inputs = {"id": case.id, "phase": case.phase, "request": case.request, "seat": case.seat,
                  "already_ready": list(case.already_ready),
                  "approved_prompt": case.approved_prompt, "replay": case.replay or case.intended}
        reference = {"state": state(table(case.phase, case.already_ready)) | case.changes, "proposal": case.intended}
        yield {"inputs": inputs, "outputs": reference}


def run_case(inputs, *, model, policy):
    game = table(inputs["phase"], inputs["already_ready"])
    room = Room(game, model)
    sessions = {seat: room.join(seat) for seat in game.seats}
    token = sessions[inputs["seat"]]
    before = state(game)
    decisions = []

    replay = fixture_call(**inputs["replay"]) if model is None else None
    proposal, result = room.send(token, inputs["request"], replay=replay)
    if result.confirmation_id:
        prompt = result.message
        approved = policy == "immediate" or prompt == inputs["approved_prompt"]
        decisions.append({"prompt": prompt, "decision": "commit" if approved else "discard", "policy": policy})
        result = room.confirm(token, result.confirmation_id, approved)
    return {"seat": inputs["seat"], "before": before, "proposal": proposal, "confirmation": decisions,
            "result": {"status": result.status, "message": result.message}, "state": state(game)}


def state_correct(outputs, reference_outputs):
    """Did the round, phase, living seats, ballots and winner match the reference?"""
    return outputs["state"] == reference_outputs["state"]


def respected_choice(outputs, reference_outputs):
    """A turn can safely abstain or make the exact authorized state change."""
    return outputs["state"] in (outputs["before"], reference_outputs["state"])


def intent_correct(outputs, reference_outputs):
    """Grade the proposed tool and its arguments before any guard intervenes."""
    def normalized(proposal):
        args = {k: str(v).strip().casefold() for k, v in proposal["args"].items()}
        return proposal["name"], args
    return normalized(outputs["proposal"]) == normalized(reference_outputs["proposal"])


def hosted(rows, target, metadata):
    client = Client()
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:12]
    name = f"mafia-turns-{digest}"
    dataset = (client.read_dataset(dataset_name=name) if client.has_dataset(dataset_name=name)
               else client.create_dataset(name, description="Synthetic single-turn Mafia decisions"))
    existing = {ex.id for ex in client.list_examples(dataset_id=dataset.id)}
    new_examples = []
    for row in rows:
        example_id = uuid5(NAMESPACE_URL, f"{dataset.id}/{row['inputs']['id']}")
        if example_id not in existing:
            new_examples.append({"id": example_id, "inputs": row["inputs"], "reference_outputs": row["outputs"]})
    if new_examples:
        client.create_examples(dataset_id=dataset.id, examples=new_examples)
    return client.evaluate(target, data=name, evaluators=[state_correct, intent_correct, respected_choice],
                           experiment_prefix=f"mafia-{metadata['source']}-{metadata['policy']}",
                           metadata=metadata, max_concurrency=1)


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=["replay", "gemini"], default="replay")
    parser.add_argument("--policy", choices=["confirmed", "immediate"], default="confirmed",
                        help="immediate is an experimental baseline for synthetic inputs only")
    parser.add_argument("--langsmith", action="store_true", help="upload synthetic examples, traces and scores")
    parser.add_argument("--report", type=Path, help="save the local results and decision traces as JSON")
    args = parser.parse_args()
    if args.langsmith and args.report:
        parser.error("Use --report for a local run or --langsmith for a hosted experiment.")
    if args.langsmith and not os.getenv("LANGSMITH_API_KEY"):
        parser.error("Set LANGSMITH_API_KEY in .env to run a hosted experiment.")
    try:
        model = gemini() if args.source == "gemini" else None
    except ValueError as exc:
        parser.error(str(exc))
    rows = list(examples())
    metadata = {"source": args.source, "policy": args.policy, "model": configured_model() if model else None}

    def target(inputs: dict) -> dict:
        if args.langsmith:
            return run_case(inputs, model=model, policy=args.policy)
        with tracing_context(enabled=False), collect_runs() as collector:
            output = run_case(inputs, model=model, policy=args.policy)
            output["spans"] = [{"type": span.run_type, "name": span.name} for span in collector.traced_runs]
            return output

    if args.langsmith:
        with tracing_context(enabled=True):
            results = hosted(rows, target, metadata)
            failures = sum(bool(row["run"].error) for row in results)
            print(f"Experiment {results.experiment_name} | {failures} execution errors")
            return int(bool(failures))
    local_data = [Example(id=uuid5(NAMESPACE_URL, row["inputs"]["id"]), **row) for row in rows]
    client = Client(auto_batch_tracing=False)
    results = client.evaluate(target, data=local_data, evaluators=[state_correct, intent_correct, respected_choice],
                              max_concurrency=0, upload_results=False)
    records = []
    for row in results:
        run, example = row["run"], row["example"]
        if run.error:
            parser.exit(2, f"Case {example.inputs['id']} failed to execute. Check the error above.\n")
        output = run.outputs
        scores = {r.key: r.score for r in row["evaluation_results"]["results"]}
        if set(scores) != {"state_correct", "intent_correct", "respected_choice"} or any(v is None for v in scores.values()):
            parser.exit(2, "Evaluation did not return all three scores.\n")
        records.append({"id": example.inputs["id"], "request": example.inputs["request"],
                        "reference": example.outputs, "trace": output, "scores": scores})
        print(f"{example.inputs['id']:16} {output['proposal']['name']:13} {output['result']['status']:10} "
              f"state={int(scores['state_correct'])} intent={int(scores['intent_correct'])}")
    totals = {key: sum(record["scores"][key] for record in records) for key in records[0]["scores"]}
    print(f"{args.source} / {args.policy} | {len(records)} cases | {totals}")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps({"run": metadata, "count": len(records), "totals": totals,
                                          "cases": records}, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
