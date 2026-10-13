"""Parsed policy and engine-owned ballots are the only source of a winner."""
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from antlr4 import CommonTokenStream, InputStream
from antlr4.error.ErrorListener import ErrorListener
from governancedsl.grammar import govdslLexer, govdslParser

def engine_status() -> dict:
    try:
        from governance.engine.choice_voting import ChoiceBallot
        return {"available": hasattr(ChoiceBallot, "from_policy"), "version": version("besser-governance-engine")}
    except (ImportError, PackageNotFoundError):
        return {"available": False, "version": None}

def open_ballot(dsl: str, candidate_ids: set[str], reviewer_ids: set[str], run_id: str, strategy: str = "plurality"):
    from governance.engine.choice_voting import ChoiceBallot
    from governance.engine.parsing import parse_text

    class SyntaxErrors(ErrorListener):
        def syntaxError(self, recognizer, offendingSymbol, line, column, msg, error):
            raise ValueError(f"Policy syntax error at {line}:{column}: {msg}")

    lexer = govdslLexer(InputStream(dsl))
    lexer.removeErrorListeners()
    lexer.addErrorListener(SyntaxErrors())
    parser = govdslParser(CommonTokenStream(lexer))
    parser.removeErrorListeners()
    parser.addErrorListener(SyntaxErrors())
    parser.governance()
    policies = list(parse_text(dsl))
    if len(policies) != 1:
        raise ValueError("Expected one decision policy")
    ballot = ChoiceBallot.from_policy(policies[0], opened_at=datetime.now(timezone.utc), ballot_id=run_id,
                                     selection_rule="plurality" if strategy == "plurality" else "policy")
    if set(ballot.element_ids) != candidate_ids or set(ballot.reviewer_ids) != reviewer_ids:
        raise ValueError("Policy candidates or reviewers differ from the run")
    return ballot
