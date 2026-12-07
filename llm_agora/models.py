"""Validated configuration for the fixed three-stage run."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

Provider = Literal["openai", "anthropic", "ollama", "litellm", "commandcode"]
DEFAULT_CRITERIA = "Choose the answer that best addresses the question. Assess accuracy, feasibility, relevant detail, and uncertainty. Explain your choice. Do not claim that URLs or facts were verified unless verification evidence is supplied."
MAX_POLICY_SIZE = 32_768
MAX_WEB_AGENTS = 9

class AgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^(solution|reviewer)_[1-9][0-9]*$")
    provider: Provider
    model: str = Field(min_length=1, max_length=150, pattern=r"^[A-Za-z0-9_.:/-]+$")

class RunConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schemaVersion: Literal["1.0"] = "1.0"
    prompt: str = Field(min_length=1, max_length=20000)
    criteria: str = Field(default="", max_length=4000)
    solutions: list[AgentConfig] = Field(min_length=2)
    reviewers: list[AgentConfig] = Field(min_length=1)
    strategy: Literal["plurality", "majority", "absolute_majority", "leader_driven", "imported"] = "plurality"
    ratio: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False, strict=True)
    leaderId: str | None = None
    governancePolicy: str | None = Field(default=None, min_length=1, max_length=MAX_POLICY_SIZE)

    @field_validator("prompt", "criteria")
    @classmethod
    def trim_text(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def validate_groups(self):
        if not self.prompt:
            raise ValueError("Enter a prompt")
        for kind, group in (("solution", self.solutions), ("reviewer", self.reviewers)):
            if [agent.id for agent in group] != [f"{kind}_{index + 1}" for index in range(len(group))]:
                raise ValueError(f"Invalid {kind} IDs")
        if (self.strategy == "imported") != (self.governancePolicy is not None):
            raise ValueError("Supply a governance file when using imported governance")
        if self.strategy in ("majority", "absolute_majority"):
            if self.ratio is None:
                self.ratio = 0.5
            if self.leaderId is not None:
                raise ValueError("Leader is only valid for leader-driven governance")
        elif self.ratio is not None:
            raise ValueError("Ratio is only valid for majority governance")
        if self.strategy == "leader_driven":
            if self.leaderId not in {agent.id for agent in self.reviewers}:
                raise ValueError("Select an eligible reviewer as leader")
        elif self.leaderId is not None:
            raise ValueError("Leader is only valid for leader-driven governance")
        return self

class GovernanceValidationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    governancePolicy: str = Field(min_length=1, max_length=MAX_POLICY_SIZE)
    solutionCount: int | None = Field(default=None, ge=2, le=MAX_WEB_AGENTS, strict=True)
    reviewerCount: int | None = Field(default=None, ge=1, le=MAX_WEB_AGENTS, strict=True)

class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: RunConfig
    credentials: dict[Provider, SecretStr] = Field(default_factory=dict, exclude=True)

class DemoRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenarioId: str = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9-]+$")
    config: RunConfig

class ContinueRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retry: bool = Field(strict=True)
    credentials: dict[Provider, SecretStr] = Field(default_factory=dict, exclude=True)

class ContinueDemoRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    retry: bool = Field(strict=True)

class RerunReviewsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reviewers: list[AgentConfig] = Field(min_length=1)
    credentials: dict[Provider, SecretStr] = Field(default_factory=dict, exclude=True)

    @field_validator("reviewers")
    @classmethod
    def sequential_reviewers(cls, value):
        if [agent.id for agent in value] != [f"reviewer_{i + 1}" for i in range(len(value))]:
            raise ValueError("Invalid reviewer IDs")
        return value

class ConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Provider
    key: SecretStr = Field(default=SecretStr(""), exclude=True)

class ReviewChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    candidateId: str | None
    rationale: str = Field(min_length=1, max_length=4000)

    @field_validator("rationale")
    @classmethod
    def nonempty_rationale(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Explain the choice")
        return value.strip()
