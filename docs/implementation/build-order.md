# Build order

*Draft. The order in which swarm.cafe is built. After each step something works that can be tried, or that tests prove.*

| Step | What is built | What works afterwards | Described in |
|---|---|---|---|
| 1 | the database, the state machines, and the comparison with the model | scripted epics run to Done and survive crashes | [Data](../architecture/data.md), [Workflow](../architecture/workflow.md), [The ticket workflow](workflow.md) |
| 2 | the worktree manager, containers, starting agents, their commands, and gates with slots | a real agent builds one task | [Repository](../architecture/repository.md), [Agents](../architecture/agents.md) |
| 3 | the scheduler, all roles but the engineering manager, and CI and Release with a local stand-in for GitHub | a wish on the command line becomes an epic that is built, tested on your machine and merged into the `main` of your project's folder | [Scheduling](../architecture/scheduling.md), [Repository](../architecture/repository.md) |
| 4 | first part: the built-in chat and the wake-up calls, with scripted employees | messages are written and found, and wake up the right employees | [Chat](../architecture/chat.md) |
| 4 | second part: the team in the chat, and the comments on tickets | you talk to the product manager, and it becomes an epic | [Chat](../architecture/chat.md) |
| 4b | proved migrations of the database | the schema can change without losing or damaging your data | [Data](../architecture/data.md) |
| 5 | the website | you see and follow everything there | [Website](../architecture/website.md) |
| 5b | the role that decides whether a human has to look, and reviews in the workflow | changed screens wait for you, everything else goes through | [Website](../architecture/website.md) |
| 6 | the GitHub connector, projects that are on GitHub, and the whole suite in a project's own CI | the swarm merges into a real `main` on GitHub | [Connectors](../architecture/connectors.md) |
| 6b | several projects in one swarm, each with one or several repositories on a remote, and `#help` | you add a project while the swarm runs, and epics of several projects are merged at the same time | [Data](../architecture/data.md), [Repository](../architecture/repository.md), [Connectors](../architecture/connectors.md) |
| 7 | the engineering manager, time limits and measuring | improvements are proposed, and stuck work gets moving | [Scheduling](../architecture/scheduling.md) |
| 8 | connectors for an external chat, a board, notifiers and a source | it works with the tools of your company | [Connectors](../architecture/connectors.md) |

- Every step has a brief in `tasks/`, named after its number.
- The prototype is in the Git remote `prototype`, on the branch `spike/prototype`. It's only a reference, above all for the
  website's layout and its dark theme.
- Every step brings its tests, as described in [Testing](../architecture/testing.md). From step 2 on, that includes
  `e2e-tests`.
- From step 6 on, the swarm can build the rest of itself.

## This repository as a project

You add `https://github.com/swarm-cafe/swarm.cafe` with its branch `main` on the website, and then the swarm builds its own
next steps. An agent finds out how it's checked. These files say the same, and can take the place of what it finds. They are in the
folder `settings/swarm-cafe/` of a namespace.

In `project.yaml`, beside what is there after the import:

```yaml
repositories:
  - name: swarm-cafe
    address: https://github.com/swarm-cafe/swarm.cafe
    branch: main
protected: [docs/design/**]
```

`gates/check`:

```sh
set -e
cd swarm-cafe
just check
```

`gates/verify`:

```sh
set -e
cd swarm-cafe
just verify
```

`gates/gates.yaml`:

```yaml
tools:
  setup:
    - apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git git-lfs just libatomic1 nix-bin unzip xz-utils
    # the swarm's own copy of the files can't be written in a container, so what Git compares there goes elsewhere
    - git lfs install --system && git config --system lfs.storage /tmp/git-lfs
    - curl -fsSL https://nodejs.org/dist/v26.7.0/node-v26.7.0-linux-x64.tar.xz | tar -xJ -C /usr/local --strip-components=1
    - curl -fsSL https://astral.sh/uv/0.13.7/install.sh | UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
    - >-
      curl -fsSL -o /tmp/dart.zip
      https://storage.googleapis.com/dart-archive/channels/stable/release/3.12.2/sdk/dartsdk-linux-x64-release.zip
      && unzip -q /tmp/dart.zip -d /opt && rm /tmp/dart.zip && chmod -R a+rX /opt/dart-sdk
      && ln -s /opt/dart-sdk/bin/dart /usr/local/bin/dart
    # without this, Nix takes an empty /nix for a missing one, and puts everything into the home folder
    - mkdir -p /etc/nix && echo 'store = local' >> /etc/nix/nix.conf
  caches:
    UV_CACHE_DIR: uv
    UV_PYTHON_INSTALL_DIR: python
    npm_config_cache: npm
    PUB_CACHE: pub
    NIX_CACHE_HOME: nix-cache
    # Nix keeps what it downloads there and nowhere else, so this one is mounted at that path
    /nix: nix
```

- Node, uv, just and Dart are for `check`, and Nix is for the browser that draws the pictures. The first
  check downloads it into a package folder, which takes about a minute, and it stays there for all containers. The CI agent
  has package folders of its own, so its first check downloads it once more.
- The whole suite runs on the machine itself, so that needs what [Testing](../architecture/testing.md) names. It brings
  `dvc.lock` up to date, so its first run on an epic changes a file and counts as failed. The CI agent runs it once more and
  hands in the new `dvc.lock` as a small fix. The run after that changes nothing, and passes.
- For a task that asks for CI, a run that only changes `dvc.lock` has passed. The change is left out, and the file comes with
  the epic's own run.
- When an epic and a newer `main` have both changed `dvc.lock`, that is a conflict like any other. A coder takes either side,
  and the suite brings the file up to date in CI.
- An epic that changes pictures can't be finished yet: `verify` fails until you have approved them, and the swarm only asks
  you for that from step 5b on.
