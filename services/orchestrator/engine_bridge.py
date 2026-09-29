"""Evaluate synthetic, complete policy ballots with the existing Decision Engine.

This is a compatibility harness, not a production execution service. It feeds
already validated fixture outputs to the engine after each layer closes. The
engine remains the sole source of each governed accept/reject result.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _load_engine() -> tuple[Any, Any, Any, Any, Any]:
    try:
        from antlr4 import CommonTokenStream, InputStream
        from antlr4.error.ErrorListener import ErrorListener
        from governancedsl.grammar import govdslLexer, govdslParser
        from governance.engine.parsing import parse_text
        from governance.engine.semantics.runtime_metamodel import Interaction
    except ModuleNotFoundError as error:
        raise RuntimeError(
            "Governance packages are missing from this Python environment. "
            "Install services/orchestrator/requirements.txt in the active Conda environment."
        ) from error

    return CommonTokenStream, InputStream, ErrorListener, (govdslLexer, govdslParser, parse_text), Interaction


def _parse_policy(dsl: str) -> Any:
    CommonTokenStream, InputStream, ErrorListener, grammar, _ = _load_engine()
    lexer_type, parser_type, parse_text = grammar

    class CollectErrors(ErrorListener):
        def __init__(self) -> None:
            self.messages: list[str] = []

        def syntaxError(self, recognizer: Any, offendingSymbol: Any, line: int,
                        column: int, msg: str, e: Any) -> None:
            self.messages.append(f"line {line}:{column}: {msg}")

    errors = CollectErrors()
    lexer = lexer_type(InputStream(dsl))
    lexer.removeErrorListeners()
    lexer.addErrorListener(errors)
    parser = parser_type(CommonTokenStream(lexer))
    parser.removeErrorListeners()
    parser.addErrorListener(errors)
    parser.governance()
    if errors.messages:
        raise ValueError("Invalid Governance DSL: " + "; ".join(errors.messages))
    policies = parse_text(dsl)
    if len(policies) != 1:
        raise ValueError(f"Expected one root policy; found {len(policies)}")
    return next(iter(policies))


def _decision_name(value: Any) -> str:
    if value is None:
        return "undecided"
    return "accepted" if value._accepted else "rejected"


def evaluate_fixture(fixture: dict[str, Any]) -> dict[str, Any]:
    """Return an audit of real engine evaluation for one exported mock-up case."""
    if fixture.get("schemaVersion") != "0.1.0":
        raise ValueError("Unsupported fixture schema version")
    workflow = fixture["workflow"]
    config = fixture["config"]
    if workflow.get("schemaVersion") != "0.1.0" or config.get("schemaVersion") != "0.1.0":
        raise ValueError("Unsupported workflow/config schema version")
    root = _parse_policy(fixture["dsl"])
    _, _, _, _, Interaction = _load_engine()

    layers = workflow["layers"]
    config_layers = config["layers"]
    if len(layers) != len(config_layers):
        raise ValueError("Workflow/config layer count differs")
    composed = hasattr(root, "phases")
    phases = list(root.phases) if composed else [root]
    if len(phases) != len(layers):
        raise ValueError("DSL/workflow phase count differs")
    if composed and root.name != "deliberation_policy":
        raise ValueError("Unexpected composed policy ID")
    if composed and root.require_all != (config["templateId"] != "consensus"):
        raise ValueError("DSL composition differs from template")
    if composed and (root.sequential != (config["templateId"] != "panel") or root.carry_over):
        raise ValueError("DSL execution order or carry-over differs from template")
    if root.scope.name != workflow["scopeId"] or workflow["candidateId"] != "candidate_001":
        raise ValueError("Unexpected scope or candidate ID")

    by_policy: dict[str, Any] = {}
    individuals: set[Any] = set()
    allowed_pairs: set[tuple[str, str]] = set()
    for index, (phase, layer, config_layer) in enumerate(zip(phases, layers, config_layers)):
        expected_id = f"policy_l{index + 1}"
        expected_agents = [f"agent_l{index + 1}_{agent + 1:02d}" for agent in range(config_layer["agentCount"])]
        parsed_agents = {participant.name for participant in phase.participants}
        if (phase.name != expected_id or layer["policyId"] != expected_id
                or layer["id"] != config_layer["id"] or layer["agentIds"] != expected_agents
                or parsed_agents != set(expected_agents)
                or type(phase).__name__ != config_layer["procedure"]):
            raise ValueError(f"DSL, workflow, and config disagree in layer {index + 1}")
        minimums = [condition.min_participants for condition in phase.conditions
                    if type(condition).__name__ == "MinimumParticipant"]
        if minimums != [config_layer["agentCount"]]:
            raise ValueError(f"Unexpected minimum participation in {expected_id}")
        deadlines = [condition for condition in phase.conditions
                     if type(condition).__name__ == "Deadline"]
        if (len(phase.conditions) != 2 or len(deadlines) != 1
                or deadlines[0].offset != timedelta(days=config_layer.get("deadlineDays", 1))):
            raise ValueError(f"Unexpected conditions in {expected_id}")
        if type(phase.decision_type).__name__ != "BooleanDecision":
            raise ValueError(f"Unexpected decision type in {expected_id}")
        if config_layer["procedure"] != "ConsensusPolicy" and phase.ratio != 0.5:
            raise ValueError(f"Unexpected voting ratio in {expected_id}")
        for participant in phase.participants:
            if (type(participant).__name__ != "Agent"
                    or participant.vote_value != 1.0
                    or participant.confidence != 1.0
                    or participant.autonomy_level != 1.0
                    or participant.explainability != 1.0):
                raise ValueError(f"Unexpected participant weighting in {expected_id}")
        if phase.scope.name != workflow["scopeId"]:
            raise ValueError(f"Scope mismatch in {expected_id}")
        by_policy[expected_id] = phase
        individuals.update(phase.participants)
        allowed_pairs.update((expected_id, participant_id) for participant_id in expected_agents)

    outputs = fixture["outputs"]
    seen: set[tuple[str, str]] = set()
    grouped: dict[str, list[dict[str, Any]]] = {policy_id: [] for policy_id in by_policy}
    for output in outputs:
        pair = (output.get("policyId"), output.get("participantId"))
        if pair not in allowed_pairs:
            raise ValueError(f"Unknown policy/participant pair: {pair}")
        if pair in seen:
            raise ValueError(f"Duplicate agent output: {pair}")
        seen.add(pair)
        kind = output.get("kind")
        if kind not in {"vote", "invalid", "abstain"}:
            raise ValueError(f"Unknown output kind: {kind}")
        if kind == "vote" and output.get("vote") not in {"approve", "reject"}:
            raise ValueError(f"Invalid vote from {pair}")
        if kind != "vote" and output.get("vote") is not None:
            raise ValueError(f"Non-vote output contains a vote: {pair}")
        grouped[pair[0]].append(output)

    interaction = Interaction()
    interaction.register_individuals(individuals)
    creator = interaction.get_or_create_dynamic_individual("fixture_creator")
    collab = interaction.propose(creator, 1, root.scope, "Synthetic named candidate", None)
    if composed:
        collab.ballot_boxes[root] = set()

    audit_phases: list[dict[str, Any]] = []
    for phase, layer in zip(phases, layers):
        collab.ballot_boxes[phase] = set()
        phase_outputs = grouped[phase.name]
        counts = Counter(output["kind"] for output in phase_outputs)
        votes = [output for output in phase_outputs if output["kind"] == "vote"]
        for output in votes:
            individual = interaction.get_or_create_dynamic_individual(output["participantId"])
            collab.vote(individual, output["vote"] == "approve", output.get("rationale", ""))

        eligible = len(layer["agentIds"])
        # Parsed MinimumParticipant currently has no evaluation mode and is
        # skipped by check_conditions. A partial ballot can therefore be
        # accepted based on votes cast; keep it out of governed evaluation.
        complete = len(votes) == eligible
        decision = interaction.make_decision(collab, phase, None) if complete else None
        audit_phases.append({
            "policyId": phase.name,
            "procedure": type(phase).__name__,
            "eligible": eligible,
            "approvals": sum(output["vote"] == "approve" for output in votes),
            "rejections": sum(output["vote"] == "reject" for output in votes),
            "invalidOutputs": counts["invalid"],
            "abstentions": counts["abstain"],
            "missingOutputs": eligible - len(phase_outputs),
            "closureReason": "all_valid_votes" if complete else "scripted_deadline",
            "decision": _decision_name(decision),
            "evaluatedByEngine": complete,
        })

    # Until the upstream engine enforces minimum participation itself, an
    # incomplete phase must never let an OR composition accept the run.
    all_phases_complete = all(phase["evaluatedByEngine"] for phase in audit_phases)
    root_decision = (interaction.compose_decision(collab, root) if composed else collab._is_decided) if all_phases_complete else None
    return {
        "schemaVersion": "0.1.0",
        "scenarioId": fixture.get("scenarioId"),
        "rootPolicyId": root.name,
        "phases": audit_phases,
        "engineDecision": _decision_name(root_decision),
        "engineEvaluatedRoot": root_decision is not None,
        "unsubmittedOutputs": len(allowed_pairs - seen),
    }


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python -m services.orchestrator.engine_bridge FIXTURE.json")
    fixture = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(json.dumps(evaluate_fixture(fixture), indent=2))


if __name__ == "__main__":
    main()
