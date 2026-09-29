"""Deterministic server-side compiler for the three prototype templates."""

from __future__ import annotations

from typing import Any


TEMPLATES = {
    "panel": (1, 3),
    "review": (2, 4),
    "consensus": (1, 3),
}
PROCEDURES = {"MajorityPolicy", "AbsoluteMajorityPolicy", "ConsensusPolicy"}


def _agent_id(layer_index: int, agent_index: int) -> str:
    return f"agent_l{layer_index + 1}_{agent_index + 1:02d}"


def _role(template: str, index: int, total: int) -> str:
    if template == "panel":
        return "Independent voters" if total == 1 else f"Independent panel {index + 1}"
    if template == "review":
        if index == 0:
            return "Solvers"
        if index == total - 1:
            return "Approval gate"
        return "Blinded reviewers" if index == 1 else "Evidence verifiers"
    return "Consensus attempt" if index == 0 else f"Resolution round {index + 1}"


def _visibility(template: str, index: int) -> str:
    if template == "review" and index > 0:
        return "Candidate and anonymized prior findings; identities hidden"
    if template == "consensus" and index > 0:
        return "Candidate and dissent from the preceding round"
    return "Candidate only; peer outputs hidden until layer closes"


def validate_config(config: dict[str, Any]) -> None:
    if not isinstance(config, dict) or set(config) != {"schemaVersion", "templateId", "layers"}:
        raise ValueError("Expected schemaVersion, templateId, and layers")
    if config["schemaVersion"] != "0.1.0":
        raise ValueError("Unsupported config version")
    template = config["templateId"]
    if not isinstance(template, str) or template not in TEMPLATES:
        raise ValueError("Unknown template")
    layers = config["layers"]
    minimum, maximum = TEMPLATES[template]
    if not isinstance(layers, list) or not minimum <= len(layers) <= maximum:
        raise ValueError(f"{template} requires {minimum}–{maximum} layers")
    for index, layer in enumerate(layers):
        if not isinstance(layer, dict) or not {"id", "agentCount", "procedure"} <= set(layer) or set(layer) - {"id", "agentCount", "procedure", "deadlineDays"}:
            raise ValueError(f"Invalid layer {index + 1}")
        if layer["id"] != f"layer_{index + 1}":
            raise ValueError(f"Unexpected layer ID at layer {index + 1}")
        count = layer["agentCount"]
        if type(count) is not int or not 1 <= count <= 8:
            raise ValueError(f"Layer {index + 1} needs 1–8 agents")
        deadline_days = layer.get("deadlineDays", 1)
        if type(deadline_days) is not int or not 1 <= deadline_days <= 365:
            raise ValueError(f"Layer {index + 1} needs a deadline of 1–365 whole days")
        if not isinstance(layer["procedure"], str) or layer["procedure"] not in PROCEDURES:
            raise ValueError(f"Unknown procedure in layer {index + 1}")
        if template == "consensus" and index == 0 and layer["procedure"] != "ConsensusPolicy":
            raise ValueError("The first consensus layer must use ConsensusPolicy")


def _single_policy(config: dict[str, Any], index: int, nested: bool) -> list[str]:
    layer = config["layers"][index]
    indent = "        " if nested else ""
    participants = ", ".join(_agent_id(index, agent) for agent in range(layer["agentCount"]))
    lines = [
        f'{indent}{layer["procedure"]} policy_l{index + 1} {{',
        *([] if nested else [f"{indent}    Scope: deliberation_demo"]),
        f"{indent}    DecisionType as BooleanDecision",
        f"{indent}    Participant list: {participants}",
        f"{indent}    Conditions:",
        f'{indent}        Deadline: {layer.get("deadlineDays", 1)} days',
        f'{indent}        MinParticipants: {layer["agentCount"]}',
    ]
    if layer["procedure"] != "ConsensusPolicy":
        lines.extend((f"{indent}    Parameters:", f"{indent}        ratio: 0.5"))
    lines.append(f"{indent}}}")
    return lines


def compile_config(config: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    validate_config(config)
    template = config["templateId"]
    layers = config["layers"]
    workflow = {
        "schemaVersion": "0.1.0",
        "templateId": template,
        "candidateId": "candidate_001",
        "scopeId": "deliberation_demo",
        "layers": [
            {
                "id": layer["id"],
                "policyId": f"policy_l{index + 1}",
                "label": f"Layer {index + 1}",
                "role": _role(template, index, len(layers)),
                "agentIds": [_agent_id(index, agent) for agent in range(layer["agentCount"])],
                "visibility": _visibility(template, index),
                "execution": "parallel" if template == "panel" else "sequential",
            }
            for index, layer in enumerate(layers)
        ],
    }
    all_agents = [agent for layer in workflow["layers"] for agent in layer["agentIds"]]
    lines = [
        "Scopes:",
        "    Projects: deliberation_demo",
        "Participants:",
        "    Individuals:",
        *(f'        (Agent) {agent}{"," if index < len(all_agents) - 1 else ""}'
          for index, agent in enumerate(all_agents)),
        "",
    ]
    if len(layers) == 1:
        lines.extend(_single_policy(config, 0, False))
    else:
        lines.extend((
            "ComposedPolicy deliberation_policy {",
            "    Scope: deliberation_demo",
            "    Order:",
            f'        Execution: {"parallel" if template == "panel" else "sequential"}',
            f'        RequireAll: {"false" if template == "consensus" else "true"}',
            "        CarryOver: false",
            "    Phases {",
        ))
        for index in range(len(layers)):
            lines.extend(_single_policy(config, index, True))
            if index < len(layers) - 1:
                lines.append("")
        lines.extend(("    }", "}"))
    return "\n".join(lines) + "\n", workflow
