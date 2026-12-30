# Step 5: the website, Implementation Plan

> **For agentic workers:** this plan is built by the project's `/implement`, one task at a time. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** you see everything the swarm knows about all your projects, live, and talk to the team in the browser.

**Architecture:** a small web server from the standard library runs in threads of `swarmcafe serve`. Each visible page has one lasting connection and gets
its whole content again whenever that has changed. What you write goes to the thread of the outer loop, the only one that uses the cores. One Python file
describes all data, and the TypeScript types are generated from it.

**Tech Stack:** Python 3.14 (`http.server`, SQLite), React 19, TypeScript, Vite, Storybook, Playwright. New: Tiptap 3.35.3 and react-markdown.

**Spec:** `docs/superpowers/specs/2026-12-30-step-5-website-design.md`. Where the two disagree, the spec wins. "Section" means one of the spec. The look of
every page is in `docs/superpowers/specs/2026-12-30-step-5-website-draft.html`, "the draft" below: open it before building a page.

## Global Constraints

- **The base:** the branch stands on the `main` that holds step 6b (`c322fc7`). No replace refs any more.
- Copied from working apps, never invented: chat, project dropdown and Activity from Slack, board, tickets and settings from Linear, adding a project from Vercel.
- The dark theme only. Every colour is a variable in `web/src/theme.css`. No inline styles: the content security policy forbids them.
- The server listens on `127.0.0.1` only. Port 4747, `port` in `shared.yaml`.
- Only `http`, `https` and `mailto` links can be clicked. No HTML from a message, a ticket, a record or a setting is ever interpreted.
- A sign-in, a token or a pasted code is in no answer of the server, no log and no address.
- No new table and no change of a `schema.sql`.
- Only the outer loop's thread uses a core or writes a database. Requests read through read-only connections.
- `check` and `verify` ask no model, and no network but `127.0.0.1`.
- New npm packages are pinned to an exact version, as in `web/package.json`. No other new dependency than the two above, the parts of Tiptap, and `remark-gfm` 4.0.1 for tables.
- Every component has a story beside it (`tests/website/test_stories.py`), with data typed by `web/src/data.ts`. After a change of the look: `just pictures`, look at each
  new picture yourself, and commit it.
- Texts for people follow the style of the existing ones: plain, short, and with what to do next. "You" is the owner.
- A task that brings a rule's test marks it with `@pytest.mark.rule(...)` and takes the rule out of `checks/untested.toml`.
- Run Python tests with `env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV uv run --frozen python -m pytest <files> -q`, called `pytest` below, and those of the website with
  `env -u UV_PROJECT_ENVIRONMENT -u VIRTUAL_ENV uv run --frozen python -m website tests`, called `web tests`. Always from this worktree's root.
- Every process that an agent of this run starts has ended before the agent returns.
- Before each commit: `ruff format --check`, `ruff check` and pyright on the changed Python files, and `website types` and `website lint` when `web/` changed.
  A red `check` costs a whole run.

## Review Focus

1. The swarm stops, or is still starting, while a request waits for its loop: the request is refused within 10 seconds, and the message stays in the box. Task 2.
2. The same project or channel is open in two tabs, and one of them has read everything: the other's numbers go down too. Task 3.
3. A name with a space, an umlaut or `#` in it (`QA lead`, `Jürgen`): its page, its tag and its link work. Tasks 3 and 4.
4. A run's record of 100 MB, or with one line of 10 MB: its page opens within a second and doesn't grow the process by more than 50 MB. Task 7.
5. `project.yaml` was edited by hand while its page is open, or can't be read at all: nothing is overwritten, and the page says what is wrong with the file. Task 10.

## How it's divided

| Where | What |
|---|---|
| `src/swarm_cafe/website/data.py` | the one description of everything the server sends and takes, as frozen dataclasses |
| `src/swarm_cafe/website/server.py` | addresses, refusals, files, the lasting connection |
| `src/swarm_cafe/website/changes.py` | who has to look again |
| `src/swarm_cafe/website/pages/*.py` | one file per page: from the databases to its data |
| `src/swarm_cafe/website/writes.py` | one function per thing you can do |
| `checks/data_types.py` | makes `web/src/data.ts` from `data.py` |
| `web/src/app/` | addresses, the connection, the frame around all pages |
| `web/src/chat/`, `board/`, `activity/`, `workflow/`, `runs/`, `projects/`, `settings/` | the pages |

---
### Task 1: All 7 decisions go into the rules

Complexity: medium
Conducted by the main session.

**Files:** Modify: `docs/design/T01-running-a-swarm.md`, `docs/design/T10-the-website.md`, `docs/decision-log.md`, and what `just links-check` names

One fresh agent follows `/apply-decision` for all of them in id order, with one commit each. There is one check, at the end of the task.

| Decision | Rules |
|---|---|
| 73 | R10.2-4 |
| 74 | R1.1-2, R10.12-1 |
| 75 | R10.1-3, R10.2-1, R10.3-1 |
| 76 | R10.5-1 |
| 77 | R10.9-1 |
| 78 | R10.2-3 |
| 79 | R10.8-3, R1.2-2 |

- Decision 77: the rule doesn't say that the rare transitions appear *only* for the selected state, because a ticket's marked way can contain one.
- Decision 74: R1.1-2 goes, and its number isn't used again. Its line leaves `checks/untested.toml`.

- [x] **Step 1:** Decisions 73 to 79. `just decisions show <n>` prints `applied` for each.
- [x] **Step 2:** `just links-check` prints `OK`, after `/reconcile-links` for what it named. `git status --short docs` prints nothing.

### Task 2: The server and the lasting connection

Complexity: high

**Files:**
- Create: `src/swarm_cafe/website/__init__.py`, `data.py`, `server.py`, `changes.py`, `writes.py`, `pages/__init__.py`, `checks/data_types.py`, `web/src/data.ts` (generated)
- Modify: `src/swarm_cafe/settings.py` and `projects/settings.py` (`port`), `projects/projects.py` (the loop answers requests), `runner/desk.py`, `projects/store.py` (`on_commit`),
  `cli.py` (`serve`), `docs/architecture/testing.md` section 9
- Test: `tests/site/conftest.py`, `tests/site/test_server.py`, `tests/site/test_live.py`, `tests/site/test_writes.py`, `tests/checks/test_data_types.py`, `tests/cli/test_serve.py`, `tests/settings/test_settings.py`

**Interfaces, produced:**

```python
# data.py. Only str, int, bool, None, Literal, tuple[X, ...] and dataclasses of these, so that types can be generated
@dataclass(frozen=True)
class Shell: version: str; swarm: str; ...          # what is around every page; Task 3 fills it
type Page = ...                                      # a union of the pages' dataclasses, each with `page: Literal["<name>"]`
@dataclass(frozen=True)
class Sent: shell: Shell; page: Page                 # one message of the lasting connection
@dataclass(frozen=True)
class Missing: page: Literal["missing"]; why: str    # a wrong address, or a database that can't be read

# changes.py
class Changes:
    def changed(self) -> None                        # from any thread, never blocks
    def newer(self, than: int, patience: float) -> int   # waits; gives back the number of the last change

# server.py
class Website:
    def __init__(self, home: Home, projects: Desk[Projects], changes: Changes, port: int, files: Path, clock: Callable[[], datetime]): ...
    def start(self) -> None                          # raises Refusal when the port is taken
    def stop(self) -> None                           # ends every connection, returns within 3 seconds

# pages/__init__.py
def page(read: Read, address: str) -> Page           # Read: opens each database read-only, and closes them again
# writes.py
def write(projects: Desk[Projects], what: str, given: Mapping[str, Any]) -> Mapping[str, Any]   # raises Refusal, NotAllowed or Wrong
# runner/desk.py
def ask[T](self, call: Callable[[C], T], patience: float | None = None) -> T   # raises NobodyThere, and the call is then never made
```

- `GET /live?page=<address>` is the connection: `text/event-stream`, one `data:` line of JSON for each `Sent`. A comment line every 5 seconds shows that it's alive.
- `POST /api/<what>` with JSON writes. 200 with the answer, or 4xx with `{"error": "<why>", "field": "<name or null>"}`. At most 1 MB.
- Every other `GET` is a file of the website, or its `index.html`, so every address can be opened directly.
- The policy: `default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self' https://github.com`.
- The loop: `Projects.run` waits on `_stop_waiting` for `IDLE` instead of on `stop`, and `tick` answers what `Projects.asks: Desk[Projects]` was asked. `tick` clears the event before it works, so nothing
  that comes meanwhile is missed.

- [x] **Step 1: Tests of the refusals**, in `test_server.py`, each against a server on a free port:

```python
@pytest.mark.rule("R10.8-3")
def test_it_only_listens_on_this_machine(site): assert site.server_address[0] == "127.0.0.1"
@pytest.mark.parametrize("headers", [{"Host": "evil.example"}, {"Origin": "http://evil.example"}, {"Sec-Fetch-Site": "cross-site"}])
def test_another_website_is_refused(site, headers): assert site.get("/live?page=/help", headers).status == 403
def test_a_link_from_elsewhere_opens_a_page(site): ...   # Sec-Fetch-Mode navigate, Dest document: 200, and the policy above word for word
def test_a_file_outside_the_website_is_never_sent(site): ...  # /../../shared.yaml and its encoded forms give index.html or 404
```

- [x] **Step 2: Tests of the connection**, in `test_live.py`: the first `Sent` comes at once; a saved message leads to exactly one more within 1 second; a transaction that changes nothing on the page sends nothing;
  a reader that has gone is noticed within 11 seconds, and its thread ends.
- [x] **Step 3: Tests of the loop**, in `test_writes.py`: an idle loop answers within 200 ms; a request while the loop is stopping or hasn't begun raises `NobodyThere` after its patience of 10 seconds (0.1 in the test), and
  its call never happens later; the same ID sent twice is saved once.
- [x] **Step 4:** Run them: they fail because `swarm_cafe.website` doesn't exist.
- [x] **Step 5: Build** `changes.py`, `server.py`, `writes.py` and the changes in `desk.py`, `projects.py` and `store.py`. `shared_store` and `migrated_store` get `on_commit: Callable[[], None]` and hand it to `Store.open`.
  The refusals are those of `reviews/server.py`'s `_refused`; move them to `src/swarm_cafe/website/server.py` as `refused(headers, port) -> bool` and use them in both.
- [x] **Step 6: The types.** `checks/data_types.py`: `def types(module: ModuleType) -> str`, sorted by name, with a first line that says where it comes from. `python -m checks.data_types` writes `web/src/data.ts`, and
  `test_the_types_are_current` compares the two. A type that isn't in the list above raises an error that names the field.
- [x] **Step 7: `serve`.** `port: 4747` in `SHARED` with the comment `# of the website, on this machine only`, read as `Shared.port` (1024 to 65535). The website starts after the lock is taken and before `recover()`, and stops first.
  It prints `The website is at http://localhost:4747`, and with `SSH_CONNECTION` set also `From your own machine: ssh -N -L 4747:localhost:4747 <user>@<host>, then open the same address there`. A port in use:
  `port: 4747 is in use by another program. Set another one in <file>, as "port: <number>"`, and nothing has started. Tests with `R1.2-2` and `R1.2-1` in `test_serve.py`.
- [x] **Step 8:** `pytest tests/site tests/checks/test_data_types.py tests/cli/test_serve.py tests/settings tests/projects tests/reviews` passes. Commit: `website: a server in the swarm's process, with live pages`.

### Task 3: The frame, and reading the chat

Complexity: high

**Files:**
- Create: `web/review.html` (what `index.html` is now), `web/src/review.tsx`, `web/src/app/{App,addresses,live,Lost,ProjectMenu}.tsx|ts`, `web/src/chat/{Channel,Thread,Message,Markdown,EmojiPicker}.tsx`, `src/swarm_cafe/website/pages/{shell,chat}.py`
- Modify: `web/index.html`, `web/src/main.tsx`, `web/src/frame/Sidebar.tsx`, `web/vite.config.ts`, `web/package.json`, `website/npm.py`, `website/__main__.py`, `reviews/server.py`, `omc/bin/build` only if `python -m website build` can't do it
- Test: beside each component, and `tests/site/test_chat_pages.py`, `tests/site/test_shell.py`

**Interfaces, produced:**

```python
class ProjectInMenu: name: str; new: int; note: str | None            # note: importing, doesn't run, needs an answer
class ChannelInSidebar: name: str; unread: int
class EmployeeInSidebar: name: str; working: bool
class Shell: version: str; swarm: str; project: str | None; projects: tuple[ProjectInMenu, ...]; new: int; help_unread: int; channels: ...; employees: ...; note: str | None
class MessageShown: id: int; author: str; you: bool; at: str; text: str; reactions: tuple[ReactionShown, ...]; replaced_by: int | None; run: str | None; tags_you: bool
class ThreadShown: first: MessageShown; replies: tuple[MessageShown, ...]; unread_from: int | None; working: tuple[WorkingOn, ...]
class ChannelPage: page: Literal["channel"]; project: str | None; channel: str; threads: tuple[ThreadLine, ...]; more: bool; thread: ThreadShown | None; can_write: bool; note: str | None
```

```ts
// app/live.ts
export function useLive(address: string): { sent: Sent | null, lost: boolean }   // connected only while document.visibilityState is 'visible'
// app/addresses.ts: read and written in this file only
export function parse(path: string): Address | null
export function path(address: Address): string            // encodes names, so parse(path(a)) equals a
// app/api.ts
export async function write(what: string, given: object): Promise<Answer>        // throws Refused { message, field }
```

- `npm run page` builds `review.html` for the review page, and `npm run site` builds `index.html` for the website into `.cache/website/site`. `npm.site()` is like `npm.page()`. `reviews/server.py` sends `review.html` for `/`.
- Take `Markdown.tsx`, `remarkMentions.ts` and `Message.tsx` of `prototype/feature/chat-ui:web/ui/src` as the starting point (`git show`), not as finished code.
- Own messages, Slack's way: hovering shows the row of actions (react, reply, copy the address, correct for your own).

- [x] **Step 1: Tests of the data:** a channel has its latest 100 threads, and older ones with `?before=<id>`; the number of a channel counts its own messages, that of a thread its replies (`R10.3-2`); a corrected message
  points to the new one; who works on an answer is under the thread (`R10.4-5`); a project that doesn't run has a note and its messages; one in its first import has only the note, and `can_write` is false; without a project there is
  `#help` (`R10.1-7`); two swarms show their names (`R10.1-3`); messages in a mailbox are in the thread, with a note.
- [x] **Step 2: Tests of the page:** `addresses.test.ts` with `QA lead`, `Jürgen`, `a#b` and `a/b`; `live.test.ts`: hidden closes, visible opens, a lost connection keeps the content and says so, a new `version` loads the page again;
  `Markdown.test.tsx`: the six hostile texts of `.cache/spike/website/try.mjs` give no element but text, `javascript:` is no link, a picture is its description, `#12` is a link to `/p/shop/tickets/12` (`R10.4-4`, `R10.8-2`).
- [x] **Step 3:** Run both: they fail.
- [x] **Step 4: Build** the pages in Python, then the components. Opening a channel or a thread sends `seen` (Task 4 has the other writes) only while the tab is visible.
- [x] **Step 5:** Stories for each state in Step 1, and for a long channel, a long name and a narrow window. `just pictures`.
- [x] **Step 6:** `pytest tests/site tests/website tests/reviews` and `web tests` pass. Commit: `website: read every channel and thread, live`.

### Task 4: The message box, and writing

Complexity: high

**Files:**
- Create: `web/src/chat/{MessageBox,Suggestions,Toolbar}.tsx`, `web/src/chat/{keys,markdown,drafts}.ts`, `src/swarm_cafe/website/pages/suggestions.py`
- Modify: `web/package.json` (`@tiptap/core`, `react`, `starter-kit`, `markdown`, `suggestion`, `extension-mention`, all 3.35.3), `web/src/base.css` (its style rules), `src/swarm_cafe/website/writes.py`, `projects/projects.py`, `projects/help.py`,
  `runner/service.py`, `letters.py`'s users
- Test: `web/src/chat/MessageBox.test.tsx`, `web/src/chat/markdown.test.ts`, `tests/site/test_writing.py`, `tests/projects/test_help.py`

**Interfaces, produced:** the writes `post {project, place, text, id, replaces}`, `react {project, message, emoji, id}`, `seen {project, place, until, id}`. `project: null` is `#help`.
`<MessageBox place project onSend>`; `drafts.ts` keeps what isn't sent for each place in `sessionStorage`.

- Tiptap with `injectCSS: false`, the send key's extension with priority 1000, and `white-space: break-spaces`, as the throwaway test found. Its source is in `.cache/spike/website/src/main.jsx`. Take the rule that leaves plain text as it was
  typed from the prototype's composer.
- From Task 3, with a test each: a channel that a thread covers on a narrow window isn't marked as read; nothing is sent as seen for an archived project; `seen` for a project that doesn't run goes into its
  mailbox. `App.tsx` connects `onReact` and `onCorrect`, which `Message`, `Channel` and `Thread` take already.
- A mailbox has no hook as a database has, so whoever writes it calls `Changes.changed()`. A test shows that an open page gets the change within 1 second.

- [x] **Step 1: Tests of the text:** what is typed is what is sent, for `2 * 3 * 4`, `a_b_c`, `<b>`, `1. x`, a list, a block of code and a link. Enter sends, Shift+Enter doesn't; in a list and in code Enter begins a line, and Ctrl+Enter sends.
  `@` suggests `QA lead` and writes the tag that `tag_of` gives (`R10.4-3`); `#1` suggests tickets, `# ` begins a heading.
- [x] **Step 2: Tests of the writing**, in `test_writing.py`: into a running project; into one that doesn't run, whose message is in its mailbox and shown at once (`R10.1-4`); into `#help` with a token in it, which is saved as `•••`; a refusal
  comes back with its reason, and the text stays in the box (`R10.4-6`); a letter whose channel is gone when the project starts is told in `#help` with its text:
  `Your message in #<channel> of <project> couldn't be taken: <why>. It said: <text>`.
- [x] **Step 3:** Run them: they fail. Then build, and draw stories of the box empty, with formatting, with suggestions, refused, and with the line of `#instructions`.
- [x] **Step 4:** `pytest tests/site tests/projects/test_help.py tests/cli/test_letters.py` and `web tests` pass. Commit: `website: write messages, with formatting and suggestions`.

### Task 5: The board and a ticket

Complexity: high

**Files:**
- Create: `src/swarm_cafe/website/pages/{board,ticket,history}.py`, `web/src/board/{Board,Card,Ticket,Review,History,StateSymbol}.tsx`
- Modify: `web/src/theme.css` (colours of Backlog, Planning, CI and Cancelled), `data.py`
- Test: `tests/site/test_board.py`, `tests/site/test_ticket.py`, `tests/site/test_history.py`, and beside the components

**Interfaces, produced:**

```python
class Card: id: int; title: str; state: str; who: tuple[str, ...]; waits_for: str | None; waits_for_you: bool; done: int; children: int; comments: int
class Column: state: str; cards: tuple[Card, ...]; more: int
class BoardPage: page: Literal["board"]; project: str; level: Literal["epics", "stories", "tasks"]; columns: tuple[Column, ...]; empty: tuple[str, ...]; ticket: TicketShown | None
class Happened: at: str; who: str | None; text: str; run: str | None
def history(con: sqlite3.Connection, ticket: int) -> list[Happened]     # history.py
```

- From Task 4, with a test each, since the ticket uses the same message box: the reason of a refusal that comes while you're on another page is there when you come back; text pasted into the middle of a line adds no line break
  that isn't in it; the line of `#instructions` comes from the server, for a project that runs and one that doesn't.
- What a ticket waits for comes from `core/waiting.py`, what it says from `core/shown.py`. Columns are in the order of `State`. Done and Cancelled have their latest 20, and more on demand.

- [x] **Step 1: Tests:** no column for an empty state, and it's in `empty` (`R10.5-1`); a card's title, workers and wait (`R10.5-2`); the order of the core's priorities, also after a reorder (`R10.5-3`); a step moves a card without a new
  request (`R10.5-4`); the ticket has text, parents, children, reviews with findings, history and comments (`R10.6-1`, `R10.6-3`); every run that worked on it is linked (`R10.6-4`, `R4.7-2`, `R10.10-1`); a comment on it is saved, also on a
  finished one (`R10.6-2`).
- [x] **Step 2: A test that no transition is without words:** for each `(level, name)` in `MACHINES`, `history` gives a sentence that doesn't contain the transition's name. It also plays the epics of `tests/support/played.py` and reads each ticket's history.
- [x] **Step 3:** Run them: they fail. Build, with `/p/<project>/tickets/<n>` leading to the ticket's board. Stories as in the draft: the board, a ticket that waits for you, reviews with findings, 11 states, 200 cards.
- [x] **Step 4:** `pytest tests/site` and `web tests` pass. Commit: `website: the board and the ticket`.

### Task 6: Activity and search

Complexity: high

**Files:** Create: `src/swarm_cafe/website/pages/{activity,search}.py`, `web/src/activity/{Activity,Item}.tsx`, `web/src/app/Search.tsx`. Test: `tests/site/test_activity.py`, `tests/site/test_search_page.py`, and beside the components

**Interfaces, produced:**

```python
class Item: id: str; project: str | None; kind: Literal["message", "ticket", "import", "account"]; at: str; title: str; text: str; new: bool; waits_for_you: bool; opens: str   # an address
def items(read: Read) -> list[Item]            # all projects and #help, the newest first
def count_new(read: Read, project: str | None) -> int   # used by shell.py
```

- [x] **Step 1: Tests**, one for each: a tag, a reply in a thread you wrote in, a comment on a ticket, a question of the product manager, a blocked epic, a release that waits for approval, a merged epic (`R10.2-1`; `R10.2-2` stays in `untested.toml`, for proposals);
  a message about what a ticket waits for is one item with the ticket; a tag stays marked after opening, and not after a reply or a reaction of yours; a reaction to the message of a ticket that waits changes nothing (`R10.2-3`); an item is new until
  its thread or ticket was read, wherever (`R10.2-4`); archived projects have none; the order is the same after opening and answering.
- [x] **Step 2: Tests of the search:** across channels and threads (`R10.3-3`), `#help`, one project or all, words with `"` and `*`, and an address that opens the message highlighted (`R10.3-4`).
- [x] **Step 3:** Run them: they fail. Build. An opened item is beside the list with the components of Tasks 3 to 5, and in its place on a window below 1000 pixels (`R10.2-5`). `new` in the project menu and beside Activity, 0 until now, come from `count_new`. Ctrl+K opens the search.
- [x] **Step 4:** `count_new` with 20 projects of 2000 messages each takes less than 100 ms, in a test marked `slow`.
- [x] **Step 5:** `pytest tests/site` and `web tests` pass. Commit: `website: Activity and search`.

### Task 7: An employee and a run

Complexity: medium

**Files:** Create: `src/swarm_cafe/website/pages/{employee,run}.py`, `web/src/runs/{Employee,Run,Tool}.tsx`. Modify: `runner/record.py`, `server.py`. Test: `tests/site/test_run.py`, `tests/site/test_employee.py`, and beside the components

**Interfaces, produced:**

```python
class Said: kind: Literal["text", "tool", "raw", "end"]; at: str | None; text: str; tool: str | None; output: str | None; cut: bool; line: int
def said(file: Path, after: int, most: int) -> tuple[list[Said], int]    # from a byte on; gives back where it ended
```

- The page's first content is the last 500 lines. New ones are read from the byte where the last look ended, not from the beginning. A run that goes on is looked at twice a second while its page is connected, because its file has no hook.
- `GET /api/output?run=<run>&line=<n>` sends all of a long output as `text/plain` with `Content-Disposition: attachment`. Inputs and outputs are cut after 4000 characters.
- Runs are found by their number in the database, never by a path from the address.

- [x] **Step 1: Tests:** a record with texts, tools, a line that is no JSON, a half-written last line; one that grows (`R10.10-2`); one of 100 MB and one with a line of 10 MB (Review Focus 4, marked `slow`); the run of an import and of the assistant;
  a run whose file is gone says so; an employee's role, model, channels and current runs (`R10.7-1`).
- [x] **Step 2:** Run them: they fail. Build. The page follows the end until you scroll up.
- [x] **Step 3:** `pytest tests/site tests/runner/test_record.py` and `web tests` pass. Commit: `website: employees, and runs while they go on`.

### Task 8: The workflow

Complexity: high

**Files:** Create: `src/swarm_cafe/workflow/meanings.toml`, `src/swarm_cafe/website/pages/workflow.py`, `web/src/workflow/{Workflow,Drawing,Meaning}.tsx`, `web/src/workflow/places.ts`. Modify: `checks/document.py`. Test: `tests/site/test_workflow_page.py`,
`tests/workflow/test_meanings.py`, `web/src/workflow/places.test.ts`

**Interfaces, produced:**

```python
class StateShown: name: str; meaning: str
class TransitionShown: name: str; source: str; target: str; title: str; applies: str; rare: bool; decided_by: Literal["swarm", "model"]
class WorkflowPage: page: Literal["workflow"]; project: str; level: str; states: ...; transitions: ...; ticket: int | None; at: str | None; way: tuple[str, ...]
```

- `meanings.toml`: `[<level>.states.<state>] meaning = "…"` and `[<level>.transitions.<name>] title = "…", applies = "…"`, word by word from `docs/implementation/workflow.md` where that says it.
- `rare` is every transition to Blocked or Cancelled, and one to Done that doesn't come from the state before it.
- The drawing is an SVG with attributes for its places and classes for its look, no `style`. States from top to bottom, ways back on the left, Blocked and Cancelled on the right.

- [x] **Step 1: Tests:** every state and transition of `MACHINES` has a meaning, and none is left over; every state has a place in `places.ts` (`R10.9-1`); the page of a ticket has its state and its way from `move`, also over a rare transition (`R10.9-2`);
  selecting a state shows its meaning, its transitions and when each applies (`R10.9-3`); all transitions together are those of the machine.
- [x] **Step 2:** Run them: they fail. Build, with stories for each level, a selected state, and a ticket that went back twice.
- [x] **Step 3:** `pytest tests/site tests/workflow tests/checks/test_document.py` and `web tests` pass. Commit: `website: the workflow, from the running definition`.

### Task 9: Adding a project

Complexity: medium

**Files:** Create: `src/swarm_cafe/website/pages/adding.py`, `web/src/projects/{Add,Importing}.tsx`. Modify: `writes.py`, `projects/commands.py` (`Yours` takes what the page asks, beside what the command asks). Test: `tests/site/test_adding.py`, and beside the components

**Interfaces, produced:** the writes `branches {address} -> {branches, usual}`, `add {repositories: [{address, branch}], name} -> {project}`, `answer_import {project, text}`; `class ImportPage: page: Literal["import"]; project: str; steps: tuple[ImportStep, ...]; question: MessageShown | None; failed: str | None; run: str | None`

- The page of an import is `/p/<project>/import`, which `addresses.ts` knows already.
- Looking at an address runs in the request's own thread, through `Projects.reach`, with its limit of 30 seconds. The loop never waits for a remote.
- What is saved in files for an import (its folder, `orders/`) has no hook as a database has, so whoever writes it calls `Changes.changed()`. A test shows that an open page gets the change within 1 second.

- [x] **Step 1: Tests**, with `tests/support/git_daemon.py`: the branches of an address with the default one first; a folder, a `file:` address, a repository without a commit and one without access are refused at `field: "address"` with the texts of `adding.py`;
  two repositories with the same last name; an address with a password in it, which comes back in no answer; the import's steps, its question and your answer to it; one that fails says why in `#help` and on the page.
- [x] **Step 2:** Run them: they fail. Build after Vercel's import page and the draft, with stories for each state.
- [x] **Step 3:** `pytest tests/site/test_adding.py tests/projects` and `web tests` pass. Commit: `website: add a project`.

### Task 10: Settings of the swarm and of a project

Complexity: high

**Files:** Create: `src/swarm_cafe/website/pages/settings.py`, `web/src/settings/{Settings,Limits,Models,Backup,Archived,General,Team,Channels,Repositories,Checks,Field}.tsx`. Modify: `projects/settings.py`, `writes.py`. Test: `tests/projects/test_settings.py`,
`tests/site/test_settings_page.py`, and beside the components

**Interfaces, produced:**

```python
# projects/settings.py
def with_value_at(text: str, path: tuple[str | int, ...], value: object) -> str   # as with_value, for `limits.coders` or one employee; comments stay
def without(text: str, path: tuple[str | int, ...]) -> str
# writes: set {file: "shared" | "project" | "gates", project, path, value, seen}, script {project, name: "check" | "verify" | "requirements", text, seen},
#         archive, unarchive, delete {project, typed}, backup {address}, add_repository, adopt {project, repository}
```

- `seen` is the SHA-256 of the file as the page showed it. Another one on the disk: 409 `The file was changed meanwhile. This is how it is now`, and nothing is written.
- The order of a change: compare, make the new text, read it with `Reader`, write it with `write_whole`, commit it in the settings repository. A mistake is refused before the file is touched, and `field` is the setting's name.
- A setting that differs from what the running swarm read at its start: `Applies from the next start`, until then.
- A file of the settings has no hook as a database has, so whoever writes it calls `Changes.changed()`. A test shows that an open page gets the change within 1 second.

- Found in the review of Task 9: `_last_said` in `pages/adding.py` doesn't know a refused `add-repository` order, so the page of the import says "ready". It says why it failed, with a test.
- Found there too: an address without a scheme, such as `me:s3cret@example.com/x`, may pass `has_secret` in `settings.py`, and a refusal repeats the address. Try it in
  `test_a_password_comes_back_in_no_answer`, and fix it if the password comes back.

- From 6b's final form: `GATES` in `swarm_cafe.settings` is now only the folder's name, the default text is `GATES_YAML`. The names of the scripts are `SCRIPTS` there, and `Central.is_adopted(commit)`
  says whether a repository is adopted.
- A repository's `needs` (`docs/architecture/data.md`, section 9) gets a field when a project has several repositories. Not said yet and "needs no other" are two different values, and the page keeps them
  apart. An unknown name and a circle are refused at `repositories[<n>].needs`; a circle is reported at one of its repositories only, and shown there even when you changed another one.
  `with_value_at` and `without` work on `("repositories", <n>, "needs")`, and the test over all keys includes those of one repository: `name`, `address`, `branch`, `merge`, `needs`.

- [x] **Step 1: Tests of the files:** for each setting of `SHARED`, `PROJECT` and `GATES_YAML`, a change keeps every comment and all other lines, and reads back as the new value; also with quotes, lists on one line, an umlaut and a file without that setting.
  One test goes through all keys, so a new setting without a field on the page fails it (`R10.12-1`).
- [x] **Step 2: Tests of the page:** Review Focus 5; a wrong value is said at its field; each change is one commit (`R9.4-2`); archive, unarchive and delete, which wants the name typed (`R9.5-1`, `R9.5-2`); an adopted repository shows no scripts to edit; adopting; the backup
  counts at once.
- [x] **Step 3:** Run them: they fail. Build after Linear's settings and the draft, saved when you change it, with what hardly anybody needs under "More".
- [x] **Step 4:** `pytest tests/projects/test_settings.py tests/site tests/repo/test_settings_repository.py` and `web tests` pass. Commit: `website: every setting`.

### Task 11: Accounts

Complexity: high

**Files:** Create: `src/swarm_cafe/website/signing_in.py`, `src/swarm_cafe/website/pages/accounts.py`, `web/src/settings/{Accounts,SignIn}.tsx`. Modify: `connectors/github_login.py`, `providers/claude_login.py` only where the page needs another way in, `cli.py`.
Test: `tests/site/test_accounts_page.py`, `tests/cli/test_github_login.py`, `tests/cli/test_login.py`

**Interfaces, produced:**

```python
class SigningIn:                                     # one at a time for each account, in a thread of its own
    def begin(self, name: str, way: Literal["claude", "app", "account"], repository: str | None) -> None
    def code(self, name: str, code: str) -> None     # never logged, never sent back
    def cancel(self, name: str) -> None
    def shown(self) -> Mapping[str, SignInShown]     # step, link, code to enter at GitHub, wrong
# connectors/github_login.py: the page of the app's sign-in becomes a function that both servers use
def came_back(state: str, code: str) -> str          # once for each state
# and `as_account` takes how it runs `gh`: at the terminal, or with a pipe
```

- With a pipe: `gh auth login --hostname github.com --git-protocol https --web --scopes workflow --skip-ssh-key`, no input, both outputs read, the code found with `[A-Z0-9]{4}-[A-Z0-9]{4}`. It's ended after 900 seconds, when you cancel, and when the swarm stops.

- [x] **Step 1: Tests:** each account is connected, refused or used up until a time, without any request (`R10.12-2`); Claude's sign-in with the program of `tests/support/claude_program.py`, link and code included; GitHub's app with `tests/support/fake_github.py`,
  a wrong `state` and one used twice are refused; the own account with a small program in place of `gh` that prints what the real one does, fails, or never ends; no secret in any `Sent`, answer or output of `serve`; an account that was added counts at once
  (`R10.12-3`, `R1.2-5`); `swarmcafe login` works as before.
- [x] **Step 2:** Run them: they fail. Build, with stories for each state of each way.
- [x] **Step 3:** `pytest tests/site/test_accounts_page.py tests/cli tests/projects/test_accounts.py` and `web tests` pass. Commit: `website: connect accounts`.

### Task 12: The commands go, and the documents say what is

Complexity: medium

**Files:** Delete: `src/swarm_cafe/talk.py`, `tests/cli/test_chat.py`, `tests/cli/test_tickets.py`, and of `tests/cli/test_projects.py` what only tests the command. Modify: `cli.py`, `core/told.py`, `runner/texts/assistant.md`, `projects/commands.py`, the callers of `told(..., option)`, and the documents
that the spec names under "Other documents". Test: `tests/cli/test_commands.py`, `tests/runner/test_told.py`, `tests/projects/test_help.py`

- Before a test is deleted, what it shows about the swarm and not about the command is in a test of `tests/site`, `tests/chat` or `tests/projects`.
- `told` names a ticket as `#12` and a thread by its address, which `Markdown.tsx` makes a link. `Yes, or what should be different: answer in #12.` takes the place of a command.

- Found in the review of Task 11, all on the accounts page or in `#help`, each with a test:
  - What the website shows names no terminal command where a button does it: a damaged file (`damaged.on_the_website`, also in the answer to `sign_out`), `github_wrong`, and the messages in `#help` about a
    refused sign-in or a missing right. They lead to Settings, Accounts. `swarmcafe login` stays, for the terminal.
  - Without a repository on GitHub, `_wrong_with_account` never asks GitHub, so a revoked token is saved as working. It checks the token and its rights with a request that needs no repository.
  - After a new sign-in, a GitHub account shows no trouble that is older than that sign-in.

- [x] **Step 1: Tests:** `swarmcafe chat`, `tickets` and `projects` are unknown commands, with exit code 2; no text in `src/swarm_cafe` contains `swarmcafe chat`, `swarmcafe tickets`, `swarmcafe projects` or `swarmcafe configure`; every text of `told` that wants something of you names a ticket or thread;
  `swarmcafe check` without a project says `Add one on the website, which "swarmcafe serve" starts`.
- [x] **Step 2:** Run them: they fail. Remove and rewrite.
- [x] **Step 3:** The documents: `website.md` as a whole, with no "Draft" at its top, and the sections of the others. They say what is, not what changed.
- [x] **Step 4:** `pytest tests/cli tests/runner tests/projects tests/chat` passes, and `just links-check` prints `OK`. Commit: `swarm: the website takes the place of chat, tickets and projects`.

### Task 13: The installation

Complexity: medium

**Files:** Create: `src/swarm_cafe/website/files.py`, `tests/website/test_package.py`, `README.md`. Modify: `pyproject.toml`, `omc/bin/build`, `website/npm.py`, `website/__main__.py`, `runner/roles/assistant.py` (`DOCS`), `ci/release.py`, `.github/workflows/release.yml`, `.gitignore`, `tests/ci/test_release.py`, `tests/ci/test_workflows.py`

**Interfaces, produced:** `def files() -> Path` in `files.py`: the folder in the package, else `.cache/website/site` of a checkout, else `Refusal("The website isn't built. Run \`just build\` first")`. `def docs() -> tuple[Path, Path]` in the same way.

- `python -m website package` builds the site and puts it and the two folders of documents into `src/swarm_cafe/website/built/`, which Git ignores and `uv_build` takes along. `omc/bin/build` runs it before `uv build`, and fails when `index.html` isn't in the wheel afterwards.
- The release job gets Node and the wheel's build, and `release(day, number, call, package: Path)` hands the wheel to `gh release create`. No step of it runs a script of an npm package (`--ignore-scripts`, as now).

- [x] **Step 1: Tests:** the wheel contains `index.html`, its scripts, both fonts and the documents, and neither `review.html` nor a source map; a build without the site fails and says why; `files()` in a checkout without a build refuses, and `serve` with it, before any work; the release is made with the wheel.
- [x] **Step 2: A test marked `slow`:** the wheel is installed into an empty environment, with `node` missing from `PATH`. `swarmcafe serve` starts there without a project, `/help` opens, and `docs()` finds both folders.
- [x] **Step 3:** Run them: they fail. Build. The README says how to install a release and open the website.
- [x] **Step 4:** `pytest tests/website tests/ci` passes. Commit: `build: the package brings the website along`.

### Task 14: A real swarm in a real browser

Complexity: high

**Files:** Create: `web/whole/*.spec.ts`, `web/whole.config.ts`, `tests/site/whole/conftest.py`, `tests/site/whole/test_in_the_browser.py`. Modify: `website/__main__.py` (`whole`), `checks/run.py` only if the tests need a part of their own, `docs/architecture/testing.md` section 1, `checks/untested.toml`

- Each test starts `swarmcafe serve` as a process with the scripted agents of `tests/support/scripted_agent.py`, on a free port, and the pinned Chromium of `website/browser.py` through Playwright. They're marked `slow`. A page with an error in its console, or a refused resource, fails its test. Only the line that Chromium writes itself for a message that was meant to be refused is allowed.
- They run beside each other, and each has its own namespace and folder. All of them together take at most 5 minutes in `verify`. If they take longer, they get faster, not fewer.

- [x] **Step 1: The tests**, one for each line of the spec's list under "verify": every page opens; a whole epic on the board, in the ticket and in the workflow, without loading the page again (`R10.1-2`); an answer in a channel, a thread, a ticket and from Activity; the swarm is killed and started again, and the open page catches up;
  ten tabs, each of which shows a new message once it's visible; hostile text in a message, a ticket's title, a record and an employee's name, and a second website that tries to read and to write (`R10.8-2`); a ticket's number in a message opens the ticket (`R10.4-4`), formatting is visible while you type (`R10.4-2`), a thread beside its channel (`R10.4-1`) and the sidebar (`R10.3-1`); from an empty swarm to a project and an account.
- [x] **Step 2: Repair what they find.** Each repair gets a small test where the mistake was.
- [x] **Step 3: What a person would do:** start a swarm from the built package with the scripted agents, go through every page of the draft in the browser and compare it with the draft, at 1280 and at 800 pixels. List the differences in the task's report and repair them.
- [x] **Step 4:** `checks/untested.toml` has no rule of step 5 any more. R10.1-1 and R10.2-2 are there for step 7, with their new reasons.
- [x] **Step 5:** `pytest tests/site -m "slow or not slow"` passes, and `just pictures` changes nothing. Commit: `website: whole epics in a real browser`.
