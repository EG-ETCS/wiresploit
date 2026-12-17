# Wiresploit: working with AI agents, and what changed in the Node

*Team manual. Branch: `feature/node/BR-MON-01-capture-pipeline`, November 2026.*

This manual covers two things:

1. What changed in the repo, so you know where things are now.
2. How to use AI coding agents and AI chats (Claude, ChatGPT, Copilot, Cursor, Codex, Gemini) with this repo, so every tool gets the same context and what one person's agent learns reaches the rest of us.

## Part 1. What changed

### In short

- **The old `node/agent/` folder is gone.** Its files were spread out: the shared agent rules went into `AGENTS.md` files, and the human docs moved into the MkDocs site.
- **The Node code is split by role:** Capture, the exporter and Actions.
- **One settings file per machine** (`node.conf`) replaces home-folder paths. The code runs from any folder on any machine.
- **A dev container** builds and tests the Node on any laptop and cross-compiles the Raspberry Pi binaries.
- **Scripts** for setup, tests, building, deploying to a Pi and the docs.
- **Three levels of tests:** unit, integration (no Pi needed) and Pi hardware.
- **A generated code reference** on the docs site, built from the comments in the code.

### Where things are now

| Before | Now |
|---|---|
| `node/agent/CLAUDE.md`, `CLAUDE_HANDOFF.md` | `AGENTS.md` (repo root, team-wide) and `node/AGENTS.md` (Node). Personal parts go in your own gitignored `AGENTS.local.md`. |
| `node/agent/README.md`, `REPORT.md`, `PROJECT_SUMMARY.md`, `MONITOR.md`, `CHEATSHEET.md`, `SPECS.md` | `docs/03_Documentation/Node/`: index, capture guide, monitor mode, cheatsheet, findings report, original spec, decisions log |
| `node/agent/WIRESPLOIT_CODING_RULES.md`, `DESIGN.md` | `docs/02_Engineering/01_Coding_Rules.md`, `02_Design_System.md` |
| `node/capture/web/` (Flask page) | `node/capture/tools/web_ui/`. It is a **local testing tool for the Pi only**; real capture commands will come from Core. |
| `node/capture/tools/sr2es.py` | `node/exporter/sr2es.py` |
| (none) | `node/actions/`: placeholder for the Node's Actions function |
| Paths like `~/build-pi5la/pi5la`, `~/captures` | `node.conf` in the Node folder (template: `node/node.conf.example`). Paths are relative to the folder. |
| `node/capture/tests/*.c` | `node/capture/tests/unit/` and `node/capture/tests/integration/` |
| Committed build output, `__pycache__`, `.DS_Store`, `.vscode/settings.json` | No longer tracked, and ignored by `.gitignore` |

**Note for anyone with a `.vscode/settings.json`:** the file is no longer tracked, so pulling this branch deletes your copy. Recreate it locally; git now ignores it.

### The new Node layout

```
node/
  AGENTS.md            agent context for the Node (read it before changing Node code)
  node.conf.example    every per-machine setting, with comments
  docker/              dev container image
  capture/             Capture: the pi5la C core
    src/ pio/ tests/unit/ tests/integration/
    tools/             ratesweep, bitprobe, fdebugtest, uart-listen, test_pi.sh
      web_ui/          local Pi testing page (not the product UI)
  exporter/            sr2es.py: decode captures, send to Elasticsearch
  lib/                 node_config.py: loads node.conf
  actions/             Actions (not started)
  scripts/             setup_host, test, build_pi, deploy_to_pi, setup_pi, docs
```

### Settings: node.conf

- Every setting that differs per machine is in one file, `node.conf`. That includes the Pi's binary path, the captures folder, the test page port, the Elasticsearch URL and credentials, and the Core address.
- Copy `node/node.conf.example` to `node/node.conf` on a laptop. On a Pi, `setup_pi.sh` writes it for you.
- `node.conf` is gitignored and kept at mode 600, because it can hold credentials. **Never commit it.**
- **Which value wins:** a command-line flag beats an environment variable, which beats `node.conf`, which beats the built-in default.

### Quick start

Run these from the repo root.

| Task | Command |
|---|---|
| Build the dev container (once) | `docker build -f node/docker/Dockerfile --build-arg USER_UID=<uid> --build-arg USER_GID=<gid> -t wiresploit-node-dev .` Replace `<uid>` and `<gid>` with your own numbers: `id -u` prints your uid and `id -g` your gid (often 1000 on Linux, 501 and 20 on a Mac). Or, in VS Code: "Reopen in Container" and choose the *node* configuration. |
| Open a shell in it | `docker run --rm -it -v "$PWD:/work" -w /work wiresploit-node-dev bash` |
| Run all tests | `node/scripts/test.sh all` (or `unit`, or `integration`) |
| Build the Pi binaries | `node/scripts/build_pi.sh` (inside the container) |
| Copy them to a Pi | `node/scripts/deploy_to_pi.sh`. It asks for the Pi's address, user and install folder the first time. Add `--dry-run` to preview. |
| Set up the Pi | On the Pi: `<install_dir>/scripts/setup_pi.sh`. It installs packages (asking before `sudo`) and asks for each setting in dialog boxes. |
| Test on real hardware | On the Pi: `<install_dir>/bin/test_pi.sh`. Loopback jumpers only; it shows the wiring and asks you to confirm it. |
| Preview the docs site | `docker run --rm -it -p 8000:8000 -v "$PWD:/work" -w /work wiresploit-node-dev node/scripts/docs.sh serve --watch node --dev-addr 0.0.0.0:8000`, then open `http://127.0.0.1:8000` |
| Laptop without Docker | `node/scripts/setup_host.sh` installs the tools into `.venv/`. Cross-compiling for the Pi still needs the container. |

**Apple Silicon Macs** run the container under emulation. It works, but it is slower.

### Tests

| Level | Runs on | What it checks |
|---|---|---|
| Unit (12) | Any laptop or the container | Each C module and the Python tools, on their own |
| Integration (4) | Any laptop or the container | Small saved sample captures (a UART "hello", two bursts, an idle line) go through the whole pipeline, from unpack and burst detection to decoding with `sr2es` |
| Pi hardware | A Raspberry Pi 5 with loopback jumpers | Channel map, 10 MSa/s with zero stalls, the stall flag, UART loopback; PASS/FAIL for each |

**Rule:** unit and integration tests must pass before a task branch is merged. Full guide: `docs/02_Engineering/04_Testing.md`.

### Code reference

- The docs site has a new section, **Node › Reference**, generated from the comments in the code:
  - C headers, from Doxygen `/** ... */` comments.
  - Python modules, from Google-style docstrings.
- The docs build fails if a public C function, struct or macro has no doc comment.
- How to write the comments: "Writing doc comments" in `docs/02_Engineering/01_Coding_Rules.md`.

### Still open

- The Pi hardware tests have not been run on a real Pi yet. They wait until the Pi is back on the bench.
- Core and the web application don't have their own `AGENTS.md` yet. Owners can copy `node/AGENTS.md` as a template.

## Part 2. Working with AI agents and chats

### The idea

Every AI tool needs the same background: what Wiresploit is, our terms, the rules, how to build and test, and the hardware-safety limits. We write that once in `AGENTS.md` files and every tool reads it.

- When someone's agent learns something useful, it goes into those shared files, not into one person's chat history.
- The repo has **no** `CLAUDE.md` files on purpose, so every tool reads the same files.

### The four layers of context

| Layer | File | Shared? | What's in it |
|---|---|---|---|
| 1. Team | `AGENTS.md` (repo root) | Yes | What Wiresploit is, repo map, terminology and banned words, branch workflow, links to the standards, the update rule |
| 2. Component | `node/AGENTS.md` (later `core/AGENTS.md`, ...) | Yes | Build and test, architecture, critical constraints, hardware safety, file map |
| 3. Decisions | `docs/03_Documentation/Node/decisions.md` | Yes | Each technical decision, why it was made, and when |
| 4. Personal | `AGENTS.local.md` (repo root) | No, gitignored | How you like your agent to work, your machine, your Pi's address |

### Setting up your personal file (2 minutes)

1. Copy `AGENTS.local.md.example` to `AGENTS.local.md` in the repo root.
2. Fill in its three sections: how you want agents to work, your environment, your Pi.
3. Point your tool at it, as described in the next section.

It is gitignored, so it can hold your Pi's address and local paths. **Never put passwords, API keys or tokens in it.** Those go in environment variables or in `node/node.conf`.

### Setting up your tool

Tools change quickly. If a step below doesn't match your version, check the tool's own documentation for how it loads `AGENTS.md`.

- **Claude Code** (CLI, desktop app, VS Code extension): it reads `CLAUDE.md`, not `AGENTS.md`. Create a gitignored `CLAUDE.local.md` in the repo root holding these lines (add the third only if you mostly work on the Node):

  ```
  @AGENTS.md
  @AGENTS.local.md
  @node/AGENTS.md
  ```

  Each `@` line imports that file.
- **OpenAI Codex** (CLI or cloud): it reads `AGENTS.md` on its own. When you work in `node/`, check that it also picked up `node/AGENTS.md`.
- **Cursor:** recent versions read `AGENTS.md`. If yours doesn't, add a project rule that says: "Read AGENTS.md and node/AGENTS.md before making changes."
- **GitHub Copilot** (VS Code): recent versions can use `AGENTS.md`; check that the setting for it is on. Otherwise, start each chat by telling it to read `AGENTS.md` and `node/AGENTS.md`.
- **Gemini CLI:** it reads `GEMINI.md` by default. Set its context file name to `AGENTS.md` in your own Gemini settings, or start the session with "Read AGENTS.md and node/AGENTS.md first."
- **Any other agent:** start with "Before doing anything, read AGENTS.md, then node/AGENTS.md, then AGENTS.local.md."

### Using chat models (ChatGPT, Claude.ai, Gemini on the web)

A web chat can't see the repo, so give it the context yourself:

1. Attach or paste `AGENTS.md` and the component's `AGENTS.md` (for example `node/AGENTS.md`) at the start of the chat.
2. Then attach only the files the question is about, such as one C file and its header.
3. If the chat app has *Projects*, keep the two `AGENTS.md` files there, so every chat in the project starts with them. Re-upload them when they change.
4. **Never paste** `node.conf`, your `AGENTS.local.md`, API keys, IP addresses or capture files from a real device.
5. When the chat produces something the team needs (a fix, a new rule, a decision), bring it back as a pull request that updates the code and the matching `AGENTS.md` or `decisions.md`.

### The update rule (the part that makes sharing work)

- A pull request that changes behaviour, a build step or a decision also updates the matching `AGENTS.md` or `decisions.md`, **in the same pull request**.
- If you or your agent find something the next person needs, it goes into the shared files. That covers a command that changed, a trap you fell into, or a choice between two designs.
- Reviewers check this like they check tests. Out-of-date context means the pull request isn't done.

### Branch workflow for agent work

- The feature branch is named `feature/<area>/<BR-ID>-<short-name>`, with a real BR ID from the BRD. Never let an agent invent one.
- Each task gets its own branch, cut from the feature branch, for example `node/testing`.
- When its tests pass, merge it back with `git merge --no-ff`.
- The team opens **one** pull request from the feature branch at the end.
- Agents commit only to their task branch. They don't push, rewrite history or merge to shared branches unless you tell them to.

### Rules to give every agent (and to follow yourself)

- **Hardware safety first.** Raspberry Pi 5 GPIO is 3.3 V and **not** 5 V tolerant. Overvoltage destroys the RP1 chip, and with it the Pi.
  - Every external device goes through a 74LVC245 buffer, with series resistors and a shared ground.
  - Only loopback jumpers between the Pi's own pins are safe bare-wire.
  - An agent must never tell you to connect hardware without saying this, and must have you confirm wiring with `pinctrl` before a loopback test.
- **No secrets or personal details in committed files.** That means credentials, IPs, hostnames, user names and home-folder paths. Use `<pi-host>`, `<install_dir>` and repo-relative paths.
- **Use our terms:** Core, Node, Capture, Actions, DUT, Communication Block. `server`, `sniffer` and `probe` are banned as Wiresploit component names.
- **Follow the coding rules and the design system:** `docs/02_Engineering/`.
- **Run `node/scripts/test.sh all`** before calling a task finished.
- **Read the diff yourself before merging.** You are responsible for what your agent writes.

### Prompts that work well

- *"Read AGENTS.md and node/AGENTS.md. Then explain how a burst is detected in monitor mode, with file and line references."*
- *"Create a task branch node/<task> from feature/node/BR-MON-01-capture-pipeline. Implement <change>. Add or update the tests, run node/scripts/test.sh all, and update node/AGENTS.md if a build step or rule changed. Don't push."*
- *"Review the diff of branch node/<task> against the coding rules in docs/02_Engineering/01_Coding_Rules.md. List real problems only, with file:line."*
- *"I'm about to test on the Pi. Give me the exact commands, which terminal, which physical pins, and what output to expect. Remind me of the wiring safety rules first."*
- *"Summarise what you learned in this session that the next person needs, as a proposed edit to node/AGENTS.md or decisions.md."*

### Where to read more

- How the agent context works: `docs/02_Engineering/03_Agent_Context.md`
- Node agent context: `node/AGENTS.md`
- Capture guide (build, install, use): `docs/03_Documentation/Node/capture_guide.md`
- Testing: `docs/02_Engineering/04_Testing.md`
- Decisions log: `docs/03_Documentation/Node/decisions.md`
