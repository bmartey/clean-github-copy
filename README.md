# Clean GitHub copy

Publish a clean, general copy of a private project, without the private parts.

You keep working in your own folder as before. `gh_copy.py` builds a separate copy from it, replaces what you tell it to (your company name, your paths, your server names), lays your public README and other files on top, and checks the result:

- **private words** you list (names, companies, products, places)
- **patterns**: e-mail addresses, network addresses, internal host names, private keys, built-in passwords and personal folder paths
- **secrets**, with the [gitleaks](https://github.com/gitleaks/gitleaks) scanner
- **your tests**, run on the clean copy itself, so you know the copy still works

Only when every check passes does the clean folder change. You look at it and approve it. Only then is it committed, and uploaded if you allowed that, **always to a private repository**. Making it public stays your own step on GitHub.

```
your project ──build──► replace + overlay ──check──► clean folder ──you review──► approve ──► commit ──► private repository
                                          (stops here if anything is found)
```

One Python file, standard library only. Your own project is never changed.

**Contents**
- [Who it is for](#who-it-is-for)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Let your AI coding agent do it](#let-your-ai-coding-agent-do-it)
- [Commands](#commands)
- [Settings: settings.json](#settings-settingsjson)
- [Private words](#private-words)
- [What is checked](#what-is-checked)
- [When it waits for your review](#when-it-waits-for-your-review)
- [Uploading](#uploading)
- [Settings (environment variables)](#settings-environment-variables)
- [Where everything is kept](#where-everything-is-kept)
- [Rules built in](#rules-built-in)
- [Troubleshooting](#troubleshooting)
- [Tests](#tests)

## Who it is for

- You have a project you built for yourself or at work, and you want to share a general version of it.
- The real one is full of names, paths, server addresses and settings that must stay private.
- You will update it again later, and you want the public copy to follow with the same clean-up every time, not by hand.

## Requirements

| Needed | What for |
|---|---|
| Python 3.10 or newer | running `gh_copy.py` |
| Git | the clean copy is a Git repository |
| Docker | the gitleaks secret scanner runs in a container. Pull it once: `docker pull zricethezav/gitleaks:v8.30.1` |
| Bash | running your tests. On Windows, Git for Windows provides it |
| [GitHub CLI](https://cli.github.com/) (`gh`), signed in with `gh auth login` | only for uploading to GitHub |

It is used day to day on Windows. The tests run on Windows, macOS and Linux.

## Quick start

1. **Set up** (once). Choose where the copies live, or leave it at the default `~/gh-copy`:

   ```
   export GH_COPY_HOME=~/gh-copy          # PowerShell: $env:GH_COPY_HOME = "$HOME\gh-copy"
   docker pull zricethezav/gitleaks:v8.30.1
   ```

2. **Start settings for your project.** `myapp` is the short name you will use from now on:

   ```
   python gh_copy.py init myapp --from /path/to/myapp --repo myapp
   ```

   This writes `GH_COPY_HOME/_settings/myapp/settings.json` with uploads off.

3. **List your private words** in `GH_COPY_HOME/_settings/private-words.txt`, one per line. See [examples/private-words.example.txt](examples/private-words.example.txt). It must not be empty.

4. **Fill in the settings**: which files to include, what to replace, and the tests. See [examples/settings.example.json](examples/settings.example.json) and [Settings](#settings-settingsjson).

5. **Put your public files** (README, LICENSE, `.gitignore`, CI workflow) in `GH_COPY_HOME/_settings/myapp/files/`. They are laid over the copy.

6. **Build and check it:**

   ```
   python gh_copy.py run myapp
   ```

   If something private is found, it stops and says where (`file:line: kind`), without showing the value. Add a replacement or change your project, then run it again. When it passes, it says `WAITING FOR REVIEW`.

7. **Look at the clean folder** `GH_COPY_HOME/myapp/`. When you are happy:

   ```
   python gh_copy.py approve myapp
   ```

   This commits it on your computer. Nothing is uploaded yet.

8. **Allow uploads and upload:**

   ```
   python gh_copy.py upload-on myapp
   python gh_copy.py approve myapp
   ```

   It creates a **private** repository `<your account>/myapp` and pushes. Check it on GitHub, then make it public there yourself if you want.

From then on, after you change your project, just run `python gh_copy.py run myapp`. Small text changes to files you already approved go straight through: checked, committed and uploaded. New files, changed pictures and changed settings wait for your review again.

## Let your AI coding agent do it

Agents should read [AGENTS.md](AGENTS.md) first. Copy one of these prompts into Claude Code, Codex, Gemini CLI, Cursor or Copilot, and fill in the `<...>` parts.

**Set up a project:**

```
Read README.md and AGENTS.md in <folder of this tool>. Set up a clean public copy of my project in <project folder>
with gh_copy.py, named <name>. Look through the project and propose: which files to include, what is private
(names, paths, hosts, settings) and the replacements for it, a private-words list, and tests that prove the copy
still works. Show me the settings and the private words before writing them. Then run it and explain what it found.
Do not approve, turn uploads on or upload.
```

**Update after changes:**

```
Read AGENTS.md in <folder of this tool>. Run python gh_copy.py run <name>. If it stops on private details,
tell me each place and kind and propose a fix, but do not add an "allow" entry unless I say so.
If it waits for review, show me what changed in the clean folder.
```

**Review before approving:**

```
In <GH_COPY_HOME>/<name>, show me what changed since the last commit (git diff and new files), and search it for
anything that looks private or specific to me or my workplace. Do not approve.
```

## Commands

| Command | What it does |
|---|---|
| `python gh_copy.py init <name> --from <folder> [--repo <repo>]` | Write starter settings for a project. Uploads off. `--from co` uses the last CO release of [Local Release Pipeline](https://github.com/bmartey/local-release-pipeline) instead of a folder. |
| `python gh_copy.py run <name>` | Build the copy, check it, run the tests, update the clean folder. Commits and uploads only if nothing needs your review and uploads are on. |
| `python gh_copy.py approve <name>` | You have reviewed the clean folder: commit it, and upload if uploads are on. |
| `python gh_copy.py upload-on <name>` / `upload-off <name>` | Allow or stop uploads for this project. Nothing is uploaded by the switch itself. |
| `python gh_copy.py list` | Every project: where it comes from and goes to, uploads on or off, reviewed or not, last run. |
| `python gh_copy.py locations` | Where copies can go, and the default. |
| `python gh_copy.py location-add <place> --url https://<gitea server> [--git ssh://git@<server>:<port>] [--owner <account>] [--replace]` | Add a Gitea server as a place to upload to. |
| `python gh_copy.py location-default <place>` | The place for projects set up from now on. |
| `python gh_copy.py set-location <name> <place> [--owner <account>]` | Send one project somewhere else. Turns its uploads off until you allow them again. |

**Exit codes:** `0` done, `1` stopped (the reason is printed), `3` waiting for your review.

## Settings: settings.json

One file per project, in `GH_COPY_HOME/_settings/<name>/settings.json`. A full example: [examples/settings.example.json](examples/settings.example.json).

| Key | What it means |
|---|---|
| `from` | The project folder, or `co` (the last CO release of Local Release Pipeline). |
| `repo` | Repository name. |
| `description` | Used when the repository is created. |
| `include` | Which files to copy, as patterns matched against the **whole** path from the project folder: `README.md` means only the top one, `src/*` means everything under `src`, `**/*` means everything. Required for a folder. |
| `exclude` | Patterns to leave out, even if included. A pattern without `/` also matches the file name anywhere. |
| `replace` | A list of `{"find": "...", "with": "..."}`, applied in order to text files. Plain text, not patterns. Add `"files": ["app.py"]` to limit one to some files. A rule that no longer matches anything makes the run wait for review, so stale rules are noticed. |
| `allow` | A list of `{"file": "<pattern>", "kind": "<kind>", "text": "<part of the line>"}` for a finding you have checked and accept, for example your name in `LICENSE`. Keep these few and narrow. |
| `test` | Bash commands run in a fresh clean copy. Each must succeed, within 10 minutes. With none set, it warns that the copy may not work. |
| `location` | Where it goes: `github` (default) or a place added with `location-add`. |
| `owner` | Optional: the account or organisation to upload to. Default: `GH_COPY_OWNER`, or the account `gh` is signed in with. |
| `upload` | `true` or `false`. Set with `upload-on` and `upload-off`. |

**Overlay files:** everything in `GH_COPY_HOME/_settings/<name>/files/` is copied over the result, in the same folders. Use it for the public README, LICENSE, `.gitignore`, `.github/` workflows and examples. These files are checked too.

## Private words

`GH_COPY_HOME/_settings/private-words.txt`, one word or phrase per line; lines starting with `#` are notes. It is shared by all your projects and never copied.

- Five letters or more: found anywhere, in any case. `Contoso` also finds `contoso-api`.
- Shorter: found as a whole word, or as part of a joined name. `XYZ` finds `XYZ`, `xyz-app`, `xyzLogo` and `appXYZ`, but not `xyzzy`.

Put in your name, your employer, product and team names, server and domain names, and the names of places and people that appear in your code.

## What is checked

Every run checks the whole copy, file names included. Pictures and fonts are checked for private words and keys only.

| Kind | Examples |
|---|---|
| private word | anything in `private-words.txt` |
| email address | any address, except `example.*` and `localhost` |
| network address | any IPv4 address, except `127.*`, `0.0.0.0`, `255.*` and the documentation ranges `192.0.2.*`, `198.51.100.*`, `203.0.113.*` |
| internal host name | names ending in `.corp`, `.lan`, `.intranet` or `.ts.net` |
| private key | `-----BEGIN ... PRIVATE KEY-----` |
| built-in password or token | `password = "..."`, `api_key: '...'` and the like with a real-looking value |
| personal folder path | `C:\Users\<name>`, `/home/<name>`, `/Users/<name>` |
| real values in `.env.example` | a `*PASS*`, `*SECRET*`, `*TOKEN*` or `*KEY*` setting with a value that is not a placeholder |
| secrets | gitleaks, offline (`--network none`), with values redacted |
| files that must not be shared | `.env`, keys and certificates, databases, dumps, backups, logs, spreadsheets, archives, `release.json`. These are never copied, and stop the run if an overlay adds one. `.env.example` is allowed. |

Then your tests run on the clean copy. If any check fails, the clean folder is not touched.

## When it waits for your review

`run` stops with `WAITING FOR REVIEW` (exit code 3) and commits nothing when:

- the copy has never been reviewed
- the settings or overlay files changed
- there are new files
- pictures or fonts changed (they cannot be read like text)
- a replacement rule no longer matches anything

Changes to text in files you already approved do not wait: they have passed every check, so they are committed and, if uploads are on, uploaded.

## Uploading

**GitHub:**
- If the repository does not exist, it is created **private**.
- If it exists but was not made by this tool, the upload is refused.
- If it is not private (for example you made it public), the upload is refused, because a push there would publish at once. Look at the commit in the clean folder and push it yourself: `git -C <GH_COPY_HOME>/<name> push https://github.com/<account>/<repo>.git main:main`.
- Commits are made as your GitHub account with its private `noreply` address.

**Gitea:** add the server with `location-add`, create an empty private repository there yourself, then `set-location`. The upload is refused if anyone could open the repository without signing in.

Nothing here can make a repository public.

## Settings (environment variables)

| Variable | Default | What it sets |
|---|---|---|
| `GH_COPY_HOME` | `~/gh-copy` | Where the settings and clean copies live |
| `GH_COPY_OWNER` | the account `gh` is signed in with | The GitHub account or organisation to upload to |
| `RELEASE_BASH` | Git Bash, then `bash` on the path | The Bash that runs your tests |
| `RELEASE_HOME` | `~/release-pipeline-work` | Only for `--from co`: Local Release Pipeline's work folder |
| `RELEASE_APPS` | `~/local-release-pipeline/apps.json` | Only for `--from co`: its list of apps |

## Where everything is kept

```
GH_COPY_HOME/
  .htaccess                     "Require all denied", in case this folder sits under a web server
  _settings/
    private-words.txt           your private words (never copied)
    locations.json              places to upload to, if you added any
    <name>/
      settings.json             what to copy, replace, allow and test
      files/                    your public files, laid over the copy
      state.json                what was written, approved and uploaded (do not edit)
  <name>/                       the clean copy, a Git repository
```

## Rules built in

- Your project is only read, never changed.
- Every check must pass before the clean folder changes.
- If you edit the clean folder by hand, the next run stops rather than overwrite it. Make the change in your project or in `files/`.
- Secret values are never printed: findings say only the file, line and kind.
- With `--from co`, only files that still match the last CO release are used. If a project has a Docker version and another one, the Docker version is used.
- Two files whose names differ only in capital letters stop the run (they would clash on Windows and macOS).
- Repositories are only ever created private.

## Troubleshooting

| Message | What to do |
|---|---|
| `No private words to check against` | Fill in `_settings/private-words.txt`. |
| `The secret scanner did not run (is Docker running?)` | Start Docker and run `docker pull zricethezav/gitleaks:v8.30.1` once. |
| `N possible private detail(s)` | Each line says `file:line: kind`. Add a `replace` rule, change your project, or, if it really is fine, a narrow `allow` entry. |
| `Test N failed on the clean copy` | The replacements broke something, or the test needs a file you did not include. The output is shown. |
| `... was changed by hand` | Move your change into the project or `files/`, then put the clean folder back (for example `git checkout -- .`). |
| `already exists and was not made by GH` | Choose another `repo` name, or delete the old repository yourself. |
| `is not private` | Push it yourself (see [Uploading](#uploading)). |
| `Could not read your GitHub account number` | Run `gh auth login`. |
| `This app has a Docker version ...` | Include the Dockerfile, or point `from` at the Docker version's folder. |

## Tests

```
python -I -m py_compile gh_copy.py test_gh_copy.py
python -I test_gh_copy.py
```

The tests run in a temporary folder with a pretend GitHub and a pretend scanner, so they need only Python and Git. One more test runs the real gitleaks scanner if Docker and its image are there, and is skipped otherwise. They cover leaving secrets out, uploads off by default, review on new files, pictures and settings, refusing public and foreign repositories, every kind of private detail (without printing it), hand edits, Gitea places and `--from co`.

## Contributing and security

See [CONTRIBUTING](.github/CONTRIBUTING.md). Report security problems privately, as in [SECURITY](.github/SECURITY.md).

## Licence

MIT. See [LICENSE](LICENSE).
