"""Completing and re-opening a project or a study."""

from app.core.exceptions.app_error import AppError
from app.shared.enums import ProjectStatus

# Completed and re-opened, back and forth; a re-opened one is never plain ongoing again
_NEXT_STATUS: dict[ProjectStatus, ProjectStatus] = {
    ProjectStatus.ONGOING: ProjectStatus.COMPLETED,
    ProjectStatus.COMPLETED: ProjectStatus.REOPENED,
    ProjectStatus.REOPENED: ProjectStatus.COMPLETED,
}


def check_status_change(current: ProjectStatus, wanted: ProjectStatus, what: str) -> None:
    """409 unless `wanted` is where `current` can go next (e.g. what="project")."""
    if _NEXT_STATUS[current] != wanted:
        raise AppError(409, f"A {current.value} {what} can't become {wanted.value}.")
