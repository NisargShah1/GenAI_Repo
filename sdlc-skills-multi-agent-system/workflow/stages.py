"""Canonical SDLC stage ordering and dependency rules."""

STAGE_ORDER = (
    "REQUIREMENTS",
    "DESIGN",
    "CODING",
    "TESTING",
    "REVIEW",
    "DOCUMENTATION",
)

STAGE_PREREQUISITES = {
    "REQUIREMENTS": [],
    "DESIGN": ["REQUIREMENTS"],
    "CODING": ["REQUIREMENTS", "DESIGN"],
    "TESTING": ["REQUIREMENTS", "CODING"],
    "REVIEW": ["REQUIREMENTS", "DESIGN", "CODING", "TESTING"],
    "DOCUMENTATION": ["REQUIREMENTS", "DESIGN", "CODING", "TESTING", "REVIEW"],
}

AGENT_DEFAULT_STAGES = {
    "requirement_agent": "REQUIREMENTS",
    "design_agent": "DESIGN",
    "coding_agent": "CODING",
    "testing_agent": "TESTING",
    "review_agent": "REVIEW",
    "documentation_agent": "DOCUMENTATION",
}


def default_stage_for_agent(agent: str) -> str:
    return AGENT_DEFAULT_STAGES.get((agent or "").strip().lower(), "CODING")
