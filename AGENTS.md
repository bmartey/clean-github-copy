# Rules for AI coding agents

These rules are for any AI agent (Claude Code, Codex, Gemini CLI, Cursor, Copilot and others) that runs `gh_copy.py` for a person. Read them before running any command here. `README.md` explains every command, setting and check.

The whole point of this tool is that nothing private leaves the person's computer. Act like it.

## What you may do without asking

- Read `README.md`, `gh_copy.py`, the examples, and the person's `settings.json` files.
- Run `python gh_copy.py list`, `python gh_copy.py locations`, `python gh_copy.py --help`, and `python gh_copy.py run <name>` for a project whose uploads are off (`list` shows it). With uploads on, `run` commits and uploads by itself when nothing needs review, so ask first.
- Look through the person's project to propose settings: what to include, what is private, how to make it general so anyone can use it (README: Making a project general), replacements and tests.
- Show what changed in the clean folder (`git -C <GH_COPY_HOME>/<name> status` and `git diff`).
- Run the tests: `python -I test_gh_copy.py`.

## Ask first, every time

- Writing or changing a `settings.json`, `private-words.txt` or anything in `files/`: show it first.
- Adding an `allow` entry. Never add one just to get past a finding: show the person the place and the kind, and let them decide.
- `python gh_copy.py approve <name>`: only after the person says they reviewed the clean folder.
- `python gh_copy.py upload-on <name>`, `location-add`, `set-location`. An OK for one project is not an OK for the next.

## Never

- Print a value a check found. Say only the file, line and kind, as the tool does.
- Remove words from `private-words.txt` or weaken a check in `gh_copy.py` to make a run pass.
- Edit the clean folder by hand, or `state.json`.
- Push to a repository yourself, make a repository public, or change who can see it. The person does that on GitHub.
- Copy `private-words.txt`, `gh_copy.local.json`, `.env` files, keys or the person's settings anywhere outside their computer, including issues and pull requests.

## How to report

- Say which command you ran and how it ended: done (0), stopped (1, with the reason) or waiting for review (3).
- For findings, list each `file:line: kind` and propose a fix: usually a `replace` rule, or a change in the project.
- Before the person approves, list new files and anything in the diff that looks specific to them or their workplace.
