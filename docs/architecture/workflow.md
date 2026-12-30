# Workflow

*Draft. How the workflow works, and the ground rules for defining it. The states and transitions themselves are in
[the ticket workflow](../implementation/workflow.md), which follows this document.*

## 1. The idea

The workflow is three state machines: one for epics, one for stories and one for tasks. Every ticket is in exactly one
state of its machine. The machines are the only thing that moves tickets.

- **A state is where work happens.** It says who works there, and what that work leaves behind: a commit, a review, a
  question, a CI result.
- **A transition only decides.** It looks at what is there and says whether it applies. It does no work itself.

## 2. Choosing a transition

When something new happens to a ticket, its machine asks every transition that leaves the current state whether it
applies.

- **One applies:** it's taken, the new state is saved, and the machine asks again from there.
- **None applies:** the ticket stays, and the machine asks again when something new happens.
- **Several apply:** the one with the highest priority is taken. If no priority decides, that's a clash: the ticket is
  Blocked, and the dev lead is told which transitions clashed.

A clash should practically never happen. It points to a weakness in the workflow, and is recorded as a bug in it. It
can't be ruled out entirely, because nothing guarantees that only one transition applies.

When the dev lead has answered, the ticket starts the state it was in again, with a new visit. What was handed in before
no longer counts, so the same clash can't come right back.

A transition only counts what was done since the ticket came into its state. An old review or an old commit never moves a
ticket again. Coming back from Blocked after a question continues where the ticket was, so nothing done before is lost.

Something new is: work has finished or failed, a message has arrived, a related ticket has moved, or the swarm has
started.

Blocked remembers which state the ticket came from, so one transition can lead back to any of them. Three do:

- `answered` continues the same visit after a question. After a clash, or when the QA lead's findings went to the dev lead,
  it starts a new one.
- `drop-wanted` and `reopen-wanted` start the state again with a new visit. They come after somebody else has changed the
  branch or the merge request of an epic or a task, and you've said what should happen.

## 3. Types of transitions

Each type is a plugin that answers one question: does this transition apply?

| Type | How it answers |
|---|---|
| fixed | Yes, as soon as the state's work is finished. It has to be the only way out of its state, apart from the shared ones and what somebody else did. |
| code | A function reads what is saved about the ticket and answers yes or no. |
| llm | A model reads the transition's definition and what is saved about the ticket, and answers yes or no. |

- The shared transitions are `cancel`, `ask`, `clash` and `answered`. What somebody else did to a branch or a merge request
  is `merged-by-hand` and `interfered`. These two aren't shared, but they can come while the state's work goes on, and
  before every other transition.
- An LLM transition can have conditions in code. The model is only asked when they hold.
- All LLM transitions that are possible at that moment are asked in one model call, with a yes or no for each.
- The answers are saved before the machine uses them. One that comes when the ticket has moved on, or when what was asked
  about has changed, is kept and never used.
- While an LLM transition waits for its answer, no transition with a lower priority is taken. So CI can't pass an epic
  while it's still open whether somebody asked for a change. One with a higher priority doesn't wait.
- A model never names the next state, and it never moves a ticket.

## 4. Defining the workflow

The whole workflow is defined in one document, [the ticket workflow](../implementation/workflow.md). Every state and
every transition is
defined there, and nothing moves a ticket that isn't.

- **A state** says who works there, what they do, and what the work leaves behind.
- **A transition** has a name, from where to where, its type, and when it applies.
- **An assumption** says what is always true in a state, and has a name.
- **An LLM transition** also says when it doesn't apply, with an example of each. This definition is what the model
  reads.
- **A priority** is defined only between transitions of a state that can really apply at the same time, with the reason.
  Where the conditions can be made to exclude each other, that comes first.
- Transitions that decide the same way can share one definition.

## 5. Saving and restarting

- Tickets, their states, the state a blocked ticket came from, and everything the transitions look at are saved in
  SQLite.
- What somebody hands in is saved first, in a transaction of its own.
- Taking a transition is one step, and one step is one transaction: the core loads what is saved, asks the transitions, and
  saves the new state of every ticket that moves, its line in the history and everything that has to be sent. All of it is
  saved, or nothing.
- After a step, every open ticket that may move now is asked again, until nothing moves any more. The order is always the
  same, so the same work gives the same history, even with a crash in between.
- After a restart, every machine is restored from its saved state and asks its transitions again.
- Work that was interrupted starts again. So all work has to be safe to repeat: merging a branch that's already merged
  changes nothing.

## 6. No gaps

`check` fails when one of these is missing.

Without running a machine:

- Every state can be reached, and can reach the end.
- Every state and every transition has a complete definition in the ticket workflow.
- A fixed transition is the only way out of its state, apart from the shared ones and what somebody else did.
- An LLM transition has a priority against every transition that can apply at the same time.
- Every transition has a test that names it.
- The ticket workflow and the machines in the code match exactly, in both directions.
- What a model gets to read about a transition is, word for word, its definition in the ticket workflow.

While the tests run:

- Every transition was taken, and was also seen not to apply.
- Every transition that isn't possible in a state was refused there.
- For every state, no combination of facts makes two code transitions apply without a priority between them.
- Every state was entered a second time, and nothing from the first visit moved the ticket.
- Every state was saved and restored, and a blocked ticket still found its way back.
- Every kind of work was interrupted and repeated.

The tests write down which transitions were asked, taken and refused, and `check` looks for gaps when they have ended.
One transition is never taken: `cancel` of a task in Release, since a merge that is running is finished first. The tests show
that it doesn't apply there.

LLM transitions run with scripted answers in `check` and `verify`. Only `e2e-tests` ask real models, with the examples from
the transition's definition (see [Testing](testing.md)).

## 7. Assumptions

A test shows that one path works. What people and agents assume has to hold on every path, so a model checker tries them
all.

- Every state in the ticket workflow lists what is always true there. Each of these assumptions has a name.
- The workflow is also written as a model in TLA+, [workflow.tla](../implementation/workflow.tla), with the same names for
  transitions and assumptions. TLC, its checker, goes through every order in which things can happen to an epic with a few
  stories and tasks. One of them changes two repositories, and has something to wait for and something to change between their
  merges. A second model, [epics.tla](../implementation/epics.tla), does the same for several epics on their way into the `main`
  of two repositories.
- What the model can't see, such as commits or agents, is marked "(code)" and checked by tests instead.
- The code is compared with the model step by step. For every state of a small epic, the database is put into that state,
  and the core has to take every step that the model allows there, with the same result, and no other. An epic with several
  repositories isn't compared like that. The recorded histories below cover it.
- Whole epics, played by scripted agents, record their steps, and TLC replays them. That finds what the comparison can't:
  something left over from earlier that changes a later step.
- When an assumption can be broken, TLC shows the shortest way there. Then the workflow changes or the assumption does,
  never only the model.

`check` fails when:

- the names in the ticket workflow, the model and the code differ
- an assumption marked "(code)" has no test that names it

`check --full` and `verify` also fail when:

- an assumption can be broken
- an assumption can't fail: for each one, a deliberately broken workflow has to be caught
- a history recorded by the tests isn't possible in the model
- a step of the code differs from the model, in any state the model can reach

The model assumes that each transition decides correctly. That is what the tests in section 6 are for.

## 8. On the website

The website draws each machine from its definition, marks where a ticket is and which way it came, and explains
a state and its transitions when you select it. The explanations are in `src/swarm_cafe/workflow/meanings.toml`, one for each state and
transition. `check` fails when one is missing, or says something else than the [ticket workflow](../implementation/workflow.md).

## 9. What it's built with

- **python-statemachine** for the machines. Events that aren't possible are switched to raise an error, which isn't its
  default.
- **TLA+ and TLC** for the assumptions. TLC needs Java, but only for `check --full` and `verify`.
- **SQLite** in the process that already runs.
- **Our own drawing** for the website, with the places of the states given by hand. A library with an automatic layout moves everything
  when one state is added.
