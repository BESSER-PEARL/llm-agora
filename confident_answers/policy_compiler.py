"""Server-owned candidate-choice policies, compiled from validated form values."""
from decimal import Decimal
from confident_answers.models import RunConfig

def compile_config(config: RunConfig, candidate_ids: list[str] | None = None, *, partial: bool = False) -> str:
    choices = candidate_ids if candidate_ids is not None else [agent.id for agent in config.solutions]
    if not choices or len(set(choices)) != len(choices) or not set(choices) <= {agent.id for agent in config.solutions}:
        raise ValueError("Invalid candidate IDs")
    participants = choices + [agent.id for agent in config.reviewers]
    policy_type = {"plurality": "MajorityPolicy", "majority": "MajorityPolicy",
                   "absolute_majority": "AbsoluteMajorityPolicy", "leader_driven": "LeaderDrivenPolicy"}[config.strategy]
    reviewers = [config.leaderId] if config.strategy == "leader_driven" else [agent.id for agent in config.reviewers]
    ratio = 0.0 if config.strategy == "plurality" else config.ratio
    parameters = ["    Parameters:", f"        ratio: {Decimal(str(ratio)):f}"] if ratio is not None else []
    return "\n".join([
        "Scopes:", "    Projects: governed_answers", "Participants:", "    Individuals:",
        "        " + ", ".join(f"(Agent) {name}" for name in participants),
        policy_type + " choose_answer {", "    Scope: governed_answers",
        "    DecisionType as ElementList: " + ", ".join(choices),
        "    Participant list: " + ", ".join(reviewer for reviewer in reviewers),
        "    Conditions:", "        Deadline: 1 days",
        f"        MinParticipants: {len(reviewers) if config.strategy == 'plurality' and not partial else 1}", *parameters, "}", "",
    ])
