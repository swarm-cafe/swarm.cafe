# Step 5: the website

**Goal:** you see everything the swarm knows about all your projects, live, and talk to the team in the browser.

The brief is `tasks/step-5-website.md`. The draft of the pages that the owner approved is
`2026-12-30-step-5-website-draft.html` beside this file. Its data is made up, and most of its buttons do nothing.

## 1. Why

- Until now you follow the swarm with `swarmcafe chat`, `tickets` and `projects`, which only stood in for a website.
- The owner wants a tool that feels like the ones they know. So each page copies a working app, above all Slack and Linear.

**Goals.** Everything can be followed and answered in the browser without reloading. Projects, accounts and settings are managed
there too. After an installation, the website is simply there.

**Not goals.** Moving or changing tickets on the board. The page about speed and proposals (step 7), the list of reviews (step
5b), external chats and boards (step 8). Other themes. Providers other than Claude. Phones. Access from other machines, except
through a tunnel of your own (`decision 79`).

**What would make it a failure.** An invented layout. A page that shows something old without saying so. A message that gets
lost. Text of an employee that runs in the browser. A blank website after an installation.

## 2. What it builds on

- Steps 4b, 6 and 6b. This branch was cut from 6b's commit `230312a` before that was in `main`, and is designed and built as
  if it were. Once 6b is in `main`, and before this branch is pushed, it's rebased without 6b's old commit:
  `git rebase --onto origin/main 230312a`. What 6b changed after that commit is read then.
- `web/` has the theme, the frame, the first parts, Storybook and the review page. The review page keeps its own server.
- No new tables. What is read up to where is in `chat_seen` already, for each project and for `#help`.

## 3. Approaches

| | How pages stay up to date | Trade-off |
|---|---|---|
| **A, picked by the owner** | when something is saved, each open page gets its whole new content | one place that knows what a page shows; more data, which doesn't matter on one machine |
| B | each single change is sent, and the page works it in | less data, but the same rules twice, and a missed change leaves a page wrong |
| C | pages ask every few seconds | the least to build, but late, and work while nothing happens |

Approved with it: Python's own web server, Tiptap for the message box, and our own drawing of the workflow instead of React Flow.

## 4. The server

- It runs in threads of the swarm's process, from the standard library like `reviews/server.py`. It starts with `serve`, before
  any project is ready, so it's there while projects are still starting and when there are none.
- **Address:** `http://localhost:4747`. `port` in `shared.yaml` changes it. When the port is taken, `serve` refuses and names
  the setting, before any work begins. A second namespace needs a port of its own. Once the website answers, `serve` prints
  the address, and over SSH also the command for a tunnel (`decision 79`). That is when the swarm is ready in the sense of
  R1.2-2: projects can still be starting, and the website shows that.
- **Reading:** each request reads the database of its project, or the shared one, through a read-only connection.
- **A project that doesn't run** still has its pages when its database can be read, with a line at the top that says why it
  doesn't run and what to do. When it can't be read, such as during the first import or after an update with wrong settings,
  there is only that line, with a link to the import or the settings.
- **An archived project** can be read too, opened from the settings. Nothing can be written there, and it's in no list, no
  search and not in Activity.
- **Writing:** a request hands its input to the outer loop (`projects/projects.py`), whose thread alone uses the cores, and
  wakes it up. That is new, since the loop sleeps for up to a second while nothing runs (`IDLE`). It's answered once the input
  is saved or refused, so a message on the screen as sent is in the database. Each message has an id from the browser. Sent
  twice, it's saved once.
- What takes long never holds up the outer loop. Trying a remote runs in the thread of its request, and the page waits for the
  answer. A sign-in and an import are started and then followed like everything else.
- **To a project that doesn't run right now,** a message goes into its mailbox (`letters.py`), as it does today. It's shown at once,
  with the note that it's read once the project runs. So you can always write (R10.1-4) and nothing is lost in a restart
  (R11.1-3). When it turns out then that a message can't be taken in, such as because its channel is gone, `#help` says so,
  with its text. Today only the output of `serve` does. Only a project in its first import has no box to write in: nobody
  works there yet, and when it can't be added, its folder is removed with everything in it. Until then you write in `#help`.
- `orders/` stays too, because what you ask for with a project has to survive a crash.

### Live updates

- A page opens one lasting connection (server-sent events) for what it shows. It gets the whole content at once, and again
  whenever that has changed. Changes are noticed through the hook after each saved transaction (`Store.open(on_commit=…)`), and
  for settings, orders, imports and mailboxes, which are files, through the code that writes them. The record of a run is
  looked at twice a second while its page is open. Content that is the same as before isn't sent.
- **Only a visible tab is connected.** A browser allows six lasting connections to one address, so a seventh tab would hang. A
  tab that becomes visible connects again and has the current content at once.
- Lists are limited: a channel loads its latest 100 threads and older ones when you scroll up. The board shows the 20 latest tickets in
  Done and in Cancelled, and more on demand.
- While the connection is lost, a line at the top says so and the content stays. The page connects again by itself. What you're
  writing stays in the box, also when you go to another page and back.
- After an update of the swarm, an open page notices the new version when it connects and loads itself again.

### Safety

- It only listens on `127.0.0.1`, and refuses other `Host` names, foreign `Origin`s and `Sec-Fetch-Site`, as `reviews/server.py`
  does. A link from another website may open a page, and nothing else.
- One exception: GitHub sends the browser back to `/sign-in/github` after you've made an app. That address only takes a code
  together with the secret `state` of a sign-in that is going on, and only once. It's on the website's own port, so it also
  works through the tunnel. `swarmcafe login` keeps its own page.
- The content security policy allows only the website's own files: no inline scripts or styles, no pictures from elsewhere, no
  frames. Only the form with which GitHub makes the app may be sent elsewhere, to `https://github.com`.
- Text is shown with react-markdown: a fixed list of formatting, no HTML. A picture is shown as its description. Only `http`,
  `https` and `mailto` links can be clicked.
- Sign-ins are never sent to the browser. A code that you paste for a sign-in isn't logged.

## 5. The look

- **Copied from working apps, never invented:** the chat, the project dropdown and Activity from Slack, the board, tickets and
  settings from Linear, adding a project from Vercel. Where the draft shows nothing, the same app is the model.
- The dark theme only. All colours are in `web/src/theme.css`, also the new ones for states, which are Linear's symbols as in the
  draft.
- Inter and JetBrains Mono come with the website.
- What is saved needs no Save button: a change in the settings is saved when you make it.

## 6. The pages

Every page has an address. `shop` is a project and `product` a channel.

| Page | Address |
|---|---|
| Activity | `/activity`, with an opened item `/activity/shop/<message>` or `/activity/shop/ticket-<ticket>`, and `-` in place of `shop` for `#help` |
| Channel, thread | `/p/shop/channels/product`, `/p/shop/channels/product/<thread>` |
| `#help` | `/help`, `/help/<thread>` |
| Board, ticket | `/p/shop/board/epics`, `…/stories`, `…/tasks`, each with `/<ticket>`; `/p/shop/tickets/<ticket>` finds its board |
| Workflow | `/p/shop/workflow/epic`, `…/story`, `…/task`, with `?ticket=18` |
| Employee | `/p/shop/employees/<name>` |
| Run | `/p/shop/runs/<run>`; that of an import: `/p/shop/runs/import-<n>`; that of the assistant: `/runs/<run>` |
| Settings | `/settings/<page>`, `/settings/p/shop/<page>` |
| Add a project | `/add`; how far its import is: `/p/shop/import` |

`/` leads to the last project you looked at, in `#general`. The browser remembers which that was. Without a project it leads to
`#help`.

### The sidebar

- At the top the **project dropdown** (`decision 75`): your projects, each with the number of its new items in Activity, Add
  project, and Settings. A dot beside the name says that something is new in another project. The menu also names the swarm, and
  so does the title of the tab when it isn't `default`.
- Then Activity, with the number of all new items, those of `#help` included (R10.2-4), Board, Workflow, the project's channels, `#help`, and the employees, with a green dot for each that is working.
- Without a project: Activity, `#help`, and a button to add one.
- **Search** is a field at the top of the page, as in Slack, also with Ctrl+K. It finds messages and tickets of the selected
  project and of `#help`, with a switch to all projects. A result opens where it was written and is highlighted there.

### Activity

- The list has everything of R10.2-2 but proposals, from all projects and `#help`, the newest first. An item is a message for you,
  or a ticket that waits for you. When the message is about what the ticket waits for, both are one item.
- **What waits for you:** a ticket that needs your answer, yes or approval, an import that asks you something, an account that has to be
  renewed, and a message of an employee that tags you. Such a message waits until you've written in its thread or reacted to it
  (`decision 78`). For what a ticket waits for, a reaction isn't enough. This is worked out from what is saved.
- It's new until you've opened it (`decision 73`). Reading it where it was written, in its channel, thread or ticket, is the same
  as opening it from the list (R10.2-5). So channels and Activity share what is saved about what you've read.
- A second tab has only what waits for you. The order never changes when you open or answer something.
- What you open appears beside the list, and you answer there. On a narrow window it takes the place of the list.

### Channels and threads

- As in the prototype: messages by day, avatar, name, time, reactions, and under a message its number of replies. A thread opens
  beside the channel.
- As in Slack, the number of a channel counts its own messages, and opening the channel marks them as read. New replies are
  counted at their thread, and opening the thread marks those as read. The ones in your threads are in Activity too. Only a visible
  tab marks anything.
- Hovering a message offers a reaction with any emoji, a reply, copying its address, and for your own messages a correction. That
  is a new message in place of the old one, with a link to it (R3.3-3).
- Who is working on an answer is shown under the thread (R10.4-5), with a link to the run.
- In `#instructions`, a line above the box says that what you write there holds for every employee.

### The message box

- Formatting is visible while you type, also from Markdown. `@` suggests the employees of the project, and `#` followed by a
  letter or digit its channels and tickets. Enter sends, Shift+Enter begins a new line. In a list or a block of code, Enter
  begins a new line there, and Ctrl+Enter always sends.
- What is sent is Markdown exactly as typed, because employees read it. Only in `#help`, a password, token or key is taken out
  before anything is saved, as today.
- A refused message stays in the box, with the reason under it.

### The board and a ticket

- Epics, Stories and Tasks at the top. Only states with tickets have a column, and the empty ones are a short list at the right
  end (`decision 76`). Cards are in priority order (R10.5-3) and can't be moved.
- A card has its number, title, who works on it, what it waits for, how many of its children are done, and its comments. What
  waits for you is orange.
- The ticket beside the board has its text, its rules, what it belongs to, its children, the reviews with their findings, and then history
  and comments in one list. Each entry of the history says who did what and when, with a link to the run. The comment box is
  always at the bottom.
- It also shows, where there is any: what a follow-up task fixes, the open findings that come from neither a review nor CI,
  what CI fixed itself (R7.3-2), the notes of employees (R4.2-5), and the output of the check, CI or merge that failed last.
- The history is new code that reads the tables `event`, `step`, `move`, `work`, `run` and `result`. It's shown in words of
  the product, not with the names of transitions.

### The workflow

- The states from top to bottom, the ways back on the left, Blocked and Cancelled on the right. The rare transitions appear for
  the selected state (`decision 77`). The panel explains the selected state and each transition from it.
- States and transitions come from the running definition. Only the places on the page are given by hand, for each state. A test
  fails when a state has none.
- **The explanations ship with the package**, as a text for each state and transition, in the owner's language. `check` fails when
  one is missing or belongs to nothing.
- With a ticket selected, its way and its place are marked.

### An employee and a run

- An employee has its role, model and channels, each run that is going on, and the latest runs before.
- A run shows what the agent said and did, from its record: its texts, and each tool as a row that opens to its input and output.
  Long output is cut, with a link to all of it. A line that can't be read is shown as it is. While the run goes on, new
  lines are added as they're written, and the page follows the end until you scroll up.

### Adding a project

- You give the address of one or several repositories and select each branch from those that are there. A wrong address or missing
  access is said at the field.
- Then the page shows how far the import is, and a question of the import with a box for the answer. You can leave the page.
  `#help` says when it's done or what is wrong. Everything goes through the functions of `projects/commands.py`.

### Settings

- **Swarm:** Accounts, Limits, Models (the assistant and the import), Backup, Archived projects, and the port under Limits' own
  heading "Website".
- **Each project:** General, Team, Channels, Repositories, Checks. General has the approval, protected files, the name in commits,
  where the whole suite runs, the branch prefix, and archiving.
- Everything in `shared.yaml`, `project.yaml` and `gates/` can be changed there, and under Checks also `requirements.md`,
  which says what has to be observed when something is merged or released. An adopted repository has its gates in itself, so
  for that one the page only says so. Each change is committed in the settings repository (R9.4-2). Settings that hardly
  anybody needs are under "More" at the end of a page. Scripts open in an editor.
- **Repositories** shows those of the project, adds another one as when you add a project, and has a button to adopt one that is
  only imported. Both go through `projects/commands.py`, as with the commands until now. You can still ask the product manager
  or the assistant to adopt one (R9.3-2).
- The files stay as they are apart from the changed value, with your comments. The check of `settings.py` runs before anything is
  saved, and a mistake is shown at its field. When somebody has changed the file meanwhile, nothing is overwritten and the page
  shows the new content.
- Changes apply from the next start, and the page says so for as long as that is true. Accounts and new projects count at once
  (R1.2-5), and so does the address of the backup, as with the command until now.
- **Accounts** shows for each whether it works, as far as the swarm knows: connected, refused, or used up and until when. It makes no request
  only to find out. You sign in there with the same code as `swarmcafe login`: the page opens the provider's page, takes the
  code if there is one, and says when it worked. GitHub offers both ways, the app and your own account.
- For your own GitHub account, `gh auth login --web` runs without a terminal. The page shows the code and the address that `gh`
  prints, and `gh` ends once you've entered the code at GitHub. When it ends with an error, the page shows that and offers to try
  again. When you leave it, `gh` is stopped after 15 minutes.
- **An archived project** can be unarchived or deleted there (R9.5-1, R9.5-2). Deleting asks you to type its name.

## 7. Commands

- `swarmcafe chat`, `tickets` and `projects` go, with `talk.py`. `configure` is never built (`decision 74`).
- `login`, `logout`, `check`, `serve` and `remove` stay.
- Messages of the swarm that name one of these commands (`core/told.py`, `runner/texts/assistant.md`) name the ticket or
  thread instead, which the website makes a link, and for archiving, deleting and the backup the settings of the website.
  The hint of `swarmcafe check` (`cli.py`), when there is no project, names the website instead of `swarmcafe projects add`.
  A sign-in is asked for under Settings, Accounts. Only what a terminal prints still names `swarmcafe login`. Messages that are
  saved already stay as they are.
- While the swarm is stopped, nothing can be read or written any more, except in the files.

## 8. Installation

- The build makes the website first and puts it into the package. The build fails when it's missing.
- Each release carries the package, so installing needs no Node. That is new: until now a release is only a tag with notes
  (`ci/release.py`, `release.yml`).
- The package also carries `docs/design` and `docs/architecture`, which the assistant reads. Until now it finds them only in a
  checkout (`DOCS` in `runner/roles/assistant.py`), so after an installation it would have none.
- In a checkout without a built website, `serve` refuses and says
  which command builds it. It never shows a blank page.

## 9. How it's tested

- **`check`:** what each page gets from the server, against databases with data in them. The server's refusals. Each component,
  with stories and pictures. That no story uses data which the server can't send: both are checked against one description of the
  data.
- **`verify`, in the pinned Chromium, with a real swarm and scripted agents:**
  - every page opens, without an error in the console
  - a whole epic is followed on the board, in the ticket and in the workflow without reloading
  - a message is answered in a channel, in a thread, on a ticket and from Activity
  - the swarm is restarted, and the open page catches up
  - ten tabs are open, and each one works
  - hostile text in messages, tickets, records and settings runs nothing, and another website can't send anything
  - a project and an account are added, starting from an empty swarm
  - the package is installed into an empty environment without Node, and the website and the assistant's documentation
    are there
- The rules of step 5 leave `checks/untested.toml`. Only R10.1-1 and R10.2-2 stay there, now for step 7, which brings the page
  about speed and the proposals.
- **The owner approves the pictures** with `/review-screens`, after the last task.

## 10. What the throwaway tests showed

Both ran on 2026-12-30 with Python 3.14, React 19.3 and the pinned Chromium.

- A saved message was on the screen after 19 ms, in the worst of 20 cases after 107 ms.
- With lasting connections in all tabs, only 6 of 9 worked. Connecting only the visible one, 20 of 20 did, within 94 ms. The process
  grew from 27 to 35 MB.
- After a restart of the server, the page was back within 2 seconds by itself.
- Six kinds of hostile text ran nothing, and an injected inline script was blocked. A foreign website couldn't write.
- Tiptap 3.35.3 runs under the strict policy with `injectCSS: false`. It then needs its own style rules in our files, or it writes
  non-breaking spaces into messages. Its Markdown needs the prototype's change that leaves plain text as it was typed.
- The page was 274 kB compressed. Tiptap is most of it.
- **Not covered:** Firefox and Safari, the swarm's real database and loop, and long records of runs.

**Signing in with your own GitHub account**, tried with `gh` 2.103.3 and an empty configuration: started without a terminal, `gh
auth login --web` prints the code and the address and waits. One of three tries ended with an error of GitHub instead. The
sign-in itself wasn't completed.

## Decisions and the pages they change

| Decision | Rules | Here |
|---|---|---|
| `decision 73`: An item in Activity is new until you have opened it | R10.2-4 | section 6, Activity |
| `decision 74`: You change the settings on the website, not with a command | R1.1-2, R10.12-1 | sections 6 and 7 |
| `decision 75`: You switch projects with a dropdown, and Activity covers all of them | R10.2-1, R10.3-1 | section 6, the sidebar |
| `decision 76`: The board has columns only for states that have tickets | R10.5-1 | section 6, the board |
| `decision 77`: The rare transitions appear in the drawing when you select a state | R10.9-1 | section 6, the workflow |
| `decision 78`: A message that tags you waits until you have written in its thread or reacted to it | R10.2-3 | section 6, Activity |
| `decision 79`: You can open the website from another machine through an SSH tunnel of your own | R10.8-3, R1.2-2 | section 4, the address and Safety |

**Other documents:** `docs/architecture/website.md` (all of it), `overview.md` (section 6: no React Flow, but Tiptap and
react-markdown), `chat.md` (section 1, and section 12, where a message that can't be taken in is missing), `data.md` (section 6, where
it says that what waits for your answer is saved, section 9, and section 11, which names the commands that go), `workflow.md`
(section 8, where a click shows the definition and not an explanation, and section 9: no React Flow), `testing.md` (sections 1
and 9, and section 8, where a release gets the package), `docs/implementation/build-order.md` ("This repository as a project", which names `swarmcafe projects add`),
`repository.md` (a new sign-in instead of the command), the briefs of steps 5b and 7 where they name what changes here, and
`tasks/step-5-website.md`, the brief of this step. New is `README.md`: how to install a release and open the website.

## 11. Left to the builder

- The names and shapes of the requests, how the description of the data is shared between Python and TypeScript, and how the code is divided.
- The exact texts, as long as they're in the owner's language.
- The order of the work. Suggested: server and live updates, chat, board and ticket, Activity and search, projects and settings,
  workflow, employee and run, removing the commands, installation.
