"""An employee: its role, its model and its channels, what it's doing now, and what it did before."""

from swarm_cafe.runner.commands import NAMES
from swarm_cafe.settings import models_of
from swarm_cafe.website.data import EmployeePage
from swarm_cafe.website.pages.read import Read
from swarm_cafe.website.pages.run import RUNS, run_shown
from swarm_cafe.workflow.types import (
    CI_AGENT,
    CODER,
    DEV_LEAD,
    ENGINEERING_MANAGER,
    PRODUCT_MANAGER,
    QA_LEAD,
    SWARM,
)

LATEST = 20  # so many runs from before are sent
DOES = {
    PRODUCT_MANAGER: "Talks to you and writes the epics",
    DEV_LEAD: "Plans the tasks and reviews the code",
    CODER: "Builds the tasks",
    QA_LEAD: "Checks how everything is tested",
    CI_AGENT: "Runs the whole suite and merges finished epics",
    ENGINEERING_MANAGER: "Keeps the work flowing",
}


def employee_page(read: Read, project: str, name: str) -> EmployeePage | None:
    """None: nobody has or had this name."""
    known, con, team = read.known(project), read.project(project), read.team(project)
    member = team.named(name)
    works = known is not None and known.state == "ready"
    now, before, role = [], [], None if member is None else member.role
    if con is not None:
        its = f"{RUNS} WHERE r.employee = ? AND r.role <> ?"
        rows = con.execute(f"{its} ORDER BY r.id DESC LIMIT ?", (name, SWARM, LATEST)).fetchall()
        role = role or (rows[0]["role"] if rows else None)
        going = con.execute(f"{its} AND r.ended IS NULL ORDER BY r.id", (name, SWARM)).fetchall() if works else []
        now = [run_shown(con, project, row, works=True) for row in going]
        ended = (
            f"{its} {'AND r.ended IS NOT NULL' if works else ''} ORDER BY coalesce(r.ended, r.started) DESC, r.id DESC"
        )
        rows = con.execute(f"{ended} LIMIT ?", (name, SWARM, LATEST)).fetchall()
        before = [run_shown(con, project, row, works=works) for row in rows]
    if role is None:
        return None
    model = models_of(read.home.project(project)).get(name)
    return EmployeePage(
        page="employee",
        project=project,
        name=name,
        role=NAMES.get(role, role.replace("_", " ")),
        does=DOES.get(role),
        model=None if model is None else model.name,
        effort=None if model is None else model.effort,
        channels=tuple(channel for channel, names in team.channels.items() if name in names),
        now=tuple(now),
        before=tuple(before),
        note=None if member is not None or team.unknown else f"{name} isn't in the team any more.",
    )
