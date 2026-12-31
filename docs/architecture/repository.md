# Repository

*Draft. How the swarm handles a project's repository: worktrees, branches and merges. What the product promises is in
[T6](../design/T06-from-task-to-merge.md), [T7](../design/T07-the-whole-epic.md) and
[T9](../design/T09-the-repository.md).*

## 1. The worktree manager

- The worktree manager is part of the runner. It's plain code and runs on the machine, outside every container.
- It keeps one central copy of each repository of a project, which is on a remote: on GitHub, or on any other server
  that Git reaches over SSH or HTTPS. A folder on your machine is refused, and so is a `file:` address. Your own clone is never
  touched.
- An address on GitHub can be one for HTTPS or SSH. The swarm itself always uses HTTPS there, with its own sign-in
  (section 9).
- It fetches `main` when the swarm starts, when an epic starts, and when `main` is brought into an epic. A commit you make
  on `main` yourself counts as `main` having moved.
- All worktrees belong to this copy, so a new one never clones the repository again.
- Only the worktree manager creates worktrees, switches branches, commits, merges and pushes. Agents never do.

**A project on GitHub.**

- `check` asks GitHub whether the default branch is there and whether the repository allows the way to merge from the
  settings. If not, that has to be put right first.
- It also says what would be better, which is no problem: the default branch should require the checks of the project's
  CI, and that a branch is up to date before it's merged. When every push ends the approvals, it points that out. When the
  sign-in may not see all of the rules, it says so.
- While GitHub can't be reached, the swarm works with the `main` that it has. Whatever needs GitHub is repeated after 5,
  10, 20 seconds and so on, at most 5 minutes apart. That is no failed try. Epics that are being built go on, and those
  that have to begin, to be brought up to date, to be opened or to be merged wait. Only the first start needs GitHub.
- An epic that waits like that in CI gives CI's worktree free, so tasks that require CI go on. When its CI agent has made
  the suite pass and GitHub is away, the agent's work ends there, and plain code opens the pull request later.
- A sign-in that is missing or refused waits in the same way, and a new one counts without a restart.
- A project that never got its code can't start without GitHub. It's tried again with the same pauses while the swarm runs,
  and at once after a new sign-in. The same holds for an account of yours without the right to push workflows, also when the code
  is there, since GitHub would only refuse it once an epic is done.
- You're told in `#help` when GitHub has been away for 10 minutes, and at once when the sign-in doesn't work. That is one
  message for all projects, and one more when it's over. Both also hold over a restart.

**Git LFS.** When a `.gitattributes` in the project gives files to Git LFS, the swarm's Git does too. Otherwise nobody needs
`git-lfs`. If it's missing and the project uses it, `check` and `serve` say how to install it. So does the swarm when a task
is the first to give files to Git LFS.

- `main` only moves in the central copy once the content of its files is there too. So every worktree has the real files.
- What the project doesn't have yet is sent before the branch that needs it, also before `main`.
- Only the project's own server is asked, whatever a `.lfsconfig` names, and only that one gets the token.
- Two versions of such a file are a conflict without marks, as in any file that isn't text.

**Any other remote**, over SSH or HTTPS. The swarm reaches it as your own Git on this machine does.

- Nothing asks for input. SSH runs in its batch mode, so a key that needs a passphrase has to be in an agent already. A
  server that wants a password is refused, with how to put that right.
- Git LFS works over SSH too. The server then has the program `git-lfs-authenticate`, which says where the files are.
- It's waited for like GitHub: whatever needs the remote is repeated, and you're told after 10 minutes. The first start needs
  it.

**Adding a project.** Plain code tries each remote first, with a time limit of 30 seconds for each check: that it can be
read, that the branch is there with a commit, that the swarm may push there, and on GitHub that the way to merge is allowed.
On GitHub, the rights of the sign-in say whether it may push. Elsewhere, a push of a new branch is only tried, with
`--dry-run`. What is needed on this machine for that is in a temporary folder, and one repository that is refused refuses the
whole project. `check` tries the remotes in the same way. The files in Git LFS are only fetched with the code, when the
import begins. Such a fetch has no time limit, but ends when nothing has come for 30 seconds. When Git on this machine has no
name or address for your commits, nothing is added, and you're told the two commands that set them. What each branch on
GitHub requires before a merge is told when it's added: its approvals, its checks and whether it has to be up to date.

## 2. One folder with worktrees for each epic

```text
worktrees/12/
  web/  api/     a worktree of each repository of the project, also when there is only one
  gates/         the project's gates from the settings, unless all repositories have their own
```

- An epic gets a folder when it's started, and keeps it until it's done or cancelled. The coders, the reviewers and
  check use it in turn. CI has a folder of its own, which is created from Git and stays from epic to epic.
- "Worktree" means the whole folder below, where it makes no difference.
- So the tasks of an epic are built one after another. A task has the worktree from In Progress until it's merged, and
  gives it up when it's blocked.
- Several epics are built at the same time, each in its own worktree.
- After the epic, the worktree goes to the next one, with everything built in it. A new worktree is only created when none
  is free.
- An agent that only plans or answers gets a reading worktree, with the source code and nothing built. No other agent has
  it at the same time. One that answers in the chat gets the newest code of the ticket that it's about, or else of `main`,
  or a copy of the files that it's working on itself.
- Reading worktrees stay and are used again. Such a worktree moves to the wanted commit, so only the files that differ are
  written, and everything else that the last agent left is removed, also what Git ignores. A new one is only created when
  none is free, or when one can't be put in order any more. After a restart all of them are free.
- Which epic has which worktree is noted down in a folder beside the worktrees that no container sees
  (`worktree-owners`). Versions before kept these files among the worktrees. The first start of this version moves them,
  so an epic that is half built keeps its worktree and what is unfinished in it. From then on, such a file among the
  worktrees means nothing.
- Versions before also had one worktree in place of each folder. The first start moves it into a folder of its name, with
  everything built and unfinished in it.

**A version** names one commit for each repository, and has one ID. The workflow and the database only know that one.

- It's a commit in a small repository of the project, `versions.git`. Its tree has a link for each repository, with the
  commit. The same commits after the same versions always give the same ID.
- The content of a version has an ID too. It's the same for the same files in all repositories, whatever their commits.
  What passed check or the suite counts for that ID, so changed gates never count as passed.
- One version contains another when that is so in each repository.
- An ID that `versions.git` doesn't have is a commit of the project's first repository. So everything from before a
  project had several stays valid. A project that needs only one repository, without gates in the settings, has no other
  IDs.
- With several repositories, the name of a file begins with that of its repository, such as `web/src/a.ts`. With one it
  doesn't, and a file of the gates is `../gates/check` then.

**The settings are a Git repository** on this machine. The swarm commits every change, also those you make by hand.

- After a commit it can be pushed to the remote you name for it. A failed push stops nothing. When the remote has other
  commits, nothing there is overwritten, and you're told how to bring both together.
- Each project has a copy of its own part, `gates/`. The files in it are at the top there, so they're directly in the
  epic's `gates/`. Its commits have nothing else of the settings. The copy fetched all of them, though, with those of
  other projects, so no container gets it. Git therefore doesn't work in `gates/` for an agent, and a reviewer is given
  the difference as text.

## 3. From the machine into the container

- Before an agent starts, its worktree is ready: the right branch is checked out, and what the last request left behind is
  removed, except the build cache.
- The worktrees stay on the machine's disk, and the folder with all of them is mounted into the container. Nothing is
  copied. A container's mounts can't change while it lives, and its agent works in one worktree after the other.
- An agent works in the repository's worktree when there is only one, and else in the folder with all of them. Its request
  names the repository of its task when there are several.
- Check and the whole suite run in the same place, or in the folder with everything in it when the project has scripts for
  them in its settings. Those are there as `gates`, beside the repositories, as the epic has them. So the gates that count
  are always those of the version that is tested: `just check` or `just verify` in each adopted repository, and then the
  script.
- They have the same path in the container as on the machine, and their files belong to the same user. So what is built
  in one of them can be used in the other.
- An agent can read the history of each repository, but the central copies are read-only for it. Otherwise it could leave a hook or
  a setting there that then runs on the machine.
- The `.git` file in a worktree, which points to the central copy, can be changed by an agent. That does no harm: the
  worktree manager never follows it, and always tells Git itself where the central copy is. It never takes Git settings or
  hooks from a worktree either. Before the next agent gets the worktree, the file is put right.
- An agent could also put a link to another folder, such as your home, in place of a worktree. So before the worktree
  manager does anything in a worktree, it makes sure that it's a folder and no link. If it isn't, nothing is touched where
  the link leads, and the run has failed. Other epics go on, and the swarm still starts.
- The package folders from the project's settings, such as Cargo's, are mounted at the machine's path too. With another
  path, everything would be built again.
- For a tool that only works at one path, such as Nix at `/nix`, the settings can give that path instead. The folder is
  still kept on the machine, and mounted there in the container. The swarm refuses a path that would hide its own files or
  something the container needs, such as `/usr` or `/tmp`.
- The CI agent's container gets CI's worktree and its package folders instead, and none of the others.

## 4. Branches

| Branch | Starts from | Goes into |
|---|---|---|
| epic, in every repository | the latest `main`, when the epic is started | `main` |
| task, only in its own repository | the epic's branch, when a coder takes the task | the epic's branch |

- `main` stands for the main branch of a repository, whatever its name. Each can have another one.
- With several repositories, `versions.git` says where an epic is. The new version is kept there first. Then the epic
  moves there, in one step, and its branch in each repository follows. After a crash, either none has moved, or the next
  start moves the rest.
- A pass of check or of the whole suite counts for the content of a version: all repositories and the gates together. When
  any of them changes, it has to pass again.
- The branch of a task is only in the repository that the task works in. The others are as the epic has them.
- Stories have no branch.
- A task has its own branch, so the unfinished work of a blocked task is kept there while the next task is built.
- Branches are named after their ticket, with a prefix from the settings. The swarm only touches branches it made.
- On GitHub there is only the epic's branch, once check and the whole suite have passed on it. A task's own branch is
  never pushed.
- With `where: project` for `verify`, the whole suite runs in the project's CI instead ([scheduling](scheduling.md),
  section 3). So the epic is pushed once check has passed. A task that requires CI is pushed too, together with the latest
  `main`, to a branch that is only for its draft: the prefix, then `ci-` and the task's number. That branch is deleted when
  the draft isn't needed any more.
- A push or a removal there names the commit that the branch has to be at. GitHub compares that in the same moment, so a
  commit of somebody else is never overwritten or removed. If there is one, the epic isn't pushed and you're asked.

## 5. Handing in work

- When a coder hands in its work, check runs on the worktree first. Only when it passes, the worktree manager commits
  exactly what was checked to the task's branch. The agent writes the commit message.
- All commits are in your name, as author and as committer: that of `author` in the project's settings, or else what Git
  knows on this machine. They are never signed, since nobody is there to type a passphrase.
- Which ticket a commit is for, who made it, what CI fixed in it and whether it's unfinished is kept in the database,
  before any branch has the commit. So it's still known after a crash. Only an adopted repository also has the ticket in
  the message. Any other one shows nothing of the swarm.
- A repository is adopted from the commit that has a `swarm.yaml` at its top. Nothing else says so, so an epic that was
  under way keeps the gates of its version until `main` is brought into it.
- Only an adopted repository can have protected files. When the settings name one in another repository, the project
  doesn't start, and `check` says it too. A project from before there were imports is the exception.
- Work is only accepted from the agent that currently has the worktree.
- A task works in one repository. When files of another one have changed too, the hand-in is refused, and names them.
- A change to a protected file is refused unless it comes from the product manager. So are a Git repository inside the
  project, unless Git ignores it, conflict marks, and a hand-in without any change.
- When a coder's run ends without a hand-in, what it changed is committed to the task's branch too, and known as
  unfinished. The next coder goes on from there. What a reviewer changed is thrown away, and so is what a coder changed
  in another repository than the task's.
- If the epic's branch has moved since, it comes into the task's branch before a coder starts. A conflict is left in the
  files for that coder.

**Adopting a repository.** You ask for it in `#help`, or ask the product manager. Plain code then writes an epic with a
fixed text, which is ready at once because you asked. Every other step is as for any epic, and other epics don't wait for
it. When one for that repository is still open, you get that one.

- Its first task adds `just check`, `just verify` and `swarm.yaml` to the repository, all in one commit. Until the second
  one is merged, both the repository's own gates and the script in `gates/` run.
- Its second task takes out of `gates/` what was there for this repository. What is there for others stays.
- When `swarm.yaml` is taken out of `main` again, nothing says any more how the repository is checked. So the whole project
  is imported again, as after a repository was added. The central copy remembers in `refs/was-adopted` that it was adopted,
  so this is also noticed at a start, and happens once.

## 6. Merging a task

- Plain code does this, without an agent.
- The task is merged, check runs on the result, and only then does the epic's branch move. If something fails, the epic's
  branch stays as it was.
- That check runs in the container of an idle coder, in the epic's worktree, without an agent and without any sign-in.
  When no coder is idle, one more container starts for it. It isn't run again when it has passed on the same content
  before, which is so whenever the epic's branch hasn't moved since the hand-in.
- After a conflict or a failed check, the task goes back to a coder with what was said. So it does when files changed
  while check ran, since what would be merged isn't what passed. When the merge couldn't be tried at all, for example
  because Docker isn't running, it's tried again as it is.
- Each task becomes one commit on the epic's branch in its repository. The epic's new version differs only in that.

## 7. Bringing in `main`

- When an epic starts, its branch is made from the latest `main`. As long as nothing is built, it moves along with `main`,
  with the product manager's changes to protected files on top. If those don't fit on a newer `main`, the branch stays on
  the older one. The product manager is told which files don't fit before it starts the epic, and solves that conflict
  when `main` is brought in.
- When all tasks are done, plain code brings in the latest `main`, and again in CI if `main` has moved. The epic's commits
  are replayed on it, still one for each task. The branch only moves when all of them fit.
- That goes for all repositories together: when it doesn't fit in one, the epic stays as it was in all. The files with
  the conflict say which one it is, and a task there solves it. Then the rest comes in.
- Check runs on the result before the reviews. If it fails, the branch has the new `main` all the same, so that the next
  coder has the code that fails.
- In CI, the epic then becomes one commit on the latest `main`, before the whole suite runs. With several repositories,
  that is one in each that it changes, and the others are as in `main`. Its message has the epic's title
  and a line for each task. What the CI agent fixes goes into that commit too, and is listed in its message. The commits
  before that are kept beside the branches until the epic is over.
- When files of the project change while the suite runs on an epic, the suite has failed, also when every test passed. The CI
  agent is told which files they are, and finds out why. What the suite writes on purpose, it hands in like any other small
  fix, and the suite runs again on that. A test that changes a file by accident is a problem for a coder.
- A task that asks for CI has no CI agent. So when the suite passes on it and only changes files, the task has passed, and
  what the suite changed is left out. The epic's own suite still runs before anything gets into `main`, also on the same
  content.
- A conflict is never resolved on the side. The branch stays as it was, and the conflict becomes work:
  - The product manager solves protected files first, since nobody else may change them. Its solution is kept beside the
    branches. If nothing else is in conflict, `main` comes in with it.
  - A coder gets the rest as a task. It starts with `main` merged into the task's branch, the product manager's solution in
    place, and the other conflicts in the files. When the task is merged, `main` is part of the epic's branch.
  - What came from `main` or from the epic isn't the coder's change, so a protected file with that content isn't refused.
    A file that the product manager has solved is only accepted as it is in the solution.
- From then on, a newer `main` is merged into the epic instead, since replaying would bring the same conflict up again. That
  ends when the epic becomes one commit in CI: it has the solved content, so it can be replayed on a newer `main`.
- If the swarm can't make the branch or bring in `main`, for example because the disk is full, it tries again. After 3
  tries somebody is asked.

## 8. Merging an epic

- Plain code does this, without an agent.
- Exactly what passed CI is merged, and only if `main` is still the one it was tested with. Otherwise the epic goes back to
  CI, and a commit you made meanwhile stays.
- An epic is one commit in `main`: exactly the one that passed, right on top of the `main` it was tested with. With the
  setting `merge: commit`, `main` gets a merge commit on top of that. Its parents are the old `main` and the commit that
  passed, and its content is that of the commit that passed.
- The remote gets it as a push of `main` that names the commit it was tested with (`--force-with-lease`). The remote compares
  that in the same moment, so a commit that came meanwhile stays, and the epic goes back to CI. When the remote refuses the
  push for another reason, such as a protected branch, you're told what it said, and the swarm tries it again by itself.
- On GitHub, GitHub itself merges the pull request, and `main` gets a commit with another ID. With `merge: rebase`, it
  rebases the one commit, or squashes it where only that is allowed. With `merge: commit`, it makes the merge commit.
- The swarm only asks for that while `main` is the one that the epic was tested with. If `main` moves in that moment
  and GitHub still merges, the swarm compares the content. When it isn't exactly what was tested, you're told.
- When the answer to a merge is lost, the swarm first asks what became of it. Until it knows, also over a restart, the
  epic can't be cancelled and isn't merged again.
- Nothing interrupts a merge that has begun. If the swarm is killed before it has saved the merge, the next start fetches
  `main` and looks whether it has the epic, also when the epic was being cancelled.
- Git removes a commit after a while when no branch has it. So what `main` becomes, the versions of `main` that didn't fit
  and the product manager's changes are kept beside the branches until the epic is over.
- Afterwards, everything of the epic is removed in all repositories: its branch and those of its tasks, its versions,
  the product manager's solutions, and the commits kept for the reviewers and for later. Its worktree is free. The same
  happens when an epic or a task is cancelled.
- On GitHub, the pull request of a cancelled epic is closed and the epic's branch is removed. If it has commits of
  somebody else, the branch stays there.

## 9. Access

- Outside of GitHub, your machine's own SSH access is used, and the swarm keeps no sign-in. The merge request of an epic is
  kept by a stand-in on the machine ([connectors](connectors.md)).
- What is on GitHub needs a sign-in, which is kept with the swarm's other ones ([data](data.md), section 9). Only the
  merge request connector and the worktree manager use it, and no container gets it.
- An app belongs to one owner of repositories, so there can be one for each. Your own account covers everything that it can
  reach. What you signed in with last counts.
- The token of an app is for one repository only and lasts an hour. It's renewed 5 minutes before its end.
- Git gets a token only when it reaches the remote repository, and only for GitHub's own address, since files of the
  project can name other servers. It's in the environment of that one Git, where a credential helper reads it, never in an
  address, a command line or a log.
- When the service refuses a token during a push or a fetch, Git runs once more with a new one.
