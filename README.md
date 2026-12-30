# swarm.cafe

A small team of AI employees for each of your projects. You talk to them in a chat, and see their work on a board. They
plan it, build it, review it, test it and merge it.

## Installing it

You need [Docker](https://docs.docker.com/get-started/get-docker/), Git and [uv](https://docs.astral.sh/uv/). To
sign in with your own GitHub account you also need its command, [`gh`](https://cli.github.com).

```sh
uv tool install https://github.com/swarm-cafe/swarm.cafe/releases/latest/download/swarm_cafe-0.0.0-py3-none-any.whl
```

This is the package of the [latest release](https://github.com/swarm-cafe/swarm.cafe/releases/latest). The website is in
it, so you don't need Node. For a newer release, stop the swarm and run the same command with `--reinstall`.

## Opening the website

```sh
swarmcafe serve
```

This starts the swarm and prints the address of its website, which is <http://localhost:4747> unless you change the
port. Sign in to a provider there, under Settings, Accounts, and add your first project. Ctrl-C stops the swarm, and the
next start goes on from there.

The website is only on the machine that the swarm runs on. When you're connected over SSH, `swarmcafe serve` also prints
the command that lets you open it from your own machine.

## Working on swarm.cafe itself

In a checkout, `just build` builds the website and the package. Then `uv run swarmcafe serve` starts the swarm from
there. What it promises is in [the design](docs/design/README.md), and how it's built in
[the architecture](docs/architecture/overview.md).
