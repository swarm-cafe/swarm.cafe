## T1 Running a swarm

### T1.1 Commands

- [R1.1-1] `swarmcafe login` signs in to a provider, a chat, a board or another service, checks that it works, and
  remembers it. It does the whole sign-in itself, so you don't have to get or copy anything.
  (owner 2026-12-27)
- [R1.1-3] `swarmcafe check` says whether the settings and sign-ins are ready to use.
- [R1.1-4] `swarmcafe serve` starts the swarm.
- [R1.1-5] When a command refuses to do something, it says what's wrong and how to fix it.
- [R1.1-6] `swarmcafe remove` removes a namespace and everything in it. While its swarm is running, it refuses and says
  so.
  (owner 2026-12-26)

### T1.2 Starting

- [R1.2-1] Wrong settings and missing sign-ins are reported at the start, before any work begins.
- [R1.2-2] Once the swarm is ready, `serve` prints the website's address. When you're connected over SSH, it also prints
  the command that lets you open the website from your own machine (T10.8).
  (decided 2026-12-30)
- [R1.2-3] A start that fails leaves nothing running.
- [R1.2-4] A swarm runs once at a time. A second `serve` for it is refused and says where the first one is running.
- [R1.2-5] Changed settings apply from the next start. New projects and changed provider accounts are there at once.
  (owner 2026-12-27)
- [R1.2-6] Docker is required to start the swarm. Without it, `serve` refuses.
  (owner 2026-12-27)

### T1.3 Stopping

- [R1.3-1] Ctrl-C stops the swarm cleanly. A second Ctrl-C stops it at once.
- [R1.3-2] Stopping loses nothing. Interrupted work continues at the next start (T11.1).
