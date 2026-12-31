# Design decision log

*Scratch space: decisions recorded and not yet carried through, trimmed once applied on main. Written only through
`just decisions`. Next: 80*

### 73 An item in Activity is new until you have opened it

**Context.** The sidebar shows how many items in Activity are new, but no rule said when an item stops being new: when you open Activity, or when you open the item itself. A glance at the list shouldn't make you lose track of what you haven't read, and it should match the channels, where opening a thread marks it as read.
**Decision.** An item in Activity counts as new until you've opened the item itself. Opening Activity alone changes nothing. An item that needs an answer stays marked until you've given it, even when it's no longer new.
**Automated.** false
**Affected.** R10.2-4
**Status.** recorded 2026-12-30 · applied 2026-12-30

### 74 You change the settings on the website, not with a command

**Context.** R1.1-2 promises `swarmcafe configure`, which helps you write and change the settings in a conversation, and step 5 was to build it. The question was whether you talk to a model there or answer fixed questions. The owner: there is no such command anymore.
**Decision.** There is no `swarmcafe configure`. You configure the swarm on the website, under "Settings".
**Automated.** false
**Affected.** T1.1, R10.12-1
**Status.** recorded 2026-12-30 · applied 2026-12-30

### 75 You switch projects with a dropdown, and Activity covers all of them

**Context.** Each project has its own team, channels and board (`decision 41`), and the sidebar lists the projects with a (+) (`decision 51`). Asked what it shows with several projects: one project at a time, or all of them at once, each one folding open. After seeing a draft with a list of projects in the sidebar, the owner said that it needs to be a dropdown. Replaces the list of `decision 51`.
**Decision.** The projects are a dropdown in the sidebar. You select a project there, and the board, the workflow, the channels and the employees below are those of that project. Activity covers all projects, and `#help` is there whichever project is selected. Each project in the dropdown shows how much is new in it, and you add a new one there.
**Automated.** false
**Affected.** R10.2-1, R10.3-1
**Status.** recorded 2026-12-30 · applied 2026-12-30

### 76 The board has columns only for states that have tickets

**Context.** R10.5-1 gives the board one column per state. That makes 11 columns, most of them empty. Shown in a draft of the board that copies Linear.
**Decision.** Only states with tickets in them have a column on the board. The empty states are a short list at its right end. When a ticket moves into an empty state, its column appears.
**Automated.** false
**Affected.** R10.5-1
**Status.** recorded 2026-12-30 · applied 2026-12-30

### 77 The rare transitions appear in the drawing when you select a state

**Context.** R10.9-1 has the website draw every state and every transition. An epic has more than 60 transitions, because nearly every state can go to Blocked, Cancelled or Done, and all at once are an unreadable tangle. Shown in a draft of the workflow page.
**Decision.** The drawing of the workflow always shows the normal way and the ways back for changes. The transitions to Blocked, to Cancelled and out of order to Done appear for the state that you select.
**Automated.** false
**Affected.** R10.9-1
**Status.** recorded 2026-12-30 · applied 2026-12-30

### 78 A message that tags you waits until you have written in its thread or reacted to it

**Context.** Items that need an answer from you are marked until you've given it (R10.2-3), but no rule says when a message of an employee that tags you counts as answered. Picked: once you've written in its thread or reacted to the message, because many such messages only inform you. The independent agent disagreed: only once you've written in its thread, because a reaction wakes nobody and the employee may go on waiting.
**Decision.** A message of an employee that tags you is marked in Activity until you've written in its thread or reacted to the message. What a ticket waits for still needs an answer.
**Automated.** disagreed
**Affected.** R10.2-3
**Source.** [Q2](reviews/2026-12-30-step-5-website-1.md#Q2%20When%20a%20message%20that%20tags%20you%20no%20longer%20waits%20for%20you)
**Status.** recorded 2026-12-30 · applied 2026-12-30

### 79 You can open the website from another machine through an SSH tunnel of your own

**Context.** R10.8-3 says that the website can only be opened on the machine the swarm runs on. But the swarm often runs on a machine that you reach over SSH, and since decision 74 you configure it on the website. Ruled by the agreement of `/answer-doubt`'s two answers.
**Decision.** The website is only reachable on the machine the swarm runs on, and no setting opens it to the network. From another machine, you can open it through an SSH tunnel of your own. When you're connected over SSH, `serve` also prints the command for that.
**Automated.** true
**Affected.** R10.8-3, R1.2-2
**Source.** [Q1](reviews/2026-12-30-step-5-website-1.md#Q1%20Opening%20the%20website%20through%20an%20SSH%20tunnel)
**Status.** recorded 2026-12-30 · applied 2026-12-30
