# Questions: feature/step-5-website run 1

*The questions of this run that the docs did not settle, each with the answer the AI picked and an independent agent's;
`/pose-questions` takes them to the owner, and the file stays on the branch as the record of what the AI did on its own and why.*

### Q1 Opening the website through an SSH tunnel
**Where.** design, harden, `docs/superpowers/specs/2026-12-30-step-5-website-design.md` (section 4)
**Question.** When the swarm runs on a machine you reach over SSH, may you open its website in the browser of your own machine through an SSH tunnel, with `swarmcafe serve` printing the command for it?
**Options.** (1) The website still listens only on the swarm's machine, a tunnel of your own is allowed, `serve` prints its command over SSH, and R10.8-3 says so: you can use the website from your laptop (2) The same, but R10.8-3 stays as it is, so its words say otherwise (3) No tunnel is mentioned and `serve` prints only the local address: the website is meant for a browser on the swarm's machine
**Picked.** (1): `login` already shows such a command over SSH, and since `decision 74` the swarm is configured on the website, so you have to reach it. Nothing is opened to the network, so what R10.8-3 protects stays.
**Subagent.** (1), agree.
**Acted on.** yes
**Status.** decision 79

### Q2 When a message that tags you no longer waits for you
**Where.** design, harden, `docs/superpowers/specs/2026-12-30-step-5-website-design.md` (section 6, Activity)
**Question.** In Activity, when does a message of an employee that tags you, and isn't about a ticket's open question, stop being marked as waiting for your answer?
**Options.** (1) Once you've written in its thread or reacted to the message: a thumbs-up clears the mark (2) Only once you've written in its thread: the mark stays after a reaction, until you write something (3) Once you've opened it: the mark goes with reading (4) Such a message is never marked, only tickets and other questions are
**Picked.** (1): many messages that tag you only inform you, and a thumbs-up is how people answer those. With (2) you'd have to write a message to each of them, or the marks pile up. (3) contradicts `decision 73`.
**Subagent.** (2), disagree.
**Acted on.** yes
**Status.** decision 78
