# Data

*Draft. What swarm.cafe saves. Each project has one SQLite database with all of it, except the full records of runs. Only
the core writes to it (see [Overview](overview.md)), with one exception: what is known about a commit is saved by the thread of
the epic that makes it, since it has to be there before the branch moves, and it moves no ticket. What belongs to no project is
in a small database of the swarm.*

## 1. Tickets

Epics, stories and tasks are the same kind of record. Each project counts its own, so two projects can both have a ticket 12.

- Every ticket has a level, a parent, a title, a text, a state and comments.
- A blocked ticket also has the state it came from, and the question it waits for.
- An epic has a place in the order, and may have a source, such as `SHOP-412`.
- A task has a plan, the tasks it builds on, the rules of the story it covers, and whether it requires CI.
- Each version of a task's plan says in which repository it works and what is done in it: work, or for a task of the epic's
  release a merge, a wait or a change. A wait has no repository, but may have the command that ends it. A task from before
  there were several repositories says nothing, and works in the project's first one.
- A finding that became a task is linked to it.

## 2. Versions

- Every change to a story's text or a task's plan makes a new version. Old versions are kept.
- Your agreement belongs to one version. A new version needs a new agreement.
- A result names the version it was made for.

## 3. Visits

- Every time a ticket enters a state, a new visit starts. What is done there belongs to that visit.
- Transitions only look at the current visit. That is how old results never move a ticket again.
- After a question, coming back from Blocked continues the same visit, so nothing done before is lost.
- After a clash, or after findings that need a new plan, the answer starts a new visit. What was handed in before no longer
  counts.
- What is handed in for an earlier visit is saved with that visit and moves nothing.
  Three things aren't saved when they're late, but refused with the reason: a plan, since it would create tasks, the
  solution of a conflict in protected files, and a change of protected files whose work has ended.

## 4. Results

| Result | What is saved |
|---|---|
| commit | the branch, the commit, and what the coder says about it |
| check | the commit, the content it ran on, passed or failed, the output, and how long it took |
| CI | the commit, passed or failed, whether the whole suite ran on the machine or only in the project's CI, the output, and how long it took |
| `main` brought in | the version of `main`, whether it fitted, the commit the epic is afterwards, and what check said when it failed |
| review | the commit, the reviewer's role, approved or not, and the changed tests |
| finding | what is wrong, where, what would fix it, and what became of it: fixed by a task, solved by the product manager, or accepted by you, and the repository when somebody said it. For a conflict with `main` also its files, which of them are protected, and the commit that solves those |
| question | who asks, who is asked, the text, the answer, and each time it was passed on: by whom, to whom and why |
| protected files changed | the files, the commit, the product manager's work it belongs to, and what check said when it failed |
| note | who found something out about the ticket, and what. It moves nothing. The swarm leaves one about what it left out of somebody's commits |
| approval | who gave it, where, and for which commit |
| approvals needed | that the service requires approvals on the epic's merge request, although the project asks for none there, and what the project asked for: none, or yours |
| change asked for on the merge request | who asks, whether in a comment or in a review that requests changes, the text, the number of its news, and what became of it: no change, withdrawn, a finding, declined by you, or part of the stories. The text of a review can be empty. Once a model has said so, also how much it changes (small, unclear or large), and for a comment whether it asks something. When it isn't small, also the last question in which you were asked about it, and when you decided. With several repositories also the one whose merge request it's on |
| somebody else changed the merge request of an epic, or the draft of a task | the ticket, who, whether they pushed commits, closed it, deleted its branch or merged one of several repositories too early, the repository, the commit and the titles of all commits, and the last question in which you were asked about it |
| merged by somebody else | who, the commit it became in `main`, and whether it had passed CI |
| merge | the commit, what it was merged into, whether `main` had moved in that very moment, and for a task the commit it became on the epic's branch |
| repository merged | the epic, the repository, the commit it became in `main`, whether somebody else merged it, and whether `main` had moved in that very moment |
| waited | that what a release task waited for has happened |
| ready from the import | that an epic is Ready without your yes to its text, because it fixes what failed at an import or adopts a repository, and whether all other epics wait for it |
| fact about a commit | the repository, the commit, its ticket and work, who made it, whether it was saved when its work was stopped, and what CI fixed with it |

- **The commit of an epic** is the last one of these: `main` was brought in, the product manager changed protected files, a
  task was merged, or CI handed in its result. CI names the commit it tested, with the `main` it brought in and what it
  fixed. A review of any other commit is refused.
- **The project's folder:** the table `project_folder` is from when a project could be a folder on your machine. What it has
  stays, and nothing is added.
- **The content** is Git's ID of the whole tree. Two commits with the same files have the same one.
- A coder's commit and the check that passed on it are handed in together. A hand-in that check refused is saved as a
  failed check with its content and without a commit. A check that passed always has a commit.
- A result belongs to the piece of work it was started for. If that work has ended, the result is **late**, also when
  the ticket is still in the same visit, for example because somebody else has taken it since. A late result is saved
  with the visit of its work and marked as late. It moves nothing and counts for nothing.
  There is one exception: a late CI run that passed with small fixes still cancels the epic's approval, and its commit is
  the epic's. Its fixes are on the branch, and nobody has approved them.
- Work that was interrupted leaves no result.
- **A repository that is merged** stays saved as merged. When the epic changes it again, it's merged again and gets another row.
- **An epic that somebody else merged** is done as it was. For that step, the database doesn't ask for the reviews, CI,
  the approval, your yes and the swarm's own merge, but only when it's saved that somebody merged it. Everything below
  the epic still has to be closed. In the same way it takes a merge on another `main` only when the merge says that
  `main` had moved in that moment.

## 5. History

- Everything that is saved is an **event** with a number that only grows: something handed in, a question to a model, its
  answer, an epic getting its turn, or a step. So all of it has one order.
- What is handed in carries an ID from its sender. When the same one comes twice, it's saved once.
- A **step** is one transition that was taken. It can move several tickets, such as a cancelled story with its tasks, and
  each of them gets its own line in the history.
- Every transition that was taken is saved: when, from where to where, which transitions were asked, what each answered,
  and why.
- For an LLM transition, that includes what the model was given and what it said.
- The history only grows. Nothing in it is changed or removed.
- The website draws a ticket's way from it, and `check --full` and `verify` compare it with the model of the workflow.

## 6. Conversations

- Channels, their employees, threads, messages, tags and reactions.
- A message is either in a thread of a channel, which is named after its first message, or a comment on a ticket. Both
  are saved in the same way, whatever chat or board is connected.
- With each tag, whether it wakes up whom it names.
- Up to where you have read each thread and each ticket's comments. What in Activity waits for your answer isn't saved, but worked
  out from the tickets, the messages and the accounts.
- Who had to wake up for a message, by a tag or by which call to a model.
- For which messages it's settled who wakes up without a tag, by a call or because nobody could.
- What each call was about and each session got to read, and the threads that an open session holds.
- What an employee has handled, and in which run. A message is new until then.
- Something you say can settle what a ticket waits for: your agreement, your approval or your answer, also when
  a release task waits for something outside of the swarm. That is saved
  together with the message, and a model decides what it means.
- From which message an epic comes. So a yes in that thread is found to be for that epic.
- A message never changes once it's saved, and neither do its tags and reactions. If it's changed or deleted in an external
  chat, our copy stays as it was.

## 7. The outside world

- Which ticket, message or merge request of ours belongs to which one outside.
- What still has to be sent. It's saved together with the change it comes from, with an ID of its own, so it's sent even
  after a crash and never twice. A merge that didn't succeed before its epic left Release is marked as given up.
- What you decided about somebody's commits, until it's done. It's saved with the step that your answer led to, and what
  the swarm had pushed before them is saved beside it. So both can be done again after a crash.
- How far each connector has read: the number of the last news that was dealt with. It's saved together with what that news
  led to. News that was refused counts as read too, so it's never handed in again.
- A merge that a service was asked for stays open with its work until it's known what became of it. The next start asks
  that first.
- That you were told about an outage of GitHub or a refused sign-in is in the swarm's database, with the message in `#help`.
  So you're told once for all projects that use it, and once when it's over.
- Which account of a provider can't be used, why, since when and until when is in the swarm's database too, with a hash of
  its sign-in, which tells whether there is another one by now.

## 8. Runs

- Every run: the employee, the role, the provider and model, start and end, how it ended, and what it cost. It's about one
  piece of work on a ticket, about one decision of a model for a ticket, or about messages: a call that asks who has to
  wake up, or a session of an employee. Those messages can be in several threads and on several tickets.
- Every run of a gate: the ticket, the agent's run that asked for it, the gate and its command, the content it ran on,
  whether it passed, how long it waited for a slot, how long it took, and its file. A pass counts for the same gate,
  command and content.
- A gate run that was stopped, or broke off without a result, isn't saved, because it says nothing about the content.
  Neither is a check that passed while files changed. Only their log stays.
- When the whole suite passes on an epic while files change, it's saved as failed. On a task that is a pass, but only the
  task's result and the log are saved, and no run of the gate. Otherwise it would count for an epic with the same content.
  In both cases, the end of the log names the files.
- An agent's run is saved when it starts and once more when it ends, together with what its work ends with. A gate's run
  is saved when it ends. After that, neither changes.
- When a failed ticket may be tried again.
- Which runs are halted, with the folder that keeps the session, until it goes on in another run or is given up.
- What happened during a run is a file of its own next to the database, because it can get large.
- Runs and their files are kept until you remove them.

## 9. Settings and sign-ins

- Everything of a namespace is in the folder `~/.swarmcafe/<namespace>`, outside your repositories:
  - `settings/shared.yaml`: the settings that all projects share, such as the limits and the slots of the gates.
  - `settings/<project>/project.yaml`: the settings of one project, such as its repositories, its employees and its models.
    With several repositories, each can say with `needs` which others are merged before it. The import finds that out, and
    you can change it.
  - `settings/<project>/gates/`: `gates.yaml` with the tools and the time limits, and the scripts `check` and `verify`.
  - `settings/<project>/requirements.md`: what has to be observed when something is merged or released.
  - `imports/<project>/`: the code of a project while it's imported. It's removed when that is done. What the import found
    is in there too until all of it is saved, so a crash meanwhile changes nothing about how the import ends.
  - `projects/<project>/`: the project's database, its clone, its worktrees and the output of its runs.
  - `shared.db`: the swarm's own database, with the state of each project and the chat of `#help`.
  - `help/`: the records of the assistant's sessions, and what you wrote in `#help` until the swarm has taken it in.
- They are files that you can read and edit. The website changes the same ones, and only the changed value, so your comments
  stay.
- The folder `settings` is a Git repository. The swarm commits every change there, also what you change by hand: at the next
  start, or before an epic changes a gate. So the version before is always in the history, also when yours is wrong.
- Once `backup` in `shared.yaml` names a remote, each commit is pushed there. A push that fails stops nothing: you're told once
  in `#help`, and it's tried again with the next commit and at the next start. When the remote has other commits, nothing is
  overwritten, and you're told how to bring both together.
- **An archived project** keeps its settings, its database, its repositories and the records of its runs, so everything of it
  can still be read. A merge that is running is finished, and everything else is halted, as when an account is used up. Its
  containers, images and package folders go. Its database still gets the tables of each new version. When the swarm ended
  in the middle of that merge, the next start finishes it first.
- **Taking it back** asks its remotes again whether they can be used. Until they've said so it stays archived, and when they
  can't be used, `#help` says why and what to do. That it's wanted back is saved, so the next start asks them again if the
  swarm ends meanwhile. Then its image is built again, and its halted agents go on.
- **Deleting an archived project** removes `projects/<project>/` and `settings/<project>/`, and the notes that it was the last to
  have a slot of a gate. That it's being deleted is saved first, so the next start finishes what was broken off. The remotes
  aren't touched, so a merge that had begun isn't gone on with either. The history of `settings` keeps the older versions of
  its files, also in the backup, and `#help` says so. What Git ignores there never gets into it.
- **What you ask for with a project**, such as adding or archiving it, is checked at once, so a wrong address or name is refused before anything
  happens. Then it's a file in `orders/`, which the swarm takes in. When it's stopped before that,
  the next start does it. The check counts what you've asked for before and isn't done yet, so the last thing that you say
  about a project counts, or is refused with the reason. When it can't be done any more by then, `#help` says why. A file
  that is still there after a crash isn't done twice.
- What you leave out of a file has its default. A list of your own replaces the default one. Nothing of the default list is
  added to it.
- A repository of a project has a name, an address, the branch that epics go to, and `merge`. That says how an epic gets
  there: `rebase`, the default, or `commit`, which adds a merge commit ([repository](repository.md), section 8).
- A project with several repositories runs its whole suite on this machine, with a script in `gates/`. Only one with a single
  repository can leave that to the project's own CI.
- They are read once, at the start. Everything wrong in them is reported together, each with its file, its place and what is
  allowed. A password in an address is never shown.
- With a wrong `shared.yaml`, `serve` refuses to start. When only the settings of a project are wrong, that one doesn't run,
  `#help` says why, and all others do. A swarm also starts without a project, and without a sign-in for a provider.
- What keeps a project out and isn't in its settings can pass while the swarm runs, such as a missing branch, a rule on GitHub, a
  program that isn't installed, or an image that can't be built. So the project is tried again, at most 5 minutes apart. You're only
  told again when something else is wrong.
- A container and an image have the namespace and the project in their names, so two projects never share one.
- The slots of the gates and their locks belong to all namespaces on the machine.
- Sign-ins are kept apart from the settings, in `sign-ins.json`, which only you can read.
- `swarmcafe login claude` runs `claude setup-token` in a pseudo-terminal, which opens your browser. It takes the token
  out of what the program draws, tries it with a short request and saves it. The token is never shown.
- The program gets a settings folder of its own, which goes afterwards, and only the environment variables that it needs.
  So the sign-in that Claude Code has on this machine stays as it is.
- When no browser opens, `login` shows the link and takes the code that the page gives you. After 10 minutes it gives up.
- Without a terminal, `login` reads a token from standard input.
- `swarmcafe login github` asks you at a terminal which way you want, and doesn't take a token. No project has to be there
  yet. A repository, such as in `swarmcafe login github owner/name`, says whose repositories the sign-in is for. Without one
  it's the first of your projects on GitHub, and when there is none, an app asks for it.
  - **As an app.** A page on `127.0.0.1` has you sign in to GitHub first, and then make an app with exactly the rights that
    the swarm needs. The app belongs to the owner of the repository, so there is one for each owner. Its key is saved as
    soon as GitHub gives it, since that happens only once. When the app isn't installed for the repository yet, `login` and
    `check` give the link, and the next `login` takes the same app. Over SSH, `login` also shows the command that makes the
    page reachable.
  - **With your own account.** The token comes from `gh` each time and is never saved. If `gh` isn't signed in, `login`
    starts its sign-in. It covers every repository that you can reach.
  - What you signed in with last counts, also where the other way is saved too. The apps stay saved. One from before there
    could be several is still used for its owner.
- The website signs in to all of these with the same code, and `swarmcafe login` is there for a terminal. For your own account, it runs
  the sign-in of `gh` and shows its code.
- Each sign-in for GitHub has the time at which it was found to work. So what you were told about it before that isn't shown any more.
  When GitHub refuses the new one too, the accounts on the website say so as soon as it was tried. `#help` doesn't say it twice.
- Every sign-in works while the swarm runs, and counts at once. `swarmcafe logout` removes a sign-in: whoever works with it
  finishes, and nobody starts with it.
- `check` tries the sign-in for GitHub. When GitHub can't be reached, it says so, and that is no problem of the settings.

## 10. What the database refuses

The database is the last protection: even a mistake in the core can't save something that must never be true.

- Every assumption of the [ticket workflow](../implementation/workflow.md) that the database can check is a constraint in
  the schema, with the assumption's name. When it refuses something, it says that name.
- No repository of an epic is saved as merged by the swarm while a review, an approval or the whole suite is missing, or while
  the epic doesn't have its turn. What somebody else merged is only written down.
- Once one of an epic's repositories is merged, no step leads it out of Release but the end, a cancel, or a block that comes back
  there. It's only done when every repository that it changes is merged as the epic changed it last, except when somebody else
  merged it as a whole, or the last one before all was ready.

| What it protects | How |
|---|---|
| allowed values, and what belongs together in one row, such as a blocked ticket and the state it came from | `CHECK` |
| only one of something, such as one task in an epic's worktree, or one epic that has the turn in CI and Release | unique index with a condition |
| nothing points to something that doesn't exist | foreign key |
| every value has its type | `STRICT` tables |
| what never changes: history, messages, old versions, finished tickets | trigger |
| only defined transitions change a state, and never without a line in the history | trigger, and a table of the transitions, filled from the code at every start |
| what spans several tickets, such as "nothing below a cancelled ticket is open" | trigger on the step, which is saved last |

- If one of these isn't true, nothing of the change is saved.
- A refused change is a bug in the core. It's recorded with the name of the assumption, the transition and everything it was
  decided on.
- After a refused step, the ticket stays where it was and is stuck, with the bug as what it waits for. It's tried again
  after a restart, because only changed code can help. Other tickets go on.

## 11. Changing the schema

There are two schemas, each with its own versions, snapshots and migrations: `store/schema.sql` for a project, and
`projects/shared.sql` for what belongs to no project. The same command, proofs and checks cover both.

- Every change to the schema is a migration, and none may lose anything that is saved. There is no way to declare a loss or
  to have one approved.
- Every version of the schema has a number and a snapshot, and the database holds the number of its version. A database from
  before the versions counts as version 1.
- A migration leads from one version to a later one. It's a list of allowed operations, and contains no SQL of its own. The
  SQL is generated from it, and the swarm only runs that.

| Operation | What it does |
|---|---|
| `add_table` | a new, empty table |
| `add_column` | a new column, with the same value or none in all old rows |
| `rename` | a new name for a column or a table |
| `rebuild` | the same data in a table that is made anew, such as with its columns in another order, or without a reference or a `UNIQUE` |
| `loosen` | a rule that allows more than before, or a `CHECK` that goes |

- No operation removes saved data. A column that nobody needs any more stays.
- The operations have to give exactly the new schema, or the migration is refused. Types and primary keys never change.
- Views, triggers and indexes are made anew without an operation.
- **CQL proves every migration for every possible old database:** nothing is lost or invented, and the result
  satisfies all rules of the new schema. One that can't be proved isn't used.
- **Every migration is tried on fuzzed databases**, because the proof doesn't cover the SQL on a real SQLite. They are filled
  from what the old schema says about its tables, rules and references, with unusual values such as empty and very long texts,
  NUL characters and the largest numbers. Every optional column has to occur with and without a value, and every listed value
  has to occur, or the test fails. Afterwards every value and its type is compared with what the operations say.
- CQL can't state a rule about several values, such as a list of states. SQLite then tries every combination of the values
  that the old and new rules name, with NULL and one other value for each column, and no row that the old rules allow may
  break the new one. A rule that does more than compare columns with fixed values, such as looking into JSON, has to be the
  same as before.
- A proof that takes too long, fails or gives no result counts as refused.
- **Recorded databases show that the swarm goes on.** For each version, databases are recorded in the middle of a scripted epic
  with its chat. Each one is migrated to the latest version, and everything in it is compared. Then the epic goes on to the same
  end as without a migration, and the triggers still refuse what they should.
- An example that follows version 1 is proved and tested like our own migrations.
- The proof is saved next to the migration. `check` only compares whether it still belongs to the schema and the migration,
  and refuses any change of the schema without one. It also refuses any change of a migration that is in `main`.
- CI proves and tries the migrations again when a pull request touches one, and all of them after each merge
  ([Testing](testing.md#8-heavy-parts-and-dvclock)). `verify` doesn't.

**`just migration` makes the migration** after `schema.sql` or `shared.sql` was changed. For each of the two:

1. It compares the schema with the last snapshot, and drafts the list of operations.
2. It names what it can't know, such as the value that old rows get in a new required column. You add that to the list and run
   it again. When a column or table is gone, you put it back or write down its new name. A rename is never guessed.
3. It generates the SQL, has CQL prove the migration, tries it on fuzzed databases with five new seeds, and records databases of
   the new version.
4. Only when all of that has passed is the new version saved. Otherwise only the list is, and it says what is wrong.

- A branch has at most one new migration. Running the command again makes it anew.
- A migration in `main` never changes, since a swarm may have run it. A wrong one is replaced by one with a new number, which
  starts from the same version. The number of the wrong one is never used again.

**At the start of the swarm:**

1. `serve` takes the lock of `shared.db`, and keeps it until it ends. So the swarm runs only once. Then it migrates `shared.db`,
   whose copies are in the folder `copies` of the namespace.
2. After that all projects get ready at once, and each starts as soon as it is. Each has its own lock, and everything from
   here on only concerns this one. When its database can't be migrated, it doesn't start. Then its settings, its remote and
   its image are checked. Nothing is migrated while something is wrong with them.
3. An older database is copied, with everything that SQLite still keeps in `swarm.db-wal`. The copy is in the folder `copies` of
   the project, named after the time in UTC and the old version, such as `2026-01-05-093000-version-1.db`. It gets that name
   only when it's complete and on the disk. Without a copy, nothing is migrated.
4. All missing migrations run in one transaction. The search index is filled again from the messages and tickets when its
   definition has changed. Before anything is saved, all references are checked, and the schema is compared with the last
   snapshot. When something fails or the process is killed, the database stays as it was.
5. `serve` says from which version to which it was migrated, and where the copy is.

- Every copy is kept until you remove it or the project, and none ever replaces another. Only a start that failed is no reason
  for a second one: the next start uses the same copy as long as the database hasn't changed.
- Only `serve` migrates. The website never does: a project whose database is still an older one only has the line that says why it doesn't
  run. Whoever is reading while the database is migrated sees the old state to its end.
- A database from a newer version of swarm.cafe is refused, and so is one with a version that was withdrawn. Only its project
  stays out then. When it's `shared.db`, `serve` refuses to start. For a withdrawn version you're
  told which copy to put back. `swarm.db-wal` and `swarm.db-shm` have to be removed then, or SQLite would mix them with the
  copy.

**A namespace from before there could be several projects** is taken over by the next `serve`:

1. The database is copied. Then everything of the project moves to `projects/<name>/`, the database last. The name comes from
   the address of its repository. The records of old runs are also found at their old place, through a link.
2. `config.yaml` is split into the files of section 9, and kept beside them as `config.yaml.old`. The project keeps its check
   and its whole suite in its repository, and the scripts in `gates/` call them.
3. What the messages of an open epic's commits say about them is read into the database, once.
4. A project in a folder can only be read until you name its remote. That has to contain the folder's `main`. The folder itself
   is never touched again.

Every step can be done again, and `config.yaml` moves last. So a start that was killed goes on with the next one. The other
commands say to run `serve` first.
