# Step 5: the website

**Goal:** you see everything the swarm knows about all your projects, live, and talk to the team in the browser.

**Builds on:** steps 4, 4b, 6 and 6b, and what `web/` has already: the first components, Storybook and the review page.

## What to build

- **The connection:** served by the swarm on your machine only, loaded once, then kept up to date by the swarm, and caught
  up after a lost connection.
- **The pages:** Activity, board with ticket, channels with threads, employee, workflow, run and settings.
- **Projects:** the sidebar lists them under "Projects", as in Slack, and you add one with (+) and follow its import. The
  website opens without any project, with `#help` as the only place to chat.
- **Settings** of the swarm and of each project, with a page for provider accounts, where you add providers and manage the
  ones you have, and one for the archived projects.
- **Drawing the workflow** from the running definition, with a ticket's way through it.
- **Writing messages** in channels, threads and on tickets, with formatting, suggestions for `@`, and links to tickets.
- **The installation**, with the finished website in it.
- **Removing `swarmcafe tickets`**, since the board and the ticket's page show all that it shows.
- **Removing `swarmcafe projects`**, since you add, archive and delete your projects on the website. What its commands do is
  behind functions that the website uses too (`src/swarm_cafe/projects/commands.py`).
- **Removing the commands of `swarmcafe chat`**, which only stood in for the website. `swarmcafe tell` is gone since step 4.

The layout is the prototype's (`web/ui` on `prototype/spike/prototype`), in its dark theme only. The code is new, and
reviewed like all other code. Every page and component gets its stories, and you review their pictures.

## Not in this step

Moving or changing tickets on the board: you ask the product manager for that. The page about speed is step 7, and the list of
reviews step 5b.

## Documents

- `docs/architecture/website.md`, `workflow.md` (section 8)
- Rules: T1.1 (R1.1-2, `configure`, goes), T1.2, T3.5, T3.6, T9.3, T9.5, T10.1, T10.2, T10.3, T10.4, T10.5, T10.6, T10.7,
  T10.8, T10.9, T10.10, T10.12

## Done when

- `verify` opens every page in a real browser, with a swarm that has data in it.
- A whole scripted epic can be followed on the board, in the ticket and in the workflow without reloading.
- After an installation from scratch, the website is there and opens without a project. A project and a provider account can
  be added on it.
- What an employee writes can't run anything in the browser, and other websites can't send requests to it.

## To settle in the design

- Which screens of the prototype change, because roles, states and pages are different now. You see drafts first.
