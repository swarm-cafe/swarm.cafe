"""Everything that the website's server sends to its pages and takes from them.

The types of the pages are made from this file (checks/data_types.py), so only what that knows can be in it.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

# ---- what is sent ---------------------------------------------------------------------------------------------------

type LeadsTo = Literal["import", "settings"]  # the page of a project on which you can do something about it
type LevelName = Literal["epic", "story", "task"]
type StateName = Literal[
    "backlog",
    "ready",
    "in_progress",
    "product_review",
    "code_review",
    "qa_review",
    "ci",
    "release",
    "blocked",
    "done",
    "cancelled",
]


@dataclass(frozen=True)
class ProjectInMenu:
    name: str
    employees: int
    new: int  # items of Activity
    note: str | None  # when it needs you, or doesn't work


@dataclass(frozen=True)
class ChannelInSidebar:
    name: str
    unread: int  # only its own messages. New replies are counted at their thread


@dataclass(frozen=True)
class EmployeeInSidebar:
    name: str
    tag: str  # without the @
    working: bool


@dataclass(frozen=True)
class Shell:
    """What is around every page."""

    version: str  # of the website. An open page that finds another one loads itself again
    swarm: str  # its namespace
    project: str | None  # the selected one: that of the page, or else the one that was selected before
    projects: tuple[ProjectInMenu, ...]
    new: int  # items of Activity, in all projects and in #help
    help_unread: int
    channels: tuple[ChannelInSidebar, ...]  # of the selected project, as the next ones
    employees: tuple[EmployeeInSidebar, ...]
    note: str | None  # why the selected project doesn't work, and what to do about it
    note_leads_to: LeadsTo | None  # there with every note


@dataclass(frozen=True)
class ReactionShown:
    emoji: str
    who: tuple[str, ...]
    you: bool  # are among them


@dataclass(frozen=True)
class MessageShown:
    id: int  # below zero while it waits
    author: str
    you: bool  # wrote it
    at: str
    text: str
    reactions: tuple[ReactionShown, ...]
    replaces: int | None  # the message that it corrects
    replaced_by: int | None  # the latest correction of it
    run: str | None  # the address of the one that wrote it
    tags_you: bool
    waits: bool  # it's only taken in once the project runs


@dataclass(frozen=True)
class WorkingOn:
    """Somebody who is working on an answer."""

    employee: str
    run: str  # its address


@dataclass(frozen=True)
class ThreadLine:
    """A thread in its channel: its first message, and what is known about the replies."""

    first: MessageShown
    replies: int
    unread: int  # of the replies
    last: str | None  # when the last reply was written
    who: tuple[str, ...]  # wrote them, whoever did last first


@dataclass(frozen=True)
class ThreadShown:
    first: MessageShown
    replies: tuple[MessageShown, ...]
    unread_from: int | None  # the first reply that you haven't read
    unread_to: int | None  # the last message that you haven't read, also the first one of all. Whoever sees the thread
    # has read up to here
    working: tuple[WorkingOn, ...]


@dataclass(frozen=True)
class ChannelPage:
    page: Literal["channel"]
    project: str | None  # None: it's #help
    channel: str
    threads: tuple[ThreadLine, ...]  # the latest ones, the first one first
    more: bool  # there are older ones
    unread_to: int | None  # the last message of its own that you haven't read. Whoever sees the channel has read it
    thread: ThreadShown | None  # the opened one
    can_write: bool
    note: str | None  # what to know before you write, or why you can't


@dataclass(frozen=True)
class Card:
    """A ticket on the board."""

    id: int
    title: str
    state: StateName
    who: tuple[str, ...]  # works on it, or on something below it
    waits_for: str | None  # or that the swarm itself works on it, or that its work is halted
    waits_for_you: bool
    done: int  # of its children
    children: int  # right below it, without the cancelled ones
    comments: int


@dataclass(frozen=True)
class Column:
    state: StateName
    cards: tuple[Card, ...]
    more: int  # so many aren't sent


@dataclass(frozen=True)
class TicketLine:
    """A ticket that another one names."""

    id: int
    level: LevelName
    title: str
    state: StateName
    who: tuple[str, ...]


@dataclass(frozen=True)
class RuleShown:
    number: int
    text: str


@dataclass(frozen=True)
class FindingShown:
    what: str
    place: str
    fix: str
    how: str | None  # it stands: which task fixes it, or why none has to. None: only the next review says it
    is_open: bool  # it isn't fixed, and has to be


@dataclass(frozen=True)
class ReviewShown:
    id: int
    who: str
    at: str
    approved: bool
    from_ci: bool  # CI found something
    text: str | None
    findings: tuple[FindingShown, ...]
    run: str | None  # its address


@dataclass(frozen=True)
class Happened:
    """Something in the history of a ticket."""

    at: str
    who: str | None  # did it. The text goes on after the name. None: the text is a whole sentence
    text: str
    run: str | None  # the address of the one in which it was done
    note: str | None  # what was attached, asked or replied, in Markdown
    all_note: int | None  # when it's cut: the `line` with which /api/output sends all of it, as the part `text`


@dataclass(frozen=True)
class FailedLast:
    """What a ticket is about now: check, CI or its merge has failed, and nothing has come after it."""

    kind: Literal["check", "ci", "merge"]
    at: str
    output: str  # its end
    all_output: int | None  # as `all_note`, but the part `output`
    run: str | None  # the address of the one that it came from. None: the swarm itself did it


@dataclass(frozen=True)
class TicketShown:
    id: int
    level: LevelName
    title: str
    state: StateName
    who: tuple[str, ...]
    waits_for: str | None  # as on its card
    waits_for_you: bool
    failed: FailedLast | None
    repository: str | None  # of a task, when its plan says so
    text: str
    rules: tuple[RuleShown, ...]  # its own, or those of its story that it covers
    parents: tuple[TicketLine, ...]  # what it belongs to, the epic first
    children: tuple[TicketLine, ...]
    fixes: tuple[FindingShown, ...]  # of a follow-up: what it's for
    findings: tuple[FindingShown, ...]  # open ones that `reviews` doesn't have, like a conflict with main
    reviews: tuple[ReviewShown, ...]  # and what CI found. The first one first, as in the next three
    small_fixes: tuple[str, ...]  # of an epic: what CI fixed itself
    history: tuple[Happened, ...]
    comments: tuple[MessageShown, ...]
    unread_to: int | None  # the last comment that you haven't read. Whoever sees the ticket has read up to here
    working: tuple[WorkingOn, ...]
    can_write: bool
    note: str | None  # what to know before you write, or why you can't


@dataclass(frozen=True)
class BoardPage:
    page: Literal["board"]
    project: str
    level: Literal["epics", "stories", "tasks"]
    columns: tuple[Column, ...]  # only states with tickets have one
    empty: tuple[StateName, ...]  # the others
    ticket: TicketShown | None  # the opened one


@dataclass(frozen=True)
class Missing:
    """A wrong address, a database that can't be read, or a project in its first import."""

    page: Literal["missing"]
    why: str | None  # None: the note of the project says it
    leads_to: LeadsTo | None  # when it's the selected project that can't be read


@dataclass(frozen=True)
class Item:
    """Something for you in Activity: a message, or a ticket about which nobody has written anything yet."""

    id: str  # the project, or "-" for #help, and the message or ticket
    project: str | None  # None: it's in #help
    kind: Literal["message", "ticket", "merged", "import", "account"]  # what it's about
    at: str
    title: str  # what has happened, and where
    who: str | None  # wrote it. None: the text says it all
    text: str  # the beginning of it
    new: bool
    waits_for: str | None  # what the ticket that it's about waits for
    waits_for_you: bool
    opens: str  # its address


@dataclass(frozen=True)
class ThreadOpened:
    """A thread without its channel."""

    project: str | None  # None: it's in #help
    channel: str
    thread: ThreadShown
    can_write: bool
    note: str | None  # what to know before you write, or why you can't


@dataclass(frozen=True)
class TicketOpened:
    """A ticket without its board."""

    project: str
    ticket: TicketShown


@dataclass(frozen=True)
class ActivityPage:
    page: Literal["activity"]
    items: tuple[Item, ...]  # of all projects, the newest first. Everything that waits for you is among them
    more: bool  # there are older ones
    opened: str | None  # the id of the opened one, which can be older than all of these
    message: int | None  # the one that is opened, in its thread or on its ticket
    thread: ThreadOpened | None  # where it is, or else on a ticket
    ticket: TicketOpened | None


@dataclass(frozen=True)
class RunShown:
    """What somebody did in a run, without its record."""

    run: str  # its address
    what: str  # such as "worked on" or "answered in #dev". The ticket comes after it, when there is one
    ticket: TicketLine | None
    started: str | None  # None: nobody saved it, as for an import
    ended: str | None
    how: Literal["finished", "failed", "stopped"] | None


@dataclass(frozen=True)
class SaidShown:
    """Something that an agent said or did, from the record of its run."""

    kind: Literal[
        "text", "tool", "raw", "end", "again"
    ]  # raw: a line that can't be read. again: it went on after an end
    line: int  # tells it from the others
    text: str  # of a tool: its input
    at: str | None
    all_text: int | None  # when it's cut: the `line` with which /api/output sends all of it, as the part `text`
    tool: str | None  # what it does, in a few words
    output: str | None  # None: it hasn't ended
    all_output: int | None  # as `all_text`, but the part `output`
    output_below: bool  # it has ended, and its output is in a raw line of its own
    failed: bool


@dataclass(frozen=True)
class RunPage:
    page: Literal["run"]
    project: str | None  # None: it's one of the assistant
    who: str
    employee: bool  # it's one of the project, with a page of its own
    its: RunShown
    goes_on: bool
    model: str | None
    effort: str | None
    said: tuple[SaidShown, ...]  # the first one first
    more: bool  # there is something before these
    most: int  # so many were asked for. Fewer are there when their lines are large
    note: str | None  # why nothing is there


@dataclass(frozen=True)
class EmployeePage:
    page: Literal["employee"]
    project: str
    name: str
    role: str
    does: str | None  # what this role is for
    model: str | None
    effort: str | None
    channels: tuple[str, ...]
    now: tuple[RunShown, ...]
    before: tuple[RunShown, ...]  # the latest first
    note: str | None  # why it's not in the team


@dataclass(frozen=True)
class StateShown:
    name: StateName
    meaning: str


@dataclass(frozen=True)
class TransitionShown:
    """One that leads back to where a ticket came from is there once for each state that this can be."""

    name: str
    source: StateName
    target: StateName
    title: str
    applies: str  # goes on after "When"
    rare: bool  # it leads to Blocked, to Cancelled, or out of order to Done
    decided_by: Literal["swarm", "model"]


@dataclass(frozen=True)
class TicketInWorkflow:
    id: int
    title: str
    state: StateName


@dataclass(frozen=True)
class WorkflowPage:
    page: Literal["workflow"]
    project: str
    level: LevelName
    states: tuple[StateShown, ...]  # in the order of the work
    transitions: tuple[TransitionShown, ...]
    tickets: tuple[TicketInWorkflow, ...]  # from which you can choose, the selected one among them
    ticket: int | None  # the selected one
    at: StateName | None  # where it is
    since: str | None
    way: tuple[StateName, ...]  # the states that it was in, the first one first and `at` last


@dataclass(frozen=True)
class AddPage:
    """What it shows, it asks for itself."""

    page: Literal["add"]


@dataclass(frozen=True)
class ImportStep:
    what: str
    detail: str | None  # what is tried now, or why it waits
    state: Literal["done", "now", "later", "failed"]


@dataclass(frozen=True)
class ImportPage:
    """What became of a project that you've added, or of repositories that you've added to one."""

    page: Literal["import"]
    project: str
    steps: tuple[ImportStep, ...]  # once all are done, the project is ready
    question: MessageShown | None  # in #help. Your answer to it begins the import again
    failed: str | None  # why nothing was added
    run: str | None  # the address of the last agent's
    since: str | None  # while a new project is imported


# all that can be set in the files. Each has a field on one of the pages
type SettingName = Literal[
    "limits.coders",
    "limits.coder_minutes",
    "limits.answer_minutes",
    "limits.plan_minutes",
    "limits.ci_minutes",
    "limits.thread_messages",
    "slots.check",
    "slots.verify",
    "assistant",
    "importer",
    "backup",
    "port",
    "repositories[].name",
    "repositories[].address",
    "repositories[].branch",
    "repositories[].merge",
    "repositories[].needs",
    "author",
    "branch_prefix",
    "protected",
    "approval",
    "where",
    "transitions",
    "default_provider",
    "providers",
    "employees[].name",
    "employees[].role",
    "employees[].difficulty",
    "employees[].provider",
    "employees[].model",
    "employees[].personality",
    "channels",
    "check.silence_minutes",
    "verify.silence_minutes",
    "tools.base",
    "tools.setup",
    "tools.caches",
]
type SettingsFileName = Literal["shared", "project", "gates"]
type ScriptFileName = Literal["check", "verify", "requirements"]


@dataclass(frozen=True)
class WrongSetting:
    at: str  # its place in the file, such as `employees[0].name`. Empty: nothing in the file can be read
    why: str


@dataclass(frozen=True)
class SettingsFile:
    """The file in which a page changes something."""

    file: SettingsFileName
    path: str  # where it is on the machine
    seen: str  # which content of it the page shows. It's sent back with a change
    wrong: tuple[WrongSetting, ...]
    later: tuple[str, ...]  # the places of what only applies from the next start


# What the files say. Something of the wrong kind is None or left out here, and in `wrong`


@dataclass(frozen=True)
class ProviderOffered:
    name: str
    models: tuple[str, ...]
    efforts: tuple[str, ...]


@dataclass(frozen=True)
class ModelSet:
    provider: str | None
    model: str | None  # with its effort, such as "opus high"


@dataclass(frozen=True)
class LimitsShown:
    name: Literal["limits"]
    coders: int | None
    coder_minutes: int | None
    answer_minutes: int | None
    plan_minutes: int | None
    ci_minutes: int | None
    thread_messages: int | None
    check: int | None  # so many at once on this machine
    verify: int | None
    port: int | None


@dataclass(frozen=True)
class ModelsShown:
    name: Literal["models"]
    assistant: ModelSet
    importer: ModelSet
    offered: tuple[ProviderOffered, ...]


@dataclass(frozen=True)
class BackupShown:
    name: Literal["backup"]
    address: str | None


@dataclass(frozen=True)
class ArchivedProject:
    name: str
    since: str
    state: Literal["archived", "comes_back", "deleting"]
    why: str | None  # it couldn't come back


@dataclass(frozen=True)
class ArchivedShown:
    name: Literal["archived"]
    projects: tuple[ArchivedProject, ...]


@dataclass(frozen=True)
class GeneralShown:
    name: Literal["general"]
    approval: str | None
    where: str | None
    protected: tuple[str, ...]
    has_adopted: bool  # only the files of an adopted repository can be protected
    author_name: str | None
    author_address: str | None
    branch_prefix: str | None
    archives: bool  # you've asked to archive it, and the swarm hasn't done it yet


@dataclass(frozen=True)
class EmployeeSet:
    name: str
    role: str
    difficulty: str | None  # or else the next two
    provider: str | None
    model: str | None
    personality: str


@dataclass(frozen=True)
class RoleOffered:
    role: str  # as it's called in the file
    called: str
    does: str


@dataclass(frozen=True)
class DifficultySet:
    name: str
    model: str


@dataclass(frozen=True)
class DifficultiesSet:
    provider: str
    difficulties: tuple[DifficultySet, ...]


@dataclass(frozen=True)
class TeamShown:
    name: Literal["team"]
    employees: tuple[EmployeeSet, ...]
    roles: tuple[RoleOffered, ...]
    default_provider: str | None
    providers: tuple[DifficultiesSet, ...]
    transitions: str | None
    offered: tuple[ProviderOffered, ...]


@dataclass(frozen=True)
class ChannelSet:
    name: str
    members: tuple[str, ...]


@dataclass(frozen=True)
class ChannelsShown:
    name: Literal["channels"]
    channels: tuple[ChannelSet, ...]  # without those that every project has
    employees: tuple[str, ...]


@dataclass(frozen=True)
class RepositorySet:
    name: str
    address: str
    branch: str
    merge: str
    needs: tuple[str, ...] | None  # None: nobody has said it yet. Empty: it needs no other one
    adopted: bool
    waits: bool  # you've asked to adopt it, and the swarm hasn't begun with it yet
    adopting: TicketLine | None  # the epic that does it


@dataclass(frozen=True)
class RepositoriesShown:
    name: Literal["repositories"]
    repositories: tuple[RepositorySet, ...]
    adds: bool  # others are being added


@dataclass(frozen=True)
class ScriptShown:
    name: ScriptFileName
    text: str
    seen: str
    wrong: str | None  # why it can't be read
    later: bool  # this text only applies from the next start


@dataclass(frozen=True)
class CacheSet:
    variable: str  # or a path in the container
    folder: str


@dataclass(frozen=True)
class ChecksShown:
    name: Literal["checks"]
    requirements: ScriptShown
    scripts: tuple[ScriptShown, ...]  # none, when each repository has its own
    adopted: tuple[str, ...]  # the repositories that have their own
    check_minutes: int | None
    verify_minutes: int | None
    base: str | None
    setup: tuple[str, ...]
    caches: tuple[CacheSet, ...]


type SignInWay = Literal["claude", "app", "account"]  # the one of each provider, and the two for GitHub


@dataclass(frozen=True)
class SignInForm:
    """With which the browser asks GitHub to make an app."""

    action: str
    manifest: str


@dataclass(frozen=True)
class SignInShown:
    """How far a sign-in is. What you sign in with, and a code that you've pasted, is never in it."""

    way: SignInWay
    step: Literal[
        "prepares",
        "agrees",  # you, on the provider's page
        "looks",  # the provider, at the code that you've pasted
        "makes",  # you, the app on GitHub
        "installs",  # you, the app for a repository
        "enters",  # you, a code at GitHub
        "tries",
        "works",
        "failed",
    ]
    link: str | None  # the page on which you go on
    code: str | None  # that you enter there
    takes_code: bool  # one that this page gives you
    form: SignInForm | None
    says: str | None  # what else there is to know
    wrong: str | None  # why it failed
    repository: str | None  # that it's for


@dataclass(frozen=True)
class AccountShown:
    name: str  # as the sign-in is called
    kind: Literal["provider", "app", "account"]  # account: your own on GitHub
    state: Literal["none", "connected", "refused", "used_up"]
    since: str | None  # it can't be used
    until: str | None
    employees: int  # that work with it, in all projects
    app: str | None  # what GitHub calls it
    signing_in: SignInShown | None


@dataclass(frozen=True)
class AccountsShown:
    name: Literal["accounts"]
    wrong: str | None  # nobody can read the sign-ins
    providers: tuple[AccountShown, ...]  # all that there are
    github: tuple[AccountShown, ...]  # that are connected
    github_wrong: str | None  # why GitHub can't be used with them
    signing_in: SignInShown | None  # for GitHub
    repository: str | None  # on GitHub, that a new sign-in is probably for


type SettingsShown = (
    AccountsShown
    | LimitsShown
    | ModelsShown
    | BackupShown
    | ArchivedShown
    | GeneralShown
    | TeamShown
    | ChannelsShown
    | RepositoriesShown
    | ChecksShown
)


@dataclass(frozen=True)
class SettingsPage:
    page: Literal["settings"]
    project: str | None  # None: for all projects
    title: str
    fixed: str | None  # why nothing can be changed now
    file: SettingsFile | None  # None: the page is about no file
    shown: SettingsShown | None  # None: the file can't be read


type Page = (
    ChannelPage
    | BoardPage
    | ActivityPage
    | RunPage
    | EmployeePage
    | WorkflowPage
    | AddPage
    | ImportPage
    | SettingsPage
    | Missing
)


@dataclass(frozen=True)
class Sent:
    """One message of the lasting connection."""

    shell: Shell
    page: Page


@dataclass(frozen=True)
class TicketSuggested:
    id: int
    level: LevelName
    title: str


@dataclass(frozen=True)
class Suggestions:
    """For what is typed after a `#`. The page knows the channels and employees itself."""

    tickets: tuple[TicketSuggested, ...]  # whose number is the one typed comes first, and then the newest


@dataclass(frozen=True)
class BranchesFound:
    """Of a repository that can be added."""

    branches: tuple[str, ...]  # the usual one first
    usual: str | None  # None: the remote names none


@dataclass(frozen=True)
class Added:
    project: str  # its name


@dataclass(frozen=True)
class Saved:
    seen: str  # what the file has now, so the next change needs no new page


@dataclass(frozen=True)
class Hit:
    """A message or a ticket that has the words."""

    project: str | None  # None: it's in #help
    kind: Literal["message", "ticket"]
    at: str
    title: str  # of the ticket, or where the message is
    who: str | None  # wrote the message
    text: str  # the part of it with the words
    opens: str  # its address, where it was written


@dataclass(frozen=True)
class Hits:
    found: tuple[Hit, ...]  # the newest first
    left_out: tuple[str, ...]  # projects that can't be read now


# ---- what is taken --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PlaceGiven:
    """A new thread has only `channel`, an answer `channel` and `thread`, and a comment `ticket`."""

    channel: str | None
    thread: int | None
    ticket: int | None


@dataclass(frozen=True)
class PostGiven:
    project: str | None  # None: it's for #help
    place: PlaceGiven
    text: str
    id: str  # from the browser. Sent twice, it's saved once
    replaces: int | None  # the message that it corrects


@dataclass(frozen=True)
class ReactGiven:
    project: str | None
    message: int
    emoji: str
    id: str


@dataclass(frozen=True)
class SeenGiven:
    """You have read a thread, the comments on a ticket, or a channel's own messages, up to this one."""

    project: str | None
    place: PlaceGiven
    until: int
    id: str


@dataclass(frozen=True)
class BranchesGiven:
    address: str


@dataclass(frozen=True)
class RepositoryGiven:
    address: str
    branch: str


@dataclass(frozen=True)
class AddGiven:
    repositories: tuple[RepositoryGiven, ...]
    name: str | None  # None: like the first repository


@dataclass(frozen=True)
class AnswerGiven:
    project: str
    text: str


type SettingValue = str | int | bool | tuple[SettingValue, ...] | Mapping[str, SettingValue] | None


@dataclass(frozen=True)
class SetGiven:
    """Another value for a setting. In a group, only what is in the value changes."""

    file: SettingsFileName
    project: str | None  # None: it's for all projects
    path: tuple[str | int, ...]
    value: SettingValue  # None: it's taken out, so it has its default when there is one
    seen: str


@dataclass(frozen=True)
class ScriptGiven:
    project: str
    name: ScriptFileName
    text: str
    seen: str


@dataclass(frozen=True)
class ProjectGiven:
    project: str


@dataclass(frozen=True)
class DeleteGiven:
    project: str
    typed: str  # its name, to confirm it


@dataclass(frozen=True)
class BackupGiven:
    address: str | None  # None: no backup any more


@dataclass(frozen=True)
class AddRepositoryGiven:
    project: str
    repositories: tuple[RepositoryGiven, ...]


@dataclass(frozen=True)
class AdoptGiven:
    project: str
    repository: str


@dataclass(frozen=True)
class SignInGiven:
    name: str  # a provider, or `github`
    way: SignInWay
    repository: str | None


@dataclass(frozen=True)
class SignInCodeGiven:
    name: str
    code: str


@dataclass(frozen=True)
class AccountGiven:
    name: str
