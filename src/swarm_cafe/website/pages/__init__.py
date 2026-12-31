"""From an address to the data of its page."""

from swarm_cafe.chat.team import HELP
from swarm_cafe.website.data import AddPage, Missing, Page
from swarm_cafe.website.pages.activity import IN_HELP, activity_page
from swarm_cafe.website.pages.adding import import_page
from swarm_cafe.website.pages.chat import channel_page
from swarm_cafe.website.pages.employee import employee_page
from swarm_cafe.website.pages.read import IMPORTS, Read, asked, number, way
from swarm_cafe.website.pages.run import Follows, run_page
from swarm_cafe.website.pages.settings import settings_page
from swarm_cafe.website.pages.ticket import board_page
from swarm_cafe.website.pages.workflow import workflow_page

__all__ = ["Follows", "Read", "page"]


def page(read: Read, address: str, follows: Follows | None = None) -> Page:
    """`address`: as it is in the browser, so the names in it are encoded. `follows`: what the same page has read of a
    run's record before."""
    follows = follows or Follows()
    before = number(asked(address, "before"))
    most = {state: number(asked(address, state)) or 0 for state in ("done", "cancelled")}
    found: Page | None = None
    match way(address):
        case ["activity"]:
            found = activity_page(read, None, None, number(asked(address, "items")))
        case ["activity", project, what] if project == IN_HELP or read.known(project) is not None:
            its = None if project == IN_HELP else project
            found = activity_page(read, its, what, number(asked(address, "items")))
        case ["add"]:
            found = AddPage("add")
        case ["p", project, "import"]:
            found = import_page(read, project)
        case ["p", project, "channels" | "board" | "tickets" | "workflow" | "employees", *_] if (
            known := read.known(project)
        ) is not None and known.state in IMPORTS:
            found = Missing("missing", None, None)
        case ["help"]:
            found = channel_page(read, None, HELP, None, before)
        case ["help", thread] if (first := number(thread)) is not None:
            found = channel_page(read, None, HELP, first, before)
        case ["p", project, "channels", channel] if read.known(project) is not None:
            found = channel_page(read, project, channel, None, before)
        case ["p", project, "channels", channel, thread] if (
            read.known(project) is not None and (first := number(thread)) is not None
        ):
            found = channel_page(read, project, channel, first, before)
        case ["p", project, "board", ("epics" | "stories" | "tasks") as level] if read.known(project) is not None:
            found = board_page(read, project, level, None, most)
        case ["p", project, "board", ("epics" | "stories" | "tasks") as level, ticket] if (
            read.known(project) is not None and (one := number(ticket)) is not None
        ):
            found = board_page(read, project, level, one, most)
        case ["p", project, "tickets", ticket] if (
            read.known(project) is not None and (one := number(ticket)) is not None
        ):
            found = board_page(read, project, None, one, most)
        case ["p", project, "workflow", ("epic" | "story" | "task") as level] if read.known(project) is not None:
            found = workflow_page(read, project, level, number(asked(address, "ticket")))
        case ["p", project, "employees", name] if read.known(project) is not None:
            found = employee_page(read, project, name)
        case ["p", project, "runs", run] if read.known(project) is not None:
            found = run_page(read, project, run, number(asked(address, "lines")), follows)
        case ["settings", name]:
            found = settings_page(read, None, name)
        case ["settings", "p", project, name] if read.known(project) is not None:
            found = settings_page(read, project, name)
        case ["runs", run]:
            found = run_page(read, None, run, number(asked(address, "lines")), follows)
        case _:
            pass
    return Missing("missing", f"There is nothing at {address}", None) if found is None else found
