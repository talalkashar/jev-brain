"""Original SystemOne preview API backed by the current guarded supervisor."""

from dataclasses import dataclass

from jev_brain import computer_use as supervisor
from jev_brain.computer_use import UseRefused, sensitive_surface

__all__ = ["UsePlan", "UseRefused", "hands_argv", "payload", "perform", "plan_use", "sensitive_surface"]


@dataclass(frozen=True)
class UsePlan:
    mode: str
    target: str
    request: str


def plan_use(target: str | None, request: str | None, armed: bool) -> UsePlan:
    """Validate even an armed plan as a dry run until perform is called."""
    _, preview = perform(target, request, armed=False)
    return UsePlan("armed" if armed else "dry-run", preview["target"], preview["request"])


def hands_argv(executable: str, plan: UsePlan) -> list[str]:
    """Describe the historical runner arguments for callers inspecting a plan."""
    argv = [executable, "--expect", plan.target, "--target", plan.target, "--text", plan.request]
    if "--act" in argv:
        raise UseRefused("refusing to pass --act")
    return argv


def payload(plan: UsePlan, *, started: bool) -> dict:
    return dict(mode=plan.mode, decision_maker="caller", hands="jev", target=plan.target,
                request=plan.request, started=started)


def perform(target: str | None, request: str | None, armed: bool) -> tuple[int, dict]:
    target = target.strip() if isinstance(target, str) else ""
    request = request.strip() if isinstance(request, str) else ""
    code, result = supervisor.perform(target=target, request=request, armed=armed)
    return code, payload(UsePlan(result["mode"], target, request), started=result["started"])
