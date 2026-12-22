"""E5 exercise: a tool that returns far too much context, and a redesigned one.

get_adjuster_notes returns all 600 notes for a claim (about 45 KB). The one fact that
matters is note 312. find_adjuster_notes takes a query and a limit instead.
Import: orchestrate tools import -k python -f evals/comparisons/context/adjuster_notes.py
"""
from ibm_watsonx_orchestrate.agent_builder.tools import tool, ToolPermission

FILLER = ["Called garage for an update on parts; no change to the estimate.",
          "Photos of the rear bumper received and filed with the claim.",
          "Left a voicemail for the customer asking for a convenient call time.",
          "Courtesy car booking confirmed with the hire partner for next week.",
          "Checked the policy schedule; named driver details match the claim form.",
          "Garage confirmed the vehicle is still awaiting the paint shop slot."]
KEY_NOTE = ("Customer confirmed on a recorded call that the car was being used for paid food "
            "deliveries when the accident happened (business use, not covered by a social policy).")


def _notes() -> list[str]:
    return [f"Note {i}: {KEY_NOTE if i == 312 else FILLER[i % len(FILLER)]}" for i in range(1, 601)]


@tool(permission=ToolPermission.READ_ONLY)
def get_adjuster_notes(claim_id: str) -> str:
    """Return every adjuster note recorded on a claim, oldest first.

    Args:
        claim_id: Claim reference, for example CLM-1001.

    Returns:
        All notes, one per line.
    """
    return "\n".join(_notes())


@tool(permission=ToolPermission.READ_ONLY)
def find_adjuster_notes(claim_id: str, query: str, limit: int = 5) -> str:
    """Search the adjuster notes on a claim and return only the best matches.

    Args:
        claim_id: Claim reference, for example CLM-1001.
        query: A few words describing what you are looking for, e.g. "how the car was used".
        limit: Maximum number of notes to return (default 5).

    Returns:
        The matching notes, best first, and how many notes exist in total.
    """
    words = {w.strip(".,").lower() for w in query.split() if len(w) > 2}
    scored = sorted(_notes(), key=lambda n: -sum(w in n.lower() for w in words))
    hits = [n for n in scored[:max(1, min(limit, 20))] if any(w in n.lower() for w in words)]
    return f"{len(hits)} of 600 notes match:\n" + "\n".join(hits) if hits else "No notes match; try other words."
