# Step 7: the engineering manager

**Goal:** stuck work gets moving by itself, and you get proposals that make the team faster.

**Builds on:** steps 4 to 6.

## What to build

- **Measuring:** how long every state, run and gate took, and separately how long it waited.
- **Time limits** for each project, with the general ones as the start.
- **Noticing** by code: a limit is exceeded, times keep rising, a ticket isn't moving, or it keeps going back and forth.
- **The engineering manager**, started only when one of these needs judgement. It gets the right employee to act.
- **Proposals:** one thread for each problem, with the numbers, which you approve or deny. An approved one becomes an epic
  that is Ready at once. A proposal is also an item in Activity, which waits for you until you've answered.
- **The page about speed** on the website, with an address, its stories and pictures. What it shows is
  described in `src/swarm_cafe/website/data.py`, like that of every page.

## Not in this step

Starting epics, which the scheduler does since step 3.

## Documents

- `docs/architecture/scheduling.md` (sections 1 and 7), `website.md` (section 4)
- Rules: T2.1, T4.2, T10.11, T12.1, T12.3, T12.4, T12.5, T12.6

## Done when

- With scripted agents and time moved forward, a stuck ticket gets moving without you.
- A check that gets too slow leads to exactly one proposal, new numbers go into the same thread, and a denied one only
  comes back when the problem is clearly worse.
- An approved proposal is built like any other epic.
- While nothing needs judgement, no engineering manager runs.

## To settle in the design

- When exactly a ticket isn't moving, and when times keep rising.
