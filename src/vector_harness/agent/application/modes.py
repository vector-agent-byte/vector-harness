"""Execution mode descriptions without importing concrete runners."""

MODES = {
    "react": (False, False, False),
    "plan": (True, False, False),
    "reflect": (False, True, False),
    "subagents": (False, False, True),
}


def runner_chain_for_flags(*, plan: bool, reflect: bool) -> str:
    names = []
    if reflect:
        names.append("ToolReflect")
    if plan:
        names.append("TodoPlan")
    names.append("Loop")
    return " -> ".join(names)
