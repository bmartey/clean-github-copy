r"""gh_copy: turn a private project into a clean, general copy that anyone can use, with your personal details taken
out, checked, and uploaded only to a private repository. You run it by hand; it never runs on its own.

  python gh_copy.py list
  python gh_copy.py init <app> --from co|<folder> [--repo <name>]   write starter settings (uploads off)
  python gh_copy.py run <app>        build the clean copy, check it, update _github\<app>, upload if allowed
  python gh_copy.py approve <app>    you have reviewed the clean folder: commit it (local only)
  python gh_copy.py upload-on <app>  allow uploads for this app (upload-off turns them off again)
  python gh_copy.py locations        where copies can go, and the default for new apps
  python gh_copy.py location-add <name> --url https://<gitea server> [--git ssh://git@<server>:<port>] [--owner <account>]
  python gh_copy.py location-default <name>            for apps set up from now on; existing apps stay where they are
  python gh_copy.py set-location <app> <name> [--owner <account>]     also turns that app's uploads off until allowed again

Settings: <home>/_settings/<app>/settings.json; files in <home>/_settings/<app>/files/ are laid over the copy.
Where <home> is, and your account, come from environment variables or gh_copy.local.json (see README.md).
Rules: "co" copies only the version last approved with CO; an app with a Docker version and another one (such as
public_html) uses the Docker version ("docker_version": false in the settings turns this off). The app itself is never changed. Every check must pass
before the clean folder changes. New files, changed pictures and changed settings wait for your review. A GitHub
repository is always created private, a public one is refused, and nothing here can make one public. On a Gitea
server you create the empty private repository yourself; one that anyone can open without signing in is refused.
Problems are reported by place and kind; secret values are never printed.
"""
import argparse, fnmatch, hashlib, json, os, re, shutil, subprocess, sys, tempfile, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
# Settings for this computer only, never copied anywhere: gh_copy.local.json next to this file (README: Settings).
LOCAL_FILE = HERE / "gh_copy.local.json"
LOCAL = json.loads(LOCAL_FILE.read_text(encoding="utf-8")) if LOCAL_FILE.exists() else {}


def setting(env, key, default=""):
    """An environment variable wins, then gh_copy.local.json, then the default."""
    return os.environ.get(env) or LOCAL.get(key) or default


ROOT = Path(setting("GH_COPY_HOME", "home", Path.home() / "gh-copy"))          # settings and clean copies
# Only for "--from co": Local Release Pipeline's work folder and its list of apps.
PIPE = Path(setting("RELEASE_HOME", "release_home", Path.home() / "release-pipeline-work")) / "_staging/_pipeline"
REGISTRY = Path(setting("RELEASE_APPS", "release_apps", Path.home() / "local-release-pipeline/apps.json"))
# The GitHub account or organisation to upload to. Empty: the account gh is signed in with.
GITHUB = {"type": "github", "url": "https://github.com", "owner": setting("GH_COPY_OWNER", "owner")}
GITLEAKS = "zricethezav/gitleaks:v8.30.1"
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "uploads", ".pytest_cache"}
NEVER = [".env", ".env.*", "*.pem", "*.key", "*.crt", "*.cer", "*.pfx", "*.p12", "*.ppk", "*.kdbx", "id_rsa*", "id_ed25519*",
         "*.sqlite", "*.sqlite3", "*.sqlite-*", "*.db", "*.mdb", "*.accdb", "*.dump", "*.bak", "*.old", "*~", "*.log",
         "*.csv", "*.xls", "*.xlsx", "*.zip", "*.gz", "*.7z", "*.pyc", "release.json", "private-words.txt", "*.local.json"]
ALLOW_NAMES = {".env.example"}
PATTERNS = {
    "email address": re.compile(r"[\w.+-]+@(?!example\.|localhost)[\w-]+\.(?!invalid\b|example\b)[\w.-]*[A-Za-z]"),
    "network address": re.compile(r"(?<![\d.])(?!127\.|0\.0\.0\.0|255\.|192\.0\.2\.|198\.51\.100\.|203\.0\.113\.)"
                                  r"(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])"),
    "internal host name": re.compile(r"(?i)\b[\w-]+\.(?:corp|lan|intranet|ts\.net)\b"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "built-in password or token": re.compile(r"(?i)(?:password|passwd|secret|token|api_?key)[\"']?\s*(?:=>|[:=])\s*[\"'][^\"'\s$<{]{6,}[\"']"),
    "personal folder path": re.compile(r"(?i)(?:[a-z]:[\\/]+users[\\/]+|/home/|/Users/)[\w.-]+"),
}
PLACEHOLDER = re.compile(r"(?i)replace|change|example|your|placeholder|^$|^(true|false|\d+)$")


class Stop(Exception):
    pass


def sha(b): return hashlib.sha256(b).hexdigest()


def read_all(paths):
    """rel -> path in, rel -> bytes out (b"" if missing). Side by side: big apps have thousands of small files."""
    with ThreadPoolExecutor(8) as ex:
        return dict(zip(paths, ex.map(lambda p: p.read_bytes() if p.is_file() else b"", paths.values())))


def run(cmd, cwd=None, timeout=120, **kw):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, **kw)


def git(folder, *a):
    r = run(["git", "-c", "core.autocrlf=false", "-c", "core.quotepath=off", "-C", str(folder), *a],
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=10"})
    if r.returncode:
        raise Stop(f"git {a[0]} failed: {r.stderr.strip()[-300:]}")
    return r.stdout.strip()


def gh(*a): return run(["gh", *a], timeout=60)


def login():
    """The GitHub account gh is signed in with (gh auth login)."""
    return gh("api", "user", "--jq", ".login").stdout.strip()


# ---------------------------------------------------------------- settings
def home(app):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,60}", app):
        raise Stop("An app name may hold only letters, digits, - and _.")
    return ROOT / "_settings" / app


def load(app):
    f = home(app) / "settings.json"
    if not f.exists():
        raise Stop(f"No GitHub settings for '{app}' yet. Start with: gh_copy.py init {app} --from co (or a folder).")
    s = json.loads(f.read_text(encoding="utf-8"))
    sf = home(app) / "state.json"
    return s, (json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {})


def save(app, name, data):
    f = home(app) / name
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, f)


# ---------------------------------------------------------------- locations
def locations():
    f = ROOT / "_settings/locations.json"
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"default": "github", "locations": {}}
    d["locations"]["github"] = {**GITHUB, **d["locations"].get("github", {}), "type": "github", "url": GITHUB["url"]}
    return d


def save_locations(d):
    (ROOT / "_settings").mkdir(parents=True, exist_ok=True)
    f = ROOT / "_settings/locations.json"
    f.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")


def target(s):
    """Where this app goes: name, type, owner and the Git address."""
    name = s.get("location", "github")
    loc = locations()["locations"].get(name)
    if not loc:
        raise Stop(f"Location '{name}' is not set up. See: gh_copy.py locations.")
    owner = s.get("owner") or loc.get("owner", "") or (login() if loc["type"] == "github" else "")
    if not owner:
        raise Stop(f"Location '{name}' needs the account or organisation to upload to (--owner).")
    return {**loc, "name": name, "owner": owner, "address": f"{loc.get('git') or loc['url']}/{owner}/{s['repo']}.git"}


def plain(kind, v):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}", v or ""):
        raise Stop(f"The {kind} may hold only letters, digits, dots, - and _.")
    return v


def cmd_locations(_):
    d = locations()
    for n, x in d["locations"].items():
        print(f"{n}{' (default)' if n == d['default'] else ''}: {x['type']} at {x['url']}, account {x.get('owner') or 'NOT SET'}")


def cmd_location_add(a):
    d, name = locations(), plain("location name", a.name)
    if name == "github" or name in d["locations"] and not a.replace:
        raise Stop(f"'{name}' already exists." + ("" if name == "github" else " Use --replace to change it."))
    for u, ok in ((a.url, ("https",)), (a.git, ("https", "ssh"))):
        p = urlsplit(u or a.url)
        if p.scheme not in ok or not p.hostname or p.password or (p.username and p.scheme == "https") or p.query or p.fragment:
            raise Stop("Use a plain https:// address (or ssh:// for --git), with no password in it.")
    if a.git and urlsplit(a.git).hostname != urlsplit(a.url).hostname:
        raise Stop("--git must be on the same server as --url.")
    d["locations"][name] = {"type": "gitea", "url": a.url.rstrip("/"), "git": (a.git or "").rstrip("/"),
                            "owner": plain("account", a.owner) if a.owner else ""}
    if a.replace:       # a changed address needs a fresh yes from you for every app that goes there
        for f in (ROOT / "_settings").glob("*/settings.json"):
            s, _ = load(f.parent.name)
            if s.get("location") == name and s["upload"]:
                save(f.parent.name, "settings.json", {**s, "upload": False})
                print(f"Uploads turned off for {f.parent.name}.")
    save_locations(d)
    print(f"Location '{name}' saved. Nothing was uploaded.")


def cmd_location_default(a):
    d = locations()
    if a.name not in d["locations"]:
        raise Stop(f"Location '{a.name}' is not set up.")
    d["default"] = a.name
    save_locations(d)
    print(f"New apps will use '{a.name}'. Apps already set up stay where they are.")


def cmd_set_location(a):
    s, _ = load(a.app)
    s.update(location=a.name, upload=False)
    s.pop("owner", None)
    if a.owner:
        s["owner"] = plain("account", a.owner)
    t = target(s)
    save(a.app, "settings.json", s)
    print(f"{a.app} will go to {t['address']}. Uploads are off until you allow them for this place. "
          "Anything already uploaded elsewhere stays there.")


def settings_id(app, s):
    """Fingerprint of everything that shapes the copy (not the upload switch), so changed rules are reviewed again.
    The upload place is left out too: changing it turns uploads off, which asks you again by itself."""
    files = home(app) / "files"
    over = {p.relative_to(files).as_posix(): sha(p.read_bytes()) for p in files.rglob("*") if p.is_file()} if files.exists() else {}
    return sha(json.dumps([{k: v for k, v in s.items() if k not in ("upload", "location", "owner")}, over], sort_keys=True).encode())


def cmd_init(a):
    h = home(a.app)
    if (h / "settings.json").exists():
        raise Stop("Settings already exist; nothing changed.")
    if a.source != "co" and not Path(a.source).is_dir():
        raise Stop(f"Folder not found: {a.source}")
    ROOT.mkdir(exist_ok=True)
    guard = ROOT / ".htaccess"      # in case this folder sits under a web server: never serve it
    if not guard.exists():
        guard.write_text("Require all denied\n", encoding="utf-8")
    words = ROOT / "_settings/private-words.txt"
    if not words.exists():
        words.parent.mkdir(parents=True, exist_ok=True)
        words.write_text("# One private word or phrase per line: your name, employer, products, servers, places, people.\n"
                         "# Five letters or more are found anywhere; shorter ones as a word or part of a joined name.\n"
                         "# Nothing is accepted until at least one is listed. This file is never copied.\n", encoding="utf-8")
    (h / "files").mkdir(parents=True, exist_ok=True)
    save(a.app, "settings.json", {"from": a.source, "repo": a.repo or a.app.lower().replace("_", "-"), "description": "",
                                  "include": ["**/*"] if a.source == "co" else [], "exclude": [], "replace": [],
                                  "allow": [], "test": [], "location": locations()["default"], "upload": False})
    print(f"Settings written to {h / 'settings.json'}. Location: {locations()['default']}. Uploads are off.\n"
          f"Next: list your private words in {ROOT / '_settings' / 'private-words.txt'}, then fill in the settings.")


# ---------------------------------------------------------------- build
def match(rel, patterns):
    base = rel.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(rel, p) or p == "**/*" or ("/" not in p and fnmatch.fnmatch(base, p)) for p in patterns)


def included(rel, s):
    """Include patterns match the whole path: README.md means only the one at the top, not one in a subfolder."""
    return any(p == "**/*" or fnmatch.fnmatch(rel, p) for p in s["include"])


def is_dockerfile(rel):
    return rel.rsplit("/", 1)[-1].lower().startswith("dockerfile")


def never(rel):
    parts = rel.split("/")
    return parts[-1] not in ALLOW_NAMES and (match(rel.lower(), NEVER) or any(p in SKIP_DIRS for p in parts[:-1]))


def source_files(app, s):
    """relative path -> bytes. For "co", only files that still match what CO recorded."""
    if s["from"] != "co":
        base, out = Path(s["from"]), {}
        if not base.is_dir():
            raise Stop(f"Source folder not found: {base}")
        if not s["include"]:
            raise Stop("Settings need an 'include' list that names the files to copy.")
        for d, ds, fs in os.walk(base):
            ds[:] = [x for x in ds if x not in SKIP_DIRS]
            for f in fs:
                p = Path(d) / f
                rel = p.relative_to(base).as_posix()
                if included(rel, s) and not match(rel, s["exclude"]) and not never(rel):
                    out[rel] = p.read_bytes()
        if s.get("docker_version", True) and not any(is_dockerfile(x) for x in out):
            other = next((p for p in base.rglob("*") if p.is_file() and is_dockerfile(p.name) and not SKIP_DIRS & set(p.relative_to(base).parts)), None)
            if other:
                raise Stop(f"This app has a Docker version ({other.relative_to(base).as_posix()}), but the settings leave it out. "
                           "GH always uses the Docker version: include it, point 'from' at that folder, "
                           "or set \"docker_version\": false in the settings.")
        return out, f"folder {base}"
    reg = json.loads(REGISTRY.read_text(encoding="utf-8")) if REGISTRY.exists() else {}
    sf = PIPE / app / "state.json"
    state = json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {}
    co = state.get("co")
    if app not in reg or not co:
        raise Stop(f"'{app}' has no CO yet. Run CI, CD and CO first, or use a folder as the source.")
    m = json.loads((Path(reg[app]) / "release.json").read_text(encoding="utf-8"))
    versions = [("main", m["live"], co)] + [(e["name"], e["live"], state.get("co_extra", {}).get(e["name"])) for e in m.get("live_extra", [])]
    docker = [v for v in versions if v[2] and any(is_dockerfile(r) for r in v[2]["files"])]
    if not docker and len(versions) > 1:
        raise Stop(f"'{app}' has {len(versions)} versions, but none released with CO has a Dockerfile. GH always uses the Docker version.")
    name, live, co = (docker or versions)[0]
    live = Path(live)
    out = read_all({rel: live / rel for rel in co["files"] if included(rel, s) and not match(rel, s["exclude"]) and not never(rel)})
    bad = [rel for rel, b in out.items() if sha(b) != co["files"][rel]]
    if bad:
        raise Stop(f"The live copy no longer matches the last CO ({len(bad)} files, e.g. {bad[0]}). Sort that out first.")
    return out, f"CO of {co['time']}, {'Docker version' if docker else 'only version, no Dockerfile'} ({name})"


def text(b):
    if b"\0" in b:
        return None
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return None


def build(app, s):
    files, origin = source_files(app, s)
    unused = []
    for i, r in enumerate(s["replace"], 1):
        hits = 0
        for rel, b in list(files.items()):
            t = text(b)
            if t is not None and r["find"] in t and match(rel, r.get("files", ["**/*"])):
                files[rel] = t.replace(r["find"], r["with"]).encode("utf-8")
                hits += 1
        if not hits:
            unused.append(i)
    over = home(app) / "files"
    for p in over.rglob("*") if over.exists() else []:
        if p.is_file():
            files[p.relative_to(over).as_posix()] = p.read_bytes()
    if not files:
        raise Stop("The settings select no files.")
    low = {}
    for rel in files:
        if low.setdefault(rel.lower(), rel) != rel:
            raise Stop(f"Two files differ only in capital letters: {rel}")
    return files, origin, unused


# ---------------------------------------------------------------- checks
def private_words():
    f = ROOT / "_settings/private-words.txt"
    words = [w.strip() for w in f.read_text(encoding="utf-8").splitlines() if w.strip() and not w.startswith("#")] if f.exists() else []
    if not words:
        raise Stop(f"No private words to check against. Fill in {f}.")
    return words


def word_pattern(w):
    """Five letters or more: found anywhere. Shorter: as a word, or as a part of a joined name (acmeLogo, appACME)."""
    e = re.escape(w)
    if len(w) >= 5:
        return re.compile(e, re.I)
    joined = "|".join(re.escape(x) for x in {w.lower(), w.upper(), w.capitalize()})
    return re.compile(rf"(?i:(?<![A-Za-z0-9]){e}(?![A-Za-z0-9]))|(?<![A-Za-z])(?:{joined})(?=[A-Z][a-z])|(?<=[a-z])(?:{re.escape(w.upper())}|{re.escape(w.capitalize())})(?![a-z])")


def scan(files, s, words):
    pats = list(PATTERNS.items()) + [(f"private word '{w}'", word_pattern(w)) for w in words]
    allowed = lambda rel, label, line: any(fnmatch.fnmatch(rel, a["file"]) and label.startswith(a["kind"]) and a.get("text", "") in line for a in s["allow"])
    found = []
    for rel, b in sorted(files.items()):
        if never(rel):
            found.append(f"{rel}: this kind of file must not be shared")
            continue
        found += [f"{rel}: {label} in the file name" for label, p in pats if p.search(rel)]
        t = text(b)
        lines = t.splitlines() if t is not None else [b.decode("latin-1")]
        for n, line in enumerate(lines, 1):
            for label, p in pats:
                if t is None and not label.startswith("private"):
                    continue        # pictures and fonts: only words and keys make sense
                if p.search(line) and not allowed(rel, label, line):
                    found.append(f"{rel}:{n}: {label}")
            m = re.match(r"\s*([A-Z0-9_]*(?:PASS|SECRET|TOKEN|KEY)[A-Z0-9_]*)=(.*)$", line) if rel.endswith(".env.example") else None
            if m and not PLACEHOLDER.search(m.group(2).strip().strip("\"'")):
                found.append(f"{rel}:{n}: {m.group(1)} has a real-looking value")
    return found


def gitleaks(folder):
    """gitleaks on this computer if there is one (GH_COPY_GITLEAKS, or on the path), else the pinned Docker image, offline."""
    exe = setting("GH_COPY_GITLEAKS", "gitleaks") or shutil.which("gitleaks")
    cmd = [exe, "dir", str(folder)] if exe else ["docker", "run", "--rm", "--network", "none", "--pull=never",
                                                  "-v", f"{folder}:/src:ro", GITLEAKS, "dir", "/src"]
    try:
        r = run(cmd + ["--redact", "--no-banner", "--exit-code", "9", "--report-format", "json", "--report-path", "-"], timeout=120)
    except OSError:
        r = None
    if r and r.returncode == 0:
        return []
    if not r or r.returncode != 9:
        raise Stop("The secret scanner did not run, so the copy was not accepted. Install gitleaks, or start Docker "
                   f"and run: docker pull {GITLEAKS}")
    try:
        hits = json.loads(r.stdout[r.stdout.index("["):r.stdout.rindex("]") + 1]) or [{}]
    except ValueError:
        hits = [{}]
    base = str(folder).replace("\\", "/").rstrip("/") + "/"
    name = lambda h: h.get("File", "?").replace("\\", "/").replace(base, "").replace("/src/", "")
    return [f"{name(h)}:{h.get('StartLine', '?')}: possible secret ({h.get('RuleID', '?')})" for h in hits]


def find_bash():
    tries = (setting("GH_COPY_BASH", "bash"), os.environ.get("RELEASE_BASH"), r"C:\Program Files\Git\bin\bash.exe", shutil.which("bash"))
    return next((b for b in tries if b and Path(b).exists()), None)


def app_tests(folder, s):
    bash = find_bash()
    if s["test"] and not bash:
        raise Stop("Bash was not found to run the tests. Install it (on Windows, Git for Windows) or set GH_COPY_BASH.")
    for i, c in enumerate(s["test"], 1):
        r = run([bash, "-c", c], cwd=folder, timeout=600)
        if r.returncode:
            raise Stop(f"Test {i} failed on the clean copy, so nothing was updated:\n{(r.stdout + r.stderr)[-1200:]}")
    return len(s["test"])


# ---------------------------------------------------------------- clean folder
def on_disk(folder):
    out = {}
    for d, ds, fs in os.walk(folder):
        ds[:] = [x for x in ds if not (x == ".git" and Path(d) == folder)]
        for f in fs:
            p = Path(d) / f
            out[p.relative_to(folder).as_posix()] = p
    return {rel: sha(b) for rel, b in read_all(out).items()}


def untouched(app, st):
    folder = ROOT / app
    have = on_disk(folder) if folder.exists() else {}
    if have != st.get("written", {}):
        diff = sorted(k for k in set(have) | set(st.get("written", {})) if have.get(k) != st.get("written", {}).get(k))
        raise Stop(f"{folder} was changed by hand ({', '.join(diff[:5])}). Move the change into the app or into "
                   f"{home(app) / 'files'}, then put the folder back; nothing was overwritten.")
    return folder


def commit(app, st, msg):
    folder = ROOT / app
    if not (folder / ".git").exists():
        uid, who = gh("api", "user", "--jq", ".id").stdout.strip(), login()
        if not uid.isdigit() or not who:
            raise Stop("Could not read your GitHub account for the private commit address. Is gh signed in (gh auth login)?")
        name = gh("api", "user", "--jq", ".name // .login").stdout.strip() or who
        git(folder, "init", "-q", "-b", "main")
        git(folder, "config", "user.name", name)
        git(folder, "config", "user.email", f"{uid}+{who}@users.noreply.github.com")
        git(folder, "config", "core.autocrlf", "false")
    git(folder, "add", "-A")
    tracked = set(git(folder, "ls-files").splitlines())
    if tracked != set(st["written"]):
        raise Stop("Git would leave out or add files: " + ", ".join(sorted(tracked ^ set(st["written"]))[:5]) + ". Check .gitignore.")
    if git(folder, "status", "--porcelain"):
        git(folder, "commit", "-q", "-m", msg)


def open_to_anyone(t, repo):
    """True, False or None (could not tell): can someone who is not signed in open this Gitea repository?"""
    try:
        with urllib.request.urlopen(f"{t['url']}/api/v1/repos/{t['owner']}/{repo}", timeout=15) as r:
            return r.status == 200
    except urllib.error.HTTPError as e:
        return False if e.code in (401, 403, 404) else None
    except OSError:
        return None


def ready_github(t, repo, s, known):
    full = f"{t['owner']}/{repo}"
    v = gh("repo", "view", full, "--json", "visibility", "--jq", ".visibility")
    if v.returncode:
        if "Could not resolve" not in v.stderr:
            raise Stop("Not uploaded: could not check the repository on GitHub.")
        if gh("repo", "create", full, "--private", "--description", s["description"]).returncode:
            raise Stop("Not uploaded: GitHub refused to create the repository.")
        v = gh("repo", "view", full, "--json", "visibility", "--jq", ".visibility")
    elif not known:
        raise Stop(f"Not uploaded: {full} already exists and was not made by GH.")
    if v.stdout.strip() != "PRIVATE":
        raise Stop(f"Not uploaded: {full} is not private. Uploading there would publish at once: check the commit in the clean folder and push it yourself.")


def ready_gitea(folder, t, repo, known):
    try:
        heads = git(folder, "ls-remote", t["address"])
    except (Stop, subprocess.TimeoutExpired):
        raise Stop(f"Not uploaded: could not open {t['address']}. Sign in to that server, create an empty private "
                   f"repository named {repo} there, and check this laptop can reach it.")
    if heads and not known:
        raise Stop(f"Not uploaded: {t['address']} already holds files that GH did not put there.")
    if open_to_anyone(t, repo) is not False:
        raise Stop("Not uploaded: that repository can be opened without signing in, or this could not be checked. Make it private first.")


def upload(app, s, st):
    folder = ROOT / app
    if not s["upload"]:
        return "Not uploaded: uploads are off for this app."
    if st.get("approved") != st.get("written") or st.get("approved_settings") != settings_id(app, s) or git(folder, "status", "--porcelain"):
        raise Stop("Not uploaded: the clean copy is not reviewed and committed.")
    t = target(s)
    known = t["address"] in st.get("uploaded", [])
    if t["type"] == "github":
        ready_github(t, s["repo"], s, known)
    else:
        ready_gitea(folder, t, s["repo"], known)
    if not known:       # noted before the push, so a push that breaks off can simply be run again
        st.setdefault("uploaded", []).append(t["address"])
        save(app, "state.json", st)
    git(folder, "push", "-q", t["address"], "main:main")
    if git(folder, "ls-remote", t["address"], "refs/heads/main").split()[0] != git(folder, "rev-parse", "HEAD"):
        raise Stop("The server does not show the version just uploaded. Check it by hand.")
    return f"Uploaded to {t['address']} " + ("(private)." if t["type"] == "github" else "(not open without sign-in; people with access on that server may see it).")


# ---------------------------------------------------------------- commands
def cmd_run(a):
    s, st = load(a.app)
    folder = untouched(a.app, st)
    files, origin, unused = build(a.app, s)
    new = {rel: sha(b) for rel, b in files.items()}
    old = st.get("written", {})
    added, removed = sorted(set(new) - set(old)), sorted(set(old) - set(new))
    changed = sorted(r for r in new if r in old and new[r] != old[r])
    print(f"GH {a.app} from {origin}: {len(new)} files; {len(added)} new, {len(changed)} changed, {len(removed)} removed")
    with tempfile.TemporaryDirectory(prefix="ghcopy-", ignore_cleanup_errors=True) as t:
        for part in ("scan", "test"):
            for rel, b in files.items():
                p = Path(t) / part / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b)
        found = scan(files, s, private_words()) + gitleaks(Path(t) / "scan")
        if found:
            raise Stop(f"{len(found)} possible private detail(s); nothing was updated:\n  " + "\n  ".join(found[:60]))
        n = app_tests(Path(t) / "test", s)
    print(f"Checks passed: private details, secret scanner, {n} app test(s)" + ("" if n else " (NO TEST SET: the copy may not work)"))
    folder.mkdir(parents=True, exist_ok=True)
    st["written"] = dict(old)
    for rel in removed:
        (folder / rel).unlink()
        st["written"].pop(rel)
    for rel in added + changed:
        p = folder / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(files[rel])
        st["written"][rel] = new[rel]
    st.update(time=datetime.now().isoformat(timespec="seconds"), origin=origin)
    save(a.app, "state.json", st)
    ok = st.get("approved", {})
    why = []
    if not ok:
        why.append("this copy has never been reviewed")
    else:
        if st.get("approved_settings") != settings_id(a.app, s):
            why.append("the settings changed")
        nf = [r for r in new if r not in ok]
        pics = [r for r in new if r in ok and new[r] != ok[r] and text(files[r]) is None]
        why += [f"new files: {', '.join(nf[:10])}"] if nf else []
        why += [f"changed pictures or fonts: {', '.join(pics[:10])}"] if pics else []
    if unused:
        why.append(f"replacement rule(s) {unused} no longer match anything")
    for label, rels in (("new", added), ("changed", changed), ("removed", removed)):
        for r in rels[:40]:
            print(f"  {label:8}{r}")
    if why:
        print(f"WAITING FOR REVIEW ({'; '.join(why)}). Look at {folder}, then approve. Nothing was committed or uploaded.")
        return 3
    st["approved"], st["approved_settings"] = new, settings_id(a.app, s)
    commit(a.app, st, f"Update {s['repo']}")
    save(a.app, "state.json", st)
    print(upload(a.app, s, st))
    return 0


def cmd_approve(a):
    s, st = load(a.app)
    folder = untouched(a.app, st)
    if not st.get("written"):
        raise Stop("There is no clean copy yet. Run GH first.")
    files, _, _ = build(a.app, s)
    if {r: sha(b) for r, b in files.items()} != st["written"]:
        raise Stop("The app or the settings changed since the last GH run. Run GH again, then review.")
    first = not (folder / ".git").exists()
    commit(a.app, st, f"Add {s['repo']}" if first else f"Update {s['repo']}")
    st["approved"], st["approved_settings"] = dict(st["written"]), settings_id(a.app, s)
    save(a.app, "state.json", st)
    print(f"Reviewed and committed on this laptop. {upload(a.app, s, st)}")


def cmd_switch(a):
    s, st = load(a.app)
    s["upload"] = a.cmd == "upload-on"
    where = f" to {target(s)['address']}" if s["upload"] else ""
    save(a.app, "settings.json", s)
    print(f"Uploads are {'on' if s['upload'] else 'off'} for {a.app}{where}. Nothing was uploaded.")


def cmd_list(_):
    for f in sorted((ROOT / "_settings").glob("*/settings.json")):
        s, st = load(f.parent.name)
        ready = bool(st.get("approved")) and st["approved"] == st.get("written") and st.get("approved_settings") == settings_id(f.parent.name, s)
        print(f"{f.parent.name}: from {s['from']}, goes to {s.get('location', 'github')} as {s['repo']}, uploads {'on' if s['upload'] else 'off'}, "
              f"{'reviewed' if ready else 'not reviewed'}, last run {st.get('time', 'never')}")


def main(argv=None):
    p = argparse.ArgumentParser(description="Clean, general copies of your projects for GitHub or Gitea, with personal details taken out.")
    sp = p.add_subparsers(dest="cmd", required=True)
    sp.add_parser("list")
    q = sp.add_parser("init"); q.add_argument("app"); q.add_argument("--from", dest="source", required=True); q.add_argument("--repo")
    for c in ("run", "approve", "upload-on", "upload-off"):
        sp.add_parser(c).add_argument("app")
    sp.add_parser("locations")
    q = sp.add_parser("location-add"); q.add_argument("name"); q.add_argument("--url", required=True); q.add_argument("--git")
    q.add_argument("--owner"); q.add_argument("--replace", action="store_true")
    sp.add_parser("location-default").add_argument("name")
    q = sp.add_parser("set-location"); q.add_argument("app"); q.add_argument("name"); q.add_argument("--owner")
    a = p.parse_args(argv)
    try:
        return {"list": cmd_list, "init": cmd_init, "run": cmd_run, "approve": cmd_approve, "locations": cmd_locations,
                "location-add": cmd_location_add, "location-default": cmd_location_default, "set-location": cmd_set_location}.get(a.cmd, cmd_switch)(a) or 0
    except Stop as e:
        print(f"STOPPED: {e}")
        return 1
    except subprocess.TimeoutExpired:
        print("STOPPED: a step took too long (network, sign-in or a test). Nothing more was done.")
        return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
