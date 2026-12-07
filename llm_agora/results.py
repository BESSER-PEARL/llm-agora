"""Public result types. JSON field names match the HTTP API."""
from typing import Literal
from pydantic import BaseModel, ConfigDict
from .models import Provider, RunConfig


class ModelInfo(BaseModel):
    id: str
    provider: Provider
    model: str
    name: str


class AgentOutput(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    provider: Provider
    model: str
    status: str
    text: str | None = None
    error: str | None = None
    candidateId: str | None = None
    rationale: str | None = None
    attempts: list[dict] | None = None


class ReviewContinuation(BaseModel):
    token: str
    reviewerIds: list[str]


class ReviewRecovery(BaseModel):
    token: str


class PartialDecision(BaseModel):
    status: Literal["selected", "no_decision"]
    reason: str
    winner: AgentOutput | None
    counts: dict[str, int]
    validVoteCount: int
    missingReviewerIds: list[str]
    abstainedReviewerIds: list[str]


class RunResult(BaseModel):
    model_config = ConfigDict(extra="allow")
    schemaVersion: Literal["1.0"] = "1.0"
    id: str
    config: RunConfig
    status: str
    reason: str
    solutions: list[AgentOutput]
    reviews: list[AgentOutput]
    winner: AgentOutput | None
    decision: dict | None
    continuation: ReviewContinuation | None = None
    reviewRecovery: ReviewRecovery | None = None
    reviewRound: int = 1
    partialDecision: PartialDecision | None = None

    @property
    def needs_confirmation(self) -> bool:
        return self.status == "awaiting_review_confirmation" and self.continuation is not None

    @property
    def token(self) -> str | None:
        return self.continuation.token if self.continuation else None

    @property
    def answer(self) -> str | None:
        return self.winner.text if self.winner else None
