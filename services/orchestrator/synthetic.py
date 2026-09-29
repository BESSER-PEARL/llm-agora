"""Scripted outputs for local demos; no model or external source is called."""

from __future__ import annotations

from typing import Any

from services.orchestrator.policy_compiler import _role


SCENARIOS = {"support", "reject", "split", "missing", "risk"}


def _source_ids(scenario: str, vote: str) -> list[str]:
    if scenario == "risk":
        return ["SYN-H1", "SYN-H2"]
    if scenario == "split":
        return ["SYN-01"] if vote == "approve" else ["SYN-03"]
    if scenario == "support":
        return ["SYN-01", "SYN-02"]
    return ["SYN-01"]


def _detail(role: str, scenario: str, vote: str, agent_index: int) -> str:
    if scenario == "risk":
        return "Supports the research summary as a draft, while flagging a possible medication interaction for human assessment."
    if vote == "approve":
        position = ("Finds the claim traceable to the cited synthetic record."
                    if agent_index % 2 == 0 else
                    "Finds the summary internally consistent with the synthetic verification note.")
    else:
        position = ("Disputes the interpretation of a conflicting synthetic record."
                    if scenario == "split" else
                    "Identifies an unsupported assertion in the candidate summary.")
    if role == "Solvers":
        return f"Independent solver: {position}"
    if role == "Blinded reviewers":
        return f"Blinded review of anonymized findings: {position}"
    if role == "Evidence verifiers":
        return f"Source provenance check: {position}"
    if role == "Approval gate":
        return f"Release gate assessment: {position}"
    if role.startswith("Resolution"):
        return f"Reassessment after seeing preserved dissent: {position}"
    return f"Independent assessment: {position}"


def scripted_outputs(config: dict[str, Any], scenario_id: str) -> list[dict[str, Any]]:
    if scenario_id not in SCENARIOS:
        raise ValueError("Unknown synthetic scenario")
    outputs: list[dict[str, Any]] = []
    for layer_index, layer in enumerate(config["layers"]):
        count = layer["agentCount"]
        role = _role(config["templateId"], layer_index, len(config["layers"]))
        for agent_index in range(count):
            record = {
                "policyId": f"policy_l{layer_index + 1}",
                "participantId": f"agent_l{layer_index + 1}_{agent_index + 1:02d}",
            }
            if scenario_id == "missing":
                record["kind"] = "invalid" if agent_index % 2 == 0 else "abstain"
                record["rationale"] = ("Structured response failed validation and was excluded from the ballot."
                                       if record["kind"] == "invalid" else
                                       "The agent declared insufficient evidence and cast no vote.")
                record["sourceIds"] = []
            else:
                record["kind"] = "vote"
                if scenario_id in {"support", "risk"}:
                    record["vote"] = "approve"
                elif scenario_id == "reject":
                    record["vote"] = "approve" if agent_index == count - 1 and count > 2 else "reject"
                else:
                    record["vote"] = "approve" if agent_index % 2 == 0 and count > 1 else "reject"
                record["rationale"] = _detail(role, scenario_id, record["vote"], agent_index)
                record["sourceIds"] = _source_ids(scenario_id, record["vote"])
            outputs.append(record)
    return outputs
