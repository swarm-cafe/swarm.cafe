# Testing

*Draft. How swarm.cafe itself is tested.*

## 1. What runs where

| Gate | What it runs | When |
|---|---|---|
| `check` | lint, types, links, unit tests, the state machines, whole epics played by scripted agents, the connectors' test suites, whether every change of the schema has its proved migration, what each page of the website gets from its server and what that refuses, the website's own checks and the pictures of its stories | all the time |
| `check --full` | everything in `check`, crashes of the main epic and of a conversation in the chat, the whole way from a wish in the chat to `main` once, TLC, and the comparison of the code with the model of a small epic | while you work on the code or the workflow |
| `verify` | everything in `check --full` but the comparison of the migrations with `main`, crashes of every other scripted epic, that whole way, killed after everything that it saves, the comparison with a larger epic, the website in a real browser, a whole review of changed screens, whether you approved every changed screen, every detour in whole epics, three epics at once with scripted agents in real containers, also when the swarm is killed | in CI, for every epic, and in swarm.cafe's own repository before a push and after each merge |
| `just prove-all-migrations` | the proofs of all migrations, and migrations of fuzzed and recorded databases | in CI, in the job `migrations`: for a pull request that touches a migration, and after each merge |
| `e2e-tests` | real models and real agents | only on demand |
| `github-tests` | the GitHub connector and small epics on the real GitHub | on demand, and before the push of a branch that changes the connector |

- `check` and `verify` never ask a model. All answers in them are scripted.
- That's enough for the workflow, because every transition is a yes or no in the end, whoever decides it. The tests go
  through both answers.
- `verify` needs Docker and the internet. `check` needs no Docker: there, a stand-in starts the agents and check as
  ordinary processes. The scripted project's whole suite runs on the machine, as it always does. `check` needs the
  internet only to download the website's packages and its browser once.
- Both need Node for the website, Nix for the browser that draws its pictures, and Git LFS for the pictures themselves.
- The website in a real browser: each test starts `swarmcafe serve` as a process of its own, with scripted agents, and uses
  it as you would. A page with an error in its console, or one that asks any other address for something, fails its test.
  The tests are in `web/whole/`, and what starts the swarm for them is in `tests/site/whole/`. What the pages showed when
  a test failed is in `.cache/website/whole/`.
- `just migration` and `just prove-all-migrations` need Java 21 or newer for CQL, and `make` with a C compiler to
  build E, which CQL uses, once. Both are in Git LFS, in `migrations/lfs/`. When one isn't there, `check` downloads it
  to be committed: the newest CQL, and the E that CQL can read.
- What `check --full` and `verify` add to `check` are the heavy parts. [Section 8](#8-heavy-parts-and-dvclock) says when
  they run.
- A gate leaves core 0 free for everything else on your machine. In CI it takes all cores. [Section 7](#7-staying-fast) says how
  it shares them out.
- `verify` proves and tries no migration. Whoever changes the schema runs `just migration`, which does both with the new one.
  `check` refuses a change without it, and the job `migrations` proves it again on the pull request.
- You never have to run `just prove-all-migrations` yourself, but you can. It makes no migration and changes no file.
- The connectors' test suites are written once for each kind of connector, and every connector of that kind passes the
  same one. The stand-in for merge requests does so in memory and with its file, and the GitHub connector with a fake
  GitHub, a web server on the same machine. It answers as the real one was seen to.

**`github-tests`** show that it does. They ask no model and take a few minutes. They are part of no gate and don't run in CI,
so no secret is kept there.

- They only ever use the repository `swarm-cafe/test-project`, and `swarm-cafe/test-project-2` for an epic over two
  repositories. While that one doesn't exist, this test is skipped and says so. The swarm signs in as an app from the file that
  `SWARM_GITHUB_APP` names, and once more with your own account. The colleague is always your own account, from `gh`.
- The connector passes the suite of all connectors there. Four small epics with scripted agents get into `main`: one by
  itself, one after an approval, one after a requested change, and one after a failed job has run again.
- Every run has branches of its own, also in place of `main`. At the end, also after a failure, its pull requests are
  closed, its branches are gone and the rules of the repository are as they were. After a run that was killed, the
  next one in the same checkout does that first.
- Only one run at a time may go on. On the same machine, a second one is refused before it begins. Nothing prevents one on
  another machine, so don't start any there meanwhile.
- When the real GitHub answers differently, the fake one is corrected first, so that `check` finds the mistake too.

## 2. When `e2e-tests` run

- An epic that changes how models or agents work has to pass them in CI: how agents are started, their instructions and
  commands, the definitions of LLM transitions, or the wake-up calls.
- Whether an epic does that is decided by code, from a list of the files where these things are.
- Otherwise they only run when somebody starts them, with `just e2e-tests`.
- They take their sign-in from `CLAUDE_CODE_OAUTH_TOKEN` when it's set, as in CI. Otherwise they use the one that Claude
  Code has on this machine, so you don't have to do anything. They only read it, anew for each test, and never save or
  renew it. Without one, or when it would end sooner than a test usually takes, that test fails before it begins and
  says so.
- They always use Sonnet with medium effort at most, and lower effort where that's enough. The models in the swarm's
  settings don't matter for them.

They test:

- every LLM transition, with the examples from its definition
- the wake-up calls, with other messages than the examples in [Chat](chat.md#3-first-step-who-has-to-wake-up): at least
  one for each of them, and some calls with several threads at once
- the chat, with real employees: whoever always has to answer does, one that has nothing to say stays silent, a wish in
  `#product` becomes an epic, and a comment on a story changes it. The product manager only asks you about the product,
  and a coder asks the dev lead about the implementation
- every role, with a real agent that has to use its commands and hand in a complete result. All others are scripted. The
  QA lead gets a test that can't fail and has to find it, and the CI agent has to tell a minor error from a real problem
- one task, built by a real coder up to the merge into its epic's branch. When the coder asks something, the test fails
- one small epic with two stories, built by real agents from your wish in the chat to `main`. You only say yes to it
- the import of small projects: with Node, with Python, with Rust and a release workflow, without tests, and with a test that
  fails. What the agent hands in has to run, and the requirements have to name how the project is released
- a coder that is halted in the middle and goes on with the same session in another container

When a model decides wrongly in real use, that case becomes a new example.

`just try-task <repository> <task-file>` has a real coder build a task of yours in the same way. It serves a copy of
the repository to this machine, made anew each time. So the repository itself stays as it is, and at the end you get the command
that fetches the result.

## 3. Scripted agents

- A scripted agent plays any role, through the same command-line tool as a real one. So whole epics run in seconds,
  including findings, questions and failures.
- Tests can move the time forward, so nothing waits for a time limit or a usage limit.

## 4. Crashes

- The swarm is killed after every single step of an epic and started again. The epic has to end the same way, with
  nothing lost and nothing sent twice.
- It's really killed, after everything it saves. A crash while it recovers from the last one is tested too.
- `check --full` does this for the main epic, which goes through every state but Blocked and Cancelled. `verify` does it
  for every detour as well: findings, questions, failures, cancelling and clashes.
- The running swarm is killed too, with its agents, its Git and its CI: after everything it saves and everything it does
  outside its database. `verify` does so in every detour. `check` only does it at a few points, to stay fast.
- One way has all that is said on it too: a comment on a story, questions to you, one that you pass on, and a coder that
  answers while all coders are busy. Each message has to be there once and be handled once, however often it was killed.
- The swarm is killed after everything it saves while a project is added, gets another repository, is archived, taken back or
  deleted, and while an import ends.
- A conversation is also killed on its own, without tickets, and once more while it recovers.
- After a stop, and after a kill and a restart, nothing that CI started is left on the machine. `verify` tests that with
  a server that was started in the background.

## 5. Isolation

- From inside a container, tests try to reach your files, Git's own files in the central copy, Docker, who holds a slot,
  and the commands of other roles. Every attempt has to fail.
- An agent may change the `.git` file of a worktree, or put a link in its place. Tests show that this leads the swarm
  nowhere.
- Nothing of a run is left in its container for the next one: no process, no file and no sign-in. Tests leave all of
  these behind and look for them afterwards.
- Only the CI agent works on the machine. Every other role tries its commands, its worktree and its package folders, and
  gets to none of them.

## 6. Rules and assumptions

- Every rule in `docs/design` has a test that names it, or is on [a list](../../checks/untested.toml) with the reason
  why it has none and the step of the [build order](../implementation/build-order.md) that brings one. Otherwise `check`
  fails. It also fails when a rule on the list has a test by now.
- A rule that depends on what a role decides is named by its test in `e2e-tests`.
- Every assumption marked "(code)" has a test that names it, or is on the same list.
- For every constraint in the database, a test writes to the database directly and tries to break it. It has to be
  refused.
- Every assumption is either a constraint or on the list with the reason why the database can't check it.
  It has a step there when a later one will test it.
- Every check of the [workflow](workflow.md) in sections 6 and 7 has a test that breaks something and sees it fail.

## 7. Staying fast

- Proofs of migrations run when a migration is made and in CI's job `migrations`, not in `check` or `verify`. `check` only
  compares their hashes.
- The tests on fuzzed and recorded databases run in that job too. They use the same seeds each time. `just migration`
  tries new ones, and so does the full run on `main`. A failure names its seed, so it can be repeated.
- `check` leaves out the heavy parts, so it can run whenever you like. It says which of them are outdated.
- `verify` skips a heavy part while nothing it reads has changed.
- Tests that don't depend on each other run side by side.
- **The parts of a gate run in two lanes at the same time**, and each lane has as many cores as the gate may use:
  - **Tests:** the unit tests, the crashes, the detours and the tests with real containers.
  - **Computation:** TLC, the comparison and the replay. It runs at the lowest priority, so it only takes what the tests leave
    idle. Its number of cores also limits how much memory the searches take together.
- In each lane, the longest part that still fits starts first.
- **The short parts** start at once and count in no lane: types, lint, links, the look at the migrations, the approvals, and the
  website's own checks and pictures. They take about half a minute.
- **The number of workers follows the machine**, in CI too. From 8 cores on, two big parts of the tests share them. With fewer,
  each gets all of them, one part after the other. The tests with real containers mostly wait, so they have more workers than the
  cores they count as.
- All tests with real containers use one image, which is built before they start. Only tests about building an image, and the one
  with a Rust project, build their own.
- A test with the marker `long` starts before the others of its part, so that the rest doesn't have to wait for it in the end.

## 8. Heavy parts and dvc.lock

This is how swarm.cafe's own repository keeps its CI fast. The heavy parts are TLC, the deliberately broken workflows, the
comparison, the replay, the crashes and the detours in whole epics.

- When a heavy part passes on your machine, `dvc.lock` gets the hashes of all files it read. You commit that file.
- **A heavy part is outdated when a file that it reads has changed.** Of the project's own checks it only names the ones it uses,
  so a change of another check starts no search again. The scheduler of the gates is in no list, since the number of workers
  changes no result. A test follows the imports, so that no file is forgotten.
- **On a pull request**, the heavy parts don't run. CI compares `dvc.lock` with the files, and fails when a part is
  outdated. `just verify` brings all of them up to date.
- **The migrations are proved and tried on a pull request**, in the job `migrations`, when its branch adds, changes or removes a
  migration, or changes what runs, proves or tries them. The example counts as a migration too. Otherwise the job says that there is
  nothing to do, and passes at once. `dvc.lock` has no record of them, so a migration with a made-up proof can't be merged.
- **A change of the swarm's other code doesn't start these proofs and tests**, although the epics in the recorded databases go on
  with that code. If such a change stops an epic from going on there, only the full run after the merge finds it. Then there is no
  release.
- `just merge` opens the pull request of a pushed branch, and GitHub merges it when `check`, `verify` and `migrations` have
  passed. It may be behind `main`, but not in conflict with it. `just merge` ends when the branch is in `main`.
- **After the merge**, `release.yml` runs everything in full on `main`, whatever `dvc.lock` says, one run at a time. Of the
  waiting runs only the newest stays, and it covers all merges before it. A made-up record in `dvc.lock`, or two
  changes that don't fit together, are only found there, when they are already in `main`.
- That run also tries every migration on fuzzed databases with two new seeds. So it can find a mistake in a migration that is
  already in `main`. **Before its release**, a new branch replaces it with one under a new number, which starts from the same
  version. **After its release**, swarms may have used it, so the owner is asked. `check` refuses to change a migration in `main`,
  to use its number again, or to remove a released one.
- **When `check`, `verify` and `migrations` pass**, the tested commit gets a tag and a GitHub release,
  `vYYYY.MM.DD.BuildNumber`: the UTC date and the number of the run. Failed and replaced runs leave gaps in the numbers.
- **The release carries the package** that was built from that commit, with the finished website in it. So whoever installs it needs no
  Node.
- **When one fails**, there is no release, and merging goes on. The next green run releases everything since the last release.
- Repeating an old run whose commit is in a release creates nothing. Don't repeat one while another is waiting, since it
  takes the waiting one's place.
- When `dvc.lock` has a conflict, take either side and run `just verify`.
- `just ci-setup` puts the protection of `main` and the repository's security settings in place.

These limits only end a run that hangs. They are the same on your machine, on a pull request and on `main`, but `migrations` has
its limit only in CI:

| Gate | Limit |
|---|---|
| `check` | 30 minutes |
| `verify` | 120 minutes |
| `migrations` | 30 minutes |

A `check` is to be done within 5 minutes ([R12.4-2](../design/T12-keeping-work-flowing.md)). The limits are much longer because
two checks and a `verify` can run at the same time on your machine, and share the cores, and because GitHub's machines have
only a few.

## 9. Pictures of the website

- Every story has a picture in `web/pictures/`, in Git LFS. `check` draws all stories again and fails when one differs by
  even one pixel. `just pictures` updates them.
- The browser and the fonts come from one fixed version of nixpkgs, so every machine draws the same pictures.
- `verify` draws every story ten times, and fails when a single drawing differs. So a story whose look depends on the timing is
  found before it fails somewhere else.
- When a branch changes pictures, you review them with `/review-screens`. Your answers are committed with the branch, in
  `docs/reviews/screens/`.
- What the server sends to a page and takes from it is described once, in `src/swarm_cafe/website/data.py`. The types in
  `web/src/data.ts` are made from that with `python -m checks.data_types`, and `check` fails when the two differ. So no
  story can use data that the server can't send.
- `verify` fails while a changed picture has no approval or closed comment from you. An approval only holds for the two pictures
  you saw, so a new picture on the branch or on `main` needs a new one.
