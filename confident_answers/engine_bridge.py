"""Parsed policy and engine-owned ballots are the only source of a winner."""
from datetime import datetime, timedelta, timezone
from importlib.metadata import PackageNotFoundError, version
from antlr4 import CommonTokenStream, InputStream
from antlr4.error.ErrorListener import ErrorListener
from antlr4.tree.Tree import ParseTreeWalker
from governancedsl.grammar import PolicyCreationListener, govdslLexer, govdslParser
from governancedsl.metamodel import Deadline, SinglePolicy

from .models import MAX_POLICY_SIZE


class GovernancePolicyError(ValueError):
    pass


class ChoicePolicyListener(PolicyCreationListener):
    """Check lists before the DSL metamodel converts them to sets."""

    def __init__(self):
        super().__init__()
        self.participant_ids = set()

    def _declare_participant(self, identifier):
        name = identifier.getText()
        if name in self.participant_ids:
            raise GovernancePolicyError(f"Declare participant {name} only once.")
        self.participant_ids.add(name)

    def enterRoles(self, ctx):
        for role in ctx.role():
            self._declare_participant(role.ID())
        super().enterRoles(ctx)

    def enterIndividual(self, ctx):
        self._declare_participant(ctx.ID())
        super().enterIndividual(ctx)

    def enterAgent(self, ctx):
        self._declare_participant(ctx.ID())
        super().enterAgent(ctx)

    def enterElementList(self, ctx):
        names = [identifier.getText() for identifier in ctx.ID()]
        if len(set(names)) != len(names):
            raise GovernancePolicyError("List each solution only once in the ElementList.")
        super().enterElementList(ctx)

    def enterPolicyParticipants(self, ctx):
        participants = ctx.partID()
        names = [participant.ID().getText() for participant in participants]
        if len(set(names)) != len(names) or any(participant.hasRole() for participant in participants):
            raise GovernancePolicyError("List each reviewer once, using their reviewer ID directly.")
        super().enterPolicyParticipants(ctx)

def engine_status() -> dict:
    try:
        from governance.engine.choice_voting import ChoiceBallot
        return {"available": hasattr(ChoiceBallot, "from_policy"), "version": version("besser-governance-engine")}
    except (ImportError, PackageNotFoundError):
        return {"available": False, "version": None}

def _parse_policy(dsl: str):
    class SyntaxErrors(ErrorListener):
        def syntaxError(self, recognizer, offendingSymbol, line, column, msg, error):
            raise GovernancePolicyError(f"Governance DSL syntax error at line {line}, column {column + 1}.")

    lexer = govdslLexer(InputStream(dsl))
    lexer.removeErrorListeners()
    lexer.addErrorListener(SyntaxErrors())
    parser = govdslParser(CommonTokenStream(lexer))
    parser.removeErrorListeners()
    parser.addErrorListener(SyntaxErrors())
    try:
        tree = parser.governance()
    except RecursionError:
        raise GovernancePolicyError("The governance policy is nested too deeply.") from None
    if len(tree.policy()) != 1:
        raise GovernancePolicyError("The file must define one standalone decision policy.")
    listener = ChoicePolicyListener()
    try:
        ParseTreeWalker().walk(listener, tree)
        policy, = listener.get_policies()
    except GovernancePolicyError:
        raise
    except Exception as error:
        # The DSL listener raises several unrelated exception types for semantic errors.
        raise GovernancePolicyError(f"Invalid governance policy: {error}") from None
    return policy


def open_ballot(dsl: str, candidate_ids: set[str], reviewer_ids: set[str], run_id: str):
    from governance.engine.choice_voting import ChoiceBallot

    ballot = ChoiceBallot.from_policy(_parse_policy(dsl), opened_at=datetime.now(timezone.utc), ballot_id=run_id)
    if set(ballot.element_ids) != candidate_ids or set(ballot.reviewer_ids) != reviewer_ids:
        raise ValueError("Policy candidates or reviewers differ from the run")
    return ballot


def _policy_source(source: str) -> str:
    try:
        if len(source.encode("utf-8")) > MAX_POLICY_SIZE:
            raise GovernancePolicyError("The governance file must be 32 KB or smaller.")
    except UnicodeEncodeError:
        raise GovernancePolicyError("Save the governance file as UTF-8.") from None

    source = source.removeprefix("\ufeff")
    if not source.strip():
        raise GovernancePolicyError("The governance file is empty.")
    return source


def open_imported_ballot(source: str, solution_ids: set[str] | None, reviewer_ids: set[str] | None, run_id: str, *,
                         candidate_ids: set[str] | None = None, opened_at: datetime | None = None,
                         partial: bool = False):
    from governance.engine.choice_voting import ChoiceBallot

    policy = _parse_policy(_policy_source(source))
    opened_at = opened_at or datetime.now(timezone.utc)
    if not isinstance(policy, SinglePolicy):
        raise GovernancePolicyError("The file must define one standalone ElementList policy.")
    if policy.channel is not None:
        raise GovernancePolicyError("This app cannot execute policy communication channels.")
    deadlines = [condition for condition in policy.conditions if type(condition) is Deadline]
    for deadline in deadlines:
        if deadline.date is not None:
            # The DSL stores a calendar date with no time zone.
            deadline.date = deadline.date.replace(tzinfo=timezone.utc)
    if partial and not deadlines:
        policy.conditions.add(Deadline("preview", offset=None, date=datetime.now(timezone.utc) + timedelta(seconds=1)))
    try:
        ballot = ChoiceBallot.from_policy(policy, opened_at=opened_at, ballot_id=run_id)
    except (ValueError, OverflowError) as error:
        raise GovernancePolicyError(str(error)) from None
    declared_solutions = set(ballot.element_ids)
    if solution_ids is not None and declared_solutions != solution_ids:
        raise GovernancePolicyError("The ElementList must contain exactly the configured solution IDs, such as solution_1 and solution_2.")
    if reviewer_ids is not None and not set(ballot.reviewer_ids) <= reviewer_ids:
        raise GovernancePolicyError("The policy participant list must use configured reviewer IDs, such as reviewer_1.")
    if candidate_ids is not None and candidate_ids != declared_solutions:
        # Keep the imported rule and remove failed solutions from the ballot.
        if len(candidate_ids) < 2 or not candidate_ids <= declared_solutions:
            raise ValueError("Invalid candidate IDs")
        policy.decision_type.elements = {
            element for element in policy.decision_type.elements if element.name in candidate_ids
        }
        ballot = ChoiceBallot.from_policy(policy, opened_at=opened_at, ballot_id=run_id)
    return ballot
