# Chat

*Draft. How messages reach the employees, and how it's decided who answers. What the product promises is in
[T3](../design/T03-the-chat.md) and [T5](../design/T05-talking-to-the-team.md).*

## 1. The way of a message

1. The message is saved, whichever chat it came from.
2. If you wrote it where a ticket waits for you, it's first decided what it settles. So whoever answers already knows
   what the message changed. How that works is below.
3. It's decided who has to wake up.
4. Everyone who was woken up reads what is new and decides what to do about it.

What one of your messages can settle:

- On a ticket it's your agreement to an epic in Backlog, your approval in Review, or the answer to a question. On an epic
  it can also be the answer to the question of a ticket below it.
- In a thread it can only be for an epic that comes from there. An epic comes from a thread, or from the comments on
  another ticket, when the product manager wrote it because of a message there. It names that message, once, when it
  writes the epic.
- When several tickets could be meant, the message counts for none of them. Whoever answers is told which ones wait, and
  asks.
- It's saved for what it counts as together with the message. A model then decides whether it really settles that. Until
  then no session starts at that place, for anybody. Whoever answers is told what was decided, and the ticket's state.
- After three failed tries of the model the sessions start anyway, and are told that nothing is decided.

You read and write on the [website](website.md).

- While a project runs, what you write is saved at once, or refused with the reason.
- When a project doesn't run, such as with wrong settings, your messages, your reactions and up to where you have read become files
  in its folder. The website shows such a message at once, with a note that it's read once the project runs.
- The project's next start takes the files in, in the order they were written, and removes each once it's saved. Each has an ID, so one
  that is still there after a crash counts once.
- What can't be taken is refused before a file is written, by the same rules that the swarm has. When something becomes
  wrong only later, such as a channel that is gone after a restart, `#help` says it, with the text of your message.

## 2. Who follows what

- In a channel: all its employees.
- In a thread: its channel's employees, and everyone who wrote there or was tagged there.
- Of a ticket's comments: only those who wrote there or were tagged there, and whoever is working on the ticket. They're
  shown on the ticket and in no channel.
- A tag is the employee's name in upper or lower case, with a hyphen for each space, such as `@qa-lead`. It only counts at
  the beginning of a word and outside of code. `@human` is you, and wakes nobody.
- The settings refuse an employee whose name can't be written as a tag, such as "Ada (night)".
- `#12` refers to ticket 12, also only outside of code.
- An employee starts threads in its own channels and in `#general`. It can answer in any thread and write on any ticket.
- A channel that isn't in the settings any more can still be read and searched, but takes no new message.

## 3. First step: who has to wake up

| Message | Who wakes up | How it's decided |
|---|---|---|
| anyone's, with a tag | the tagged employee, at once | code |
| yours, where somebody always answers (T5.1) | that employee, once it's decided what it settles | code |
| yours, any other | whoever it may concern | a model, at once |
| a question on an epic's merge request | the dev lead, at once | code |
| an employee's, without a tag | whoever it may concern | a model, at most once a minute |

- A message with a tag never needs a model, also when the tag wakes nobody: your own `@human`, or the author's.
- Somebody always answers in `#product`, and on a ticket: the product manager in `#product` and on an epic or a story,
  and on a task the coder that works on it, or else the dev lead. If a message settled something, it's the state after
  that which counts. Of several employees with the role, the one with the fewest runs answers.
- A reply never waits for the work. When a task has gone back to In Progress and no coder has taken it up again yet, the
  dev lead answers, also when a coder had it before. That stays so when a coder takes the task right after.
- A question on the merge request is a message on the epic, by `<login> on GitHub`. There the dev lead always answers, not
  the product manager. A model has said before that it's a question ([connectors](connectors.md), section 5). A tag in it
  wakes nobody.
- Whoever says there what the project requires of a merge or a release reaches the dev lead in the same way.
- Each such question needs its answer. A message sent to the question's number answers only that one. One sent to the epic
  answers all of them that the session was shown there.
- A message in `#instructions` and a reaction wake nobody.
- An employee that expects a reaction has to tag. Its role's instructions say so.
- Untagged messages of employees are collected. Once a minute at most, one model call goes through all of them, over all
  threads of the swarm. When there are none, there is no call.
- A call for one of your messages takes along what has been collected so far.
- Only one call runs at a time. A message of yours that comes meanwhile gets the next one, at once.
- The minute counts from the start of the last call, which is saved, so a restart doesn't shorten it. When the clock was
  put back and that start lies in the future, it counts from when that is noticed.
- A call that failed is tried again after 1 minute and after 5. After the third time, the next start or a new message
  tries again. A new message of yours never waits. A call that was interrupted is no failed try.
- For whom a message was, by a tag or by which call, is saved. An employee that isn't in the settings any more is never
  woken up.
- The model only answers who has to wake up. It gets the new messages by thread, up to 5 messages before them, and who
  follows the thread, with their roles. The usual answer is "nobody".
- An answer that leaves out a message, or names somebody who doesn't follow the thread or wrote the message, is a failed
  try. After the third one you're told.
- When only the authors themselves follow the threads of all new messages, no model is asked, and nobody wakes up.
- It's the model that also decides LLM transitions, and while its provider can't be used, calls wait.

When you ask something, somebody wakes up, and usually only one. When it's unclear who, it's the product manager. Between
employees it's nobody, unless a message clearly needs somebody who isn't tagged. The model gets these examples:

| # | Where | Who writes what | Who wakes up |
|---|---|---|---|
| 1 | `#general` | you: "The login page is slow." | product manager |
| 2 | `#general` | you: "Why do we use SQLite and not Postgres?" | dev lead |
| 3 | `#general` | you: "Do we test what happens when the disk is full?" | QA lead |
| 4 | `#general` | you: "What is everyone working on?" | everyone in the channel |
| 5 | `#general` | you: "Nice work today, thanks!" | nobody |
| 6 | a thread where the dev lead just explained something to you | you: "And what if two of them run at once?" | dev lead |
| 7 | the same thread | you: "Ok, makes sense." | nobody |
| 8 | `#dev` | coder: "The cache is in, check takes 40 seconds now." | nobody |
| 9 | `#dev` | coder: "The plan says to delete the old table, but the import still reads it." | dev lead |
| 10 | `#dev` | coder: "I turned off the upload test, it fails now and then." | QA lead |
| 11 | a thread of the dev lead and a coder | dev lead: "Agreed, then we do it that way." | nobody |
| 12 | `#dev`, with the product manager in it | QA lead: "The story doesn't say what happens to orders without an address." | product manager |
| 13 | `#general` | you: "Nothing may be released here without a yes from the security team." | dev lead |

## 4. Second step: what is relevant for me

- An employee that was woken up gets one session, with everything that is new for it since it last looked, over all its
  channels and threads.
- New is what others wrote in all that it follows and it hasn't handled in an earlier session.
- It decides for itself what is relevant: it answers, does something about it, or does nothing.
- Then all of it counts as handled, so nothing wakes it up twice.
- A session that failed or was interrupted handles nothing. It's tried again like a call, for each employee on its own.
  After the third time, the next start or something new that wakes it up tries again.
- When somebody says what the project requires of a merge or a release, and somebody else than the dev lead answers it,
  such as the product manager on an epic, that one tags the dev lead, who adds it to the requirements.
- An employee has only one session at a time for a thread. What is written there meanwhile comes right after. Its other
  threads don't have to wait for that.
- If somebody wrote in the thread while an employee was preparing its answer, the answer isn't saved. The employee is
  shown what is new and decides again. So nobody repeats what was just said.
- A message of yours that a model still has to decide about isn't shown to a session that is already running, and doesn't
  hold up its answer. The next session gets it, together with what it settled.

## 5. Writing to an employee that's working

- It answers in a second session, so you never wait for the work to end. That session reads the end of what the first one
  has said and done so far. When the messages are about the same epic, or about no ticket, it also has a copy of the
  first one's files, with what isn't committed yet. What it changes there doesn't get into the work.
- The working session gets what others write on its ticket together with the reply to its next command to the swarm, each
  message once, so it can take it into account.
- Only the session in the chat answers a message, and only there it counts as handled.

## 6. Limits

- The core counts the employees' messages in a thread, or on a ticket, since your last one. At `limits.thread_messages`,
  50 by default, nobody is woken up there any more, not even by a tag, and you're told. Reactions don't count.
- Your next message starts the count again, and the tags that waited wake up whom they name.
- What is written there meanwhile waits for no call and comes along in no session. A session that is already running may
  still post. Other threads go on.
- When an employee was tagged or has to answer and fails to, you're told why.
- What you're told (section 12) doesn't count, and neither does a question from the merge request. Such a question doesn't
  start the count again either. At the limit, it waits for your next message too.

## 7. What a session gets to read

- The thread, its ticket, the epics that come from it, and everything you wrote in `#instructions`. A message there that
  was replaced is left out. The instructions are part of every agent's request, also outside of the chat.
- If a thread is very long, it gets the first 5 messages and the last 20, and can look up the rest. A message that it
  has to answer is never left out.

## 8. Messages don't change

- A message can't be changed, because others may already have answered it or worked with it.
- To correct one, write a new message that links to the old one and says that it replaces it. It's handled like any other
  new message. Only the author can do that, and in the same thread or on the same ticket.
- Tags and reactions don't change either. The same reaction of somebody to a message counts once.
- A reaction that isn't an emoji is refused.
- If a message is changed in an external chat, the swarm ignores that.

## 9. Search

- Messages and tickets are searched with SQLite's full-text search, by you on the website and by employees with a command.
- Found is what has all the words, the newest first. Upper case and accents don't matter, so `Muller` finds `Müller`.
- Whatever is typed is taken as words, never as search syntax.
- A ticket is found by its title and its latest text, rules or plan. The index changes together with the ticket.

## 10. Questions about tickets

- A question that an agent asks about its ticket, the answer to it, and passing it on are each one message on the ticket.
  It's saved together with what it does to the ticket.
- A question and passing it on tag whoever is asked: of several employees with the role, the one with the fewest runs.
  That one answers, unless it isn't in the settings any more. Then anybody with the role does.
- That tag starts no session in the chat. The question is work for the one who is tagged, so it's answered once.
- A question to you tags `@human`, and is new for you.
- You pass a question on by tagging an employee in what you write there, when a model says that it's no answer. The first
  one you tag is asked, instead of being woken up, and any others are woken up as usual. If the model decides on several
  of your messages at once, the last one with a tag counts, and none of them wakes up the one who is asked.
  You can also give it back to whoever passed it to you, which an employee can't.
- When the model says that it's an answer, it is one, and whoever is tagged is woken up as usual.
- When you tag whoever asked, you want to know more. The question stays yours, and the one who asked is woken up.

## 11. `#help`

- It belongs to no project, so it's a small chat of its own in the swarm's own database, with the assistant as its only
  employee. The code is that of a project's chat. There is no `#general` and no `#instructions`, and nothing there is
  about a ticket, so no model decides anything.
- The assistant answers every message of yours, whomever it tags. The tag of an employee is only text there, and no
  project can have a channel with this name. So no employee finds it by searching, reading or being tagged.
- It answers all threads with something new in one session after the other. What it couldn't answer in three tries is told in
  the thread.
- As long as there is no sign-in for its provider, or that is refused or used up, code answers with a fixed text: what is
  missing, and that you sign in under Settings, Accounts. The assistant answers the message itself once it can. When no provider at all
  is connected, you're told so without asking.
- A password, a token or a key is taken out of your message before anything of it is written to a file or saved, and
  `•••` stands there instead. Code answers that, so no model sees it and no record has it: replace it, and sign in
  under Settings, Accounts. It's found by how the services begin theirs, by the word in front of it, or because it's long and random.
  So it can be missed, and a harmless word can be taken for one.

## 12. What you're told

| What | Where | Who says it |
|---|---|---|
| an epic is merged, and whether `main` had moved in that moment | in the thread or on the ticket that it comes from, or else on the epic | product manager |
| somebody else merged an epic: who, whether it had passed CI, and what was cancelled with it | the same | product manager |
| what stays in `main` of a cancelled epic, when it was merged after you wanted it cancelled | the same | product manager |
| an epic waits for your approval | on the epic | product manager |
| somebody else pushed commits to an epic's branch, closed its merge request or deleted its branch, and what you can choose | on the epic | product manager |
| the same for the draft of a task | on the task | product manager |
| what was left out of commits that you wanted, or that they can't be imported or dropped yet | on that ticket | engineering manager |
| somebody merged the draft of a task, or pushed commits to one that isn't needed any more | on the task | engineering manager |
| the service goes on refusing to merge an epic, with its reason | on the epic | engineering manager |
| a merge was refused, and maybe that's something that the project always requires. It wakes the dev lead | on the epic | engineering manager |
| the team can't solve something, or a model can't decide what you said | on the ticket | product manager |
| an employee failed to answer | in that thread or on that ticket | product manager |
| the employees reached the limit on messages | in that thread or on that ticket | engineering manager |
| a usage limit is reached or a sign-in is refused, since when and until when, and what you can do: once for all projects | in `#help` | assistant |
| no account is connected for a provider that work waits for, or the file with the sign-ins is damaged: once for all projects | in `#help` | assistant |
| the remote of a project can't be reached for 10 minutes, or refuses the sign-in, and when that is over: once for all projects | in `#help` | assistant |
| no provider is connected, and how to connect one | in `#help` | assistant |
| something that you wrote while a project didn't run can't be taken in, with its text and the reason | in `#help` | assistant |
| the project's CI takes longer than 30 minutes | on that ticket | engineering manager |
| no check has started in the project's CI within 10 minutes, so the suite on your machine is what counts | on the epic | engineering manager |
| the whole suite runs on your machine for a task instead of in the project's CI, and why | on the task | engineering manager |
| no model could say who has to wake up | in `#general` | engineering manager |

- It says what happened, what that holds up, and what you can do. When you have to answer, it names the ticket, such as `#12`, or the
  address of the thread. The website makes a link of both.
- Each problem is one message, also after a restart. When it was over and comes back, it's told again. That of an
  account is over as soon as it can be used again.
- It wakes nobody but the dev lead where the table says so, and needs no model, so it also works while no model can be
  asked.
- What an employee asks you is its own message, also whether you agree to an epic. Nothing is written beside it.
- `serve` prints all of it too.
