"""One server-owned candidate-choice policy, compiled from validated form values."""
from services.orchestrator.models import RunConfig

def compile_config(config: RunConfig, candidate_ids: list[str] | None = None) -> str:
    choices = candidate_ids if candidate_ids is not None else [agent.id for agent in config.solutions]
    if not choices or len(set(choices)) != len(choices) or not set(choices) <= {agent.id for agent in config.solutions}:
        raise ValueError("Invalid candidate IDs")
    participants = choices + [agent.id for agent in config.reviewers]
    return "\n".join([
        "Scopes:", "    Projects: governed_answers", "Participants:", "    Individuals:",
        "        " + ", ".join(f"(Agent) {name}" for name in participants),
        "MajorityPolicy choose_answer {", "    Scope: governed_answers",
        "    DecisionType as ElementList: " + ", ".join(choices),
        "    Participant list: " + ", ".join(agent.id for agent in config.reviewers),
        "    Conditions:", "        Deadline: 1 days",
        f"        MinParticipants: {len(config.reviewers)}", "}", "",
    ])
