# Step 5b: when a human has to look

**Goal:** changes that a person should see wait for you, and everything else goes through without you.

**Builds on:** steps 3 to 5, and the review page, which is in `web/src/review/` already.

## Decided already

- An epic with changed screens waits for your review.
- An agent of its own, the "Human Review Escalator", decides whether changes have to be reviewed by a human, and is
  responsible for holding up the work until that has happened.

## What to build

- **The new role**, with its instructions and commands. It looks at what an epic changes and decides whether you have to
  see it, what exactly, and why.
- **Waiting for you:** the epic doesn't go on until you're done. Other epics aren't held up.
- **The link:** a comment on the epic, such as "4 screens changed, 1 of them unexpected", and an item in Activity
  that waits for you until you've answered. What waits for you is worked out from what is saved, in `core/waiting.py`.
- **Reviews on the website:** a list of all open and finished ones, with their rounds. The page for one review exists and
  stays as it is. It gets and saves everything through its `ReviewSource` (`web/src/review/api.ts`), so only what is behind that
  moves: from the small server in `reviews/` to the website's own (`src/swarm_cafe/website/`). What that sends and takes is described
  in `data.py` there. The page gets an address like all others, and a link from the ticket.
- **The answers** move too, from files in `docs/reviews/screens/` to the swarm's database.
- **Your answer:** Done without comments lets the epic go on. Comments become findings, and the epic goes back to In
  Progress.
- **In the drawing of the workflow:** each new state and transition needs its explanation in `workflow/meanings.toml`, and each new state
  its place in `web/src/workflow/places.ts`.
- **For every website project**, not only swarm.cafe: the settings say how its pictures are made and where they are.

## Not in this step

Apps.

## Documents

- `docs/implementation/workflow.md` with its models, `docs/architecture/agents.md`, `website.md`, `chat.md`
- Rules: T2.1, T4.4, T7.4, T10.2, T10.3. The new role and the waiting are not in the rules yet.

## Done when

- An epic with changed screens waits, and one without goes through without you.
- A review with a comment leads to a fix and a second round that shows only what changed since.
- The models prove that an epic waiting for your review holds up nobody and is never merged without it.
- `e2e-tests` cover what the role decides, with examples of what you have to see and what you don't.

## To settle in the design

- What else needs a human, besides changed screens. Candidates: deleting data, costs, security, and texts for customers.
- Where in the workflow it decides. Before CI, a comment costs less time. In Release, it can use the approval that is
  already there.
- Whether a project can turn it off.
