"""Agent instructions claim only what the system does (N7) and tell Sahaya where clause numbers come from (N4)."""

from thula_agents import prompts as P


def test_auditor_does_not_claim_its_verdict_blocks_release():
    assert "blocks release" not in P.AUDITOR and "automatic letter check" in P.AUDITOR


def test_no_agent_predicts_a_board_decision():
    assert "Never tell the teacher or the officer what the Board will decide" in P.APPEALS
    assert "Never promise or predict an outcome" in P.SAHAYA


def test_sahaya_takes_clause_numbers_from_citations_and_never_guesses():
    assert "clause field of archive_search's citations" in P.SAHAYA
    assert "never guess a clause number" in P.SAHAYA


def test_fairness_reports_only_what_metrics_returns():
    assert "Report only groups and numbers metrics returns" in P.FAIRNESS
