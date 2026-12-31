"""Pre-built high-leverage developer productivity workflows."""

from __future__ import annotations

from codingagent.core.agent import CodingAgent
from codingagent.types import AgentTurnResult


def run_code_review(
    agent: CodingAgent, staged: bool = False, target: str = ""
) -> AgentTurnResult:
    """Automated Code Review workflow analyzing git diffs for bugs, risks, and improvements."""
    scope = (
        f"the git diff for target `{target}`"
        if target
        else ("staged changes (`staged=true`)" if staged else "current working tree changes")
    )
    prompt = (
        f"Please perform a thorough senior-engineer Code Review on {scope}.\n"
        "Steps:\n"
        "1. Call `git_status` and `git_diff` to inspect the exact changes.\n"
        "2. If needed, call `read_file` on modified files to check surrounding context.\n"
        "3. Produce a structured Markdown review covering:\n"
        "   - **Summary**: What changed and why.\n"
        "   - **Critical / Bugs**: Logic errors, edge cases, race conditions, or regressions.\n"
        "   - **Security & Reliability**: Injection risks, error handling, resource leaks.\n"
        "   - **Maintainability & Performance**: Concrete, actionable refactoring suggestions with file:line references.\n"
        "   - **Verdict**: Approve / Approve with comments / Request changes."
    )
    return agent.run(prompt)


def run_commit_generator(agent: CodingAgent) -> AgentTurnResult:
    """Inspect staged changes and draft a Conventional Commits message."""
    prompt = (
        "Inspect the staged git changes (`git_diff` with `staged=true` and `git_status`). "
        "If nothing is staged, inspect unstaged changes and note that.\n"
        "Draft a crisp **Conventional Commits** message (`feat|fix|refactor|docs|test|chore(scope): subject`) "
        "with a short bulleted body explaining *what* changed and *why*. Output the final commit message "
        "inside a fenced code block so the developer can copy or apply it directly."
    )
    return agent.run(prompt)


def run_architecture_explain(agent: CodingAgent) -> AgentTurnResult:
    """Map the repository and generate an onboarding-grade architecture explanation."""
    prompt = (
        "Analyze this repository using `list_files` and `get_repo_map` (and read key entry points if helpful).\n"
        "Provide a clear developer onboarding guide covering:\n"
        "1. High-level architecture and data flow.\n"
        "2. Key directories, entry points, and module responsibilities.\n"
        "3. How to run, test, and extend the project."
    )
    return agent.run(prompt)
