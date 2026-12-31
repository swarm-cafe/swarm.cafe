# Website

*How the website is connected to the swarm, and what it's made of. What the product promises is in
[T10](../design/T10-the-website.md).*

## 1. The server

- The website is served by the swarm's own process, in threads of its own. `serve` starts it before any project is ready, so
  it's there while projects are still starting, and when there are none.
- Its address is `http://localhost:4747`. `port` in `shared.yaml` changes that, and a second namespace needs a port of its own.
  When the port is taken, `serve` refuses before any work begins and names the setting.
- Once the website answers, `serve` prints the address. Over SSH it also prints the command for a tunnel, which is the only way
  to open the website from another machine.
- While the swarm is stopped there is no website. What is saved can then only be read in the files.
- The page for reviewing screens has a small server of its own until step 5b of the
  [build order](../implementation/build-order.md). It follows the same rules for safety.

## 2. How a page stays up to date

- An open page has one lasting connection (server-sent events). It gets everything that it shows at once, and all of it again
  whenever something in it has changed. So only the server knows what a page shows, and no page can miss a single change.
- The pages look again after everything that is saved in a database, and after a change of a file that they show, such as a
  message that waits or the settings. What hasn't changed isn't sent again. The record of a run is looked at twice a second
  while it's open.
- Each look reads the databases through connections that can't write. Only the swarm migrates a database, never the website.
- **Only a visible tab is connected**, because a browser allows six lasting connections to one address. A tab that becomes
  visible connects again and gets the current content at once.
- While the connection is lost, a line at the top says so and the content stays. The page connects again by itself and then
  has everything that it missed.
- When the swarm was updated meanwhile, the page loads itself again.
- Lists are limited: a channel begins with its latest 100 threads, and a board with the latest 20 tickets that are done and that
  are cancelled. Older ones come on demand.

## 3. What you do on it

- You write messages in the chat and on tickets, change the settings, manage your projects and connect accounts. Tickets are only
  changed by asking for it there, so the board has no buttons for that and its cards can't be moved.
- **The outer loop does it**, since only its thread uses the cores ([overview](overview.md#2-one-process-a-database-for-each-project)).
  A request wakes it up, and is answered once the input is saved or refused. So a message that the page shows as sent is in
  the database.
- Each message has an ID from the browser. When it's sent twice, it's saved once.
- A message takes the same way as one from a connector: the core checks it, saves it and asks the workflow. When it's refused, it
  stays in the box with the reason under it.
- What takes long, such as asking a remote, runs beside the loop. The page follows a sign-in or an import like everything else.
- **You can write to a project that doesn't run**, for example because its settings are wrong. The message waits in a
  file, and the page shows it with a note ([chat](chat.md#1-the-way-of-a-message)). Nothing can be written to a project that is
  still being imported, is archived or is being deleted.
- What you ask for with a project is checked at once and then waits as a file, so it survives a crash
  ([data](data.md#9-settings-and-sign-ins)).
- You can always write, whatever chat or board is connected. The website shows what is connected, and what you write is
  sent there as well (see [Connectors](connectors.md#1-the-idea)).

## 4. The pages

Every page has an address of its own, so it can be opened in a new tab, kept and sent. `shop` is a project here.

| Page | Address | What it shows |
|---|---|---|
| Activity | `/activity`, with `/shop/<message>` or `/shop/ticket-<ticket>`, and `-` instead of `shop` for `#help` | everything relevant to you, from all projects and `#help`, newest first, with the opened item next to it |
| Channel | `/p/shop/channels/product`, with `/<thread>` | its messages, with the opened thread next to them |
| `#help` | `/help`, with `/<thread>` | the chat with the assistant |
| Board | `/p/shop/board/epics`, `stories` or `tasks`, with `/<ticket>` | the tickets by their state, with the opened one next to them |
| Ticket | `/p/shop/tickets/<ticket>` | the board on which it is, with the ticket opened |
| Workflow | `/p/shop/workflow/epic`, `story` or `task` | the three state machines |
| Employee | `/p/shop/employees/<name>` | its role, its channels, what it's doing now, and its latest runs |
| Run | `/p/shop/runs/<run>`, `/p/shop/runs/import-<n>` for one of an import, or `/runs/<run>` for one of the assistant in `#help` | what an agent said and did, live or afterwards |
| Settings | `/settings/<page>`, `/settings/p/shop/<page>` | the settings of the swarm and of each project, and whether each account works |
| Add a project | `/add` | its repositories |
| Import | `/p/shop/import` | how far the import is, what it asks you, and what became of it |
| Speed | from step 7 on | every time that has a limit, and why CI and reviews fail |
| Review | on its own server until step 5b | every screen that a branch changes, before and after, for you to approve or comment on |

- `/` leads to the project that you looked at last, which the browser remembers. Without a project it leads to `#help`.
- **Each page copies a working app:** the chat, the project menu and Activity are like Slack, the board, tickets and settings
  like Linear, and adding a project like Vercel. Where something is missing, the same app is the model.
- What waits for you is worked out from what is saved, each time that a page is shown. An item is new until you've read it, in
  Activity or where it was written, since both share what you've read. Only a visible tab marks anything as read.
- Beside its text and history, a ticket shows what reviews and CI found and what else is open, such as a conflict with `main`,
  each with the task that fixes it. A follow-up shows what it fixes. A ticket also shows what was attached to it, and what
  check, CI or the merge said when that failed last. It and its card also say when the swarm itself works on it, or
  when its work is halted. Long texts are cut, with a link to the whole.
- A project that doesn't run still has its pages when its database can be read, with a line at the top that says why it doesn't
  run and what to do.
- There is one theme, a dark one. All colours are named values in one file, `web/src/theme.css`, and no component has a colour of
  its own. So another theme is another set of values for the same names. The fonts come with the website.

## 5. The message box

- It's made with Tiptap. Formatting is visible while you type, and what is sent is Markdown as you typed it, because
  employees read it.
- After `@` it suggests the project's employees, and after `#` its channels and tickets.
- What you're writing stays in the browser's tab until it's sent, also when you go to another page or the connection is lost.

## 6. Drawing the workflow

- States and transitions come from the definition that is running, so the drawing is never out of date.
- The drawing is our own. The place of each state is given by hand, and a test fails when a state has none.
- Their explanations are in `src/swarm_cafe/workflow/meanings.toml`, so they're part of the installation. They say what the
  [ticket workflow](../implementation/workflow.md) says, and `check` fails when one is missing or differs.
- Rare transitions only appear for the state that you select.
- For a ticket, the current state and the way there are marked, taken from its history.

## 7. Settings and accounts

- The website changes the same files that you can edit by hand. Only the changed value is written, and your comments stay.
- A change is checked before it's saved, by the same code that reads the settings at the start. A mistake is shown at its field.
  When somebody has changed the file meanwhile, nothing is overwritten.
- Most changes count from the next start, and the page says so for as long as that is true. Accounts, new projects and the
  address of the backup count at once.
- **Accounts** shows what the swarm knows about each, and asks no provider only to find out.
- You sign in there with the same code as with `swarmcafe login`. What is wrong with an account is said without a command, and
  leads to Settings, Accounts.

## 8. Safety

- The server only listens on `127.0.0.1`. It refuses requests for another host name and those that come from other websites. A
  link from another website may open a page, and nothing else.
- There is one exception: after you've made an app at GitHub, it sends the browser back to `/sign-in/github`. That address only
  takes a code together with the secret of a sign-in that is going on, and only once.
- The content security policy only allows the website's own files: no scripts or styles inside a page, no pictures from elsewhere
  and no frames. Only the form that makes the app may be sent to `https://github.com`.
- **Text is shown with react-markdown**, in messages, tickets and records. It has a fixed list of formatting, and
  HTML is shown as plain text. A picture is shown as its description. Only `http`, `https` and `mailto` links can be clicked.
- `#12` in a project's text becomes a link to that ticket. So the swarm names a ticket like that when it wants something of you,
  and a thread by its address.
- No sign-in is ever sent to the browser. A code that you paste is in no log, no address and no answer.

## 9. Building and testing it

- The finished website is part of the installation, so it's there right after installing, without Node.
- What the server sends and takes is described once, in `src/swarm_cafe/website/data.py`. The types of the pages in
  `web/src/data.ts` are made from it.
- Every page and component has stories, which show it with made-up data. Each story has a committed picture that it has to
  match exactly, see [Testing](testing.md#9-pictures-of-the-website).
- Tests ask the server for every page, with databases that have data in them, and try what it has to refuse.
- `verify` opens every page in a real browser, with a swarm that is running.
