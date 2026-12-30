## T10 The website

### T10.1 What it's for

- [R10.1-1] The website shows everything the swarm knows: the chat, the board, your activity, the workflow, the runs, how
  fast the team is, and the settings. It does so whatever chat or board is connected.
- [R10.1-2] Everything on it updates by itself.
- [R10.1-3] It shows which swarm you're looking at.
- [R10.1-4] You can always write on the website, in the chat and on tickets, whatever chat or board is connected.
  (owner 2026-12-27)
- [R10.1-5] What comes from an external chat or board links to the original.
- [R10.1-6] When an external chat or board is connected, the website shows that, and what you write on the website also
  appears there: in an external chat only the chat, on an external board only the tickets and their comments.
  (owner 2026-12-27)
- [R10.1-7] There is one website for all your projects. It also opens when you don't have a project yet.
  (owner 2026-12-27)

### T10.2 Activity

- [R10.2-1] Activity is at the top of the sidebar. It's one list of everything that's relevant to you in all your
  projects, most recent first.
  (owner 2026-12-30)
- [R10.2-2] It holds messages that tag you, replies in threads you're part of, new comments on tickets, the product
  manager's questions, blocked epics, proposals, releases waiting for your approval, and merged epics.
  (owner 2026-12-27)
- [R10.2-3] Items that need an answer from you are marked until you've given it. A message of an employee that tags you
  is marked until you've written in its thread or reacted to the message. What a ticket waits for still needs an
  answer.
  (decided 2026-12-30)
- [R10.2-4] The sidebar shows how many items are new. An item is new until you've opened the item itself. Opening
  Activity alone changes nothing. An item that needs an answer from you stays marked even when it's no longer new.
  (owner 2026-12-30)
- [R10.2-5] Opening an item takes you to the message or ticket, where you can answer.

### T10.3 Finding your way

- [R10.3-1] The sidebar has a dropdown with your projects, where you select one or add a new one. Each project there
  shows how much is new in it. Below the dropdown are the board, the workflow, the channels and the employees of the
  selected project. `#help` is there whichever project is selected.
  (owner 2026-12-30)
- [R10.3-2] Channels and threads with something new are marked and show how many messages you haven't read. Opening one
  marks it as read.
- [R10.3-3] Search finds messages in every channel and thread, and opens a result where it was written.
- [R10.3-4] A channel, thread, ticket or employee has its own address, so you can bookmark it.

### T10.4 Reading and writing

- [R10.4-1] A thread opens next to its channel, so you see both.
- [R10.4-2] Messages can have formatting, lists, links, code and emoji. You see the formatting while you write.
- [R10.4-3] Typing `@` suggests employees.
- [R10.4-4] A ticket mentioned in a message is a link that opens it.
- [R10.4-5] You see who is currently working on an answer.
- [R10.4-6] A message that couldn't be sent stays in the box, and you're told why.

### T10.5 The board

- [R10.5-1] A selector switches the board between Epics, Stories and Tasks. Only states with tickets in them
  have a column. The empty states are a short list at the right end of the board. When a ticket moves into an empty
  state, its column appears.
  (owner 2026-12-30)
- [R10.5-2] A card shows its title, who's working on it, and what it's waiting for.
- [R10.5-3] Cards are in priority order.
- [R10.5-4] Cards move when the work does.

### T10.6 A ticket

- [R10.6-1] Opening a card shows the ticket next to the board: its text, what it belongs to, what's below it, its
  reviews, its history and its comments.
  (owner 2026-12-27)
- [R10.6-2] You can always write a comment right there.
  (owner 2026-12-27)
- [R10.6-3] A review shows its result and its list of findings.
- [R10.6-4] The history links to the records of every run that worked on the ticket (T11.4).

### T10.7 An employee

- [R10.7-1] Each employee has a page with its role, its channels, and what it's doing now.

### T10.8 Look and safety

- [R10.8-1] The website supports themes. For now there is one, a dark one.
  (owner 2026-12-26)
- [R10.8-2] What an employee writes is only ever shown as a message. It can't do anything in your browser.
- [R10.8-3] The website can only be reached on the machine the swarm runs on, and no setting opens it to the network.
  From another machine, you can open it through an SSH tunnel of your own.
  (decided 2026-12-30)

### T10.9 The workflow

- [R10.9-1] The website draws the workflow of epics, stories and tasks, with every state and every transition. The
  normal way and the ways back for changes are always shown. The transitions to Blocked, to Cancelled and out of order
  to Done appear for the state that you select.
  (owner 2026-12-30)
- [R10.9-2] For a ticket, it shows where the ticket is and which way it came.
- [R10.9-3] Clicking a state or a transition shows what it means and when it applies.

### T10.10 Runs

- [R10.10-1] For every ticket, you can open the records of each run that worked on it (T11.4).
- [R10.10-2] You can follow a run while it's going on.

### T10.11 How fast the team is

- [R10.11-1] The website shows every time that has a limit (T12.4), how it has changed, and how often and why CI and
  reviews fail.

### T10.12 Settings

- [R10.12-1] You configure the swarm on the website. Under "Settings", you can see and change the settings of the swarm
  and of each project.
  (owner 2026-12-30)
- [R10.12-2] It shows whether each connection to a chat, a board or another service works.
- [R10.12-3] The settings have a page for provider connections, where you add providers and manage the ones you have.
  (owner 2026-12-27)
