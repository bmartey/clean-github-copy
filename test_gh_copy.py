"""Tests for gh_copy.py. Everything runs in a temporary folder with a pretend GitHub: python test_gh_copy.py"""
import contextlib, hashlib, io, json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace as R
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).parent))
import gh_copy as g

REAL_GIT, REAL_LEAKS = g.git, g.gitleaks


def setattr_all(keep):
    g.ROOT, g.PIPE, g.REGISTRY, g.GITHUB, g.LOCAL = keep


def scanner_ready():
    if shutil.which("gitleaks"):
        return True
    return bool(shutil.which("docker")) and subprocess.run(["docker", "image", "inspect", g.GITLEAKS], capture_output=True).returncode == 0


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.t.cleanup)
        r = Path(self.t.name)
        keep = g.ROOT, g.PIPE, g.REGISTRY, g.GITHUB, g.LOCAL
        self.addCleanup(lambda: setattr_all(keep))
        g.ROOT, g.PIPE, g.REGISTRY = r / "_github", r / "pipe", r / "apps.json"
        g.GITHUB, g.LOCAL = {**g.GITHUB, "owner": ""}, {}      # never this computer's own settings
        self.app, self.remote = r / "app", r / "remote.git"
        self.app.mkdir()
        (self.app / "main.py").write_text("print('Acme desk')\n")
        (self.app / ".env").write_text("PASSWORD=real-one-123\n")
        (self.app / "data.sqlite").write_text("x")
        (self.app / "logo.png").write_bytes(b"\x89PNG\0one")
        self.visibility, self.exists, self.calls, self.sent = "PRIVATE", False, [], []
        g.gh, g.git, g.gitleaks = self.gh, self.git, lambda folder: []
        self.assertEqual(self.go("init", "demo", "--from", str(self.app)), 0)
        (g.ROOT / "_settings/private-words.txt").write_text("XYZ\nAcme\n")
        self.set(include=["**/*"], replace=[{"find": "Acme", "with": "Example"}], test=["python main.py | grep -q Example"])

    def gh(self, *a):
        self.calls.append(a)
        if a[0] == "api":
            return R(returncode=0, stdout="123\n", stderr="")
        if a[1] == "create":
            self.assertIn("--private", a)
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True)
            self.exists = True
            return R(returncode=0, stdout="", stderr="")
        return R(returncode=0, stdout=self.visibility, stderr="") if self.exists else R(returncode=1, stdout="", stderr="Could not resolve to a Repository")

    def git(self, folder, *a):
        if a[0] in ("push", "ls-remote"):   # send uploads to the pretend GitHub
            self.sent.append(next(x for x in a if "://" in x))
            a = tuple(str(self.remote) if "://" in x else x for x in a)
        return REAL_GIT(folder, *a)

    def go(self, *a):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = g.main(list(a))
        self.out = out.getvalue()
        return code

    def set(self, **k):
        s, _ = g.load("demo"); s.update(k); g.save("demo", "settings.json", s)

    def clean(self, rel="main.py"): return (g.ROOT / "demo" / rel)
    def pushed(self): return subprocess.run(["git", "-C", str(self.remote), "rev-list", "--count", "main"], capture_output=True, text=True).stdout.strip()


class Flow(Base):
    def test_first_run_waits_and_leaves_secrets_out(self):
        self.assertEqual(self.go("run", "demo"), 3, self.out)
        self.assertEqual(sorted(g.on_disk(g.ROOT / "demo")), ["logo.png", "main.py"])
        self.assertIn("Example", self.clean().read_text())
        self.assertIn("Acme", (self.app / "main.py").read_text())
        self.assertFalse((g.ROOT / "demo/.git").exists())
        self.assertIn("denied", (g.ROOT / ".htaccess").read_text())

    def test_uploads_off_by_default(self):
        self.go("run", "demo")
        self.assertEqual(self.go("approve", "demo"), 0, self.out)
        self.assertIn("uploads are off", self.out)
        self.assertFalse(self.exists)

    def test_upload_then_small_update(self):
        self.go("run", "demo"); self.go("upload-on", "demo")
        self.assertFalse(self.exists)
        self.assertEqual(self.go("approve", "demo"), 0, self.out)
        self.assertEqual(self.pushed(), "1")
        who = REAL_GIT(g.ROOT / "demo", "log", "-1", "--format=%ae %B")
        self.assertIn("123+123@users.noreply.github.com", who)
        (self.app / "main.py").write_text("print('Acme desk 2')\n")
        self.assertEqual(self.go("run", "demo"), 0, self.out)
        self.assertEqual(self.pushed(), "2")
        self.assertEqual(self.go("run", "demo"), 0, self.out)
        self.assertEqual(self.pushed(), "2")

    def test_new_file_picture_and_rule_wait_for_review(self):
        self.go("run", "demo"); self.go("upload-on", "demo"); self.go("approve", "demo")
        (self.app / "new.py").write_text("x = 1\n")
        self.assertEqual(self.go("run", "demo"), 3); self.assertIn("new files: new.py", self.out)
        self.assertEqual(self.go("run", "demo"), 3, "a second run must not slip past review")
        self.assertEqual(self.pushed(), "1")
        self.go("approve", "demo"); self.assertEqual(self.pushed(), "2")
        (self.app / "logo.png").write_bytes(b"\x89PNG\0two")
        self.assertEqual(self.go("run", "demo"), 3); self.assertIn("pictures", self.out)
        self.go("approve", "demo")
        self.set(exclude=["new.py"])
        self.assertEqual(self.go("run", "demo"), 3); self.assertIn("settings changed", self.out)
        self.assertFalse(self.clean("new.py").exists())

    def test_public_repository_is_refused(self):
        self.go("run", "demo"); self.go("upload-on", "demo"); self.go("approve", "demo")
        self.visibility = "PUBLIC"
        (self.app / "main.py").write_text("print('Acme desk 3')\n")
        self.assertEqual(self.go("run", "demo"), 1); self.assertIn("not private", self.out)
        self.assertEqual(self.pushed(), "1")

    def test_foreign_repository_is_refused(self):
        self.exists = True
        self.go("run", "demo"); self.go("upload-on", "demo")
        self.assertEqual(self.go("approve", "demo"), 1); self.assertIn("not made by GH", self.out)

    def test_private_details_stop_it_without_showing_values(self):
        self.go("run", "demo"); before = self.clean().read_text()
        bad = {"word": "# for XYZ staff", "joined": "xyzLogo = 1", "address": "h = '10.1.2.3'", "mail": "m = 'jo@corp.org'",
               "secret": "password = 'hunter2hunter2'", "path": r"p = 'C:\Users\jo'"}
        for name, line in bad.items():
            with self.subTest(name):
                (self.app / "main.py").write_text(f"print('Acme desk')\n{line}\n")
                self.assertEqual(self.go("run", "demo"), 1); self.assertIn("main.py:2", self.out)
                self.assertNotIn("hunter2", self.out)
                self.assertEqual(self.clean().read_text(), before)

    def test_env_example_and_overlay_are_checked(self):
        (self.app / ".env.example").write_text("APP_SECRET=replace-me\nDB_PASSWORD=Tr0ub4dor\n")
        self.assertEqual(self.go("run", "demo"), 1); self.assertIn("DB_PASSWORD has a real-looking value", self.out)
        self.assertNotIn("Tr0ub", self.out)
        (self.app / ".env.example").unlink()
        (g.home("demo") / "files/site.key").write_text("k")
        self.assertEqual(self.go("run", "demo"), 1); self.assertIn("must not be shared", self.out)

    def test_hand_edits_are_kept(self):
        self.go("run", "demo"); self.clean().write_text("mine")
        self.assertEqual(self.go("run", "demo"), 1); self.assertEqual(self.clean().read_text(), "mine")
        self.assertEqual(self.go("approve", "demo"), 1)

    def test_failing_app_test_and_missing_words_stop_it(self):
        self.set(test=["exit 1"])
        self.assertEqual(self.go("run", "demo"), 1); self.assertFalse(self.clean().exists())
        self.set(test=[]); (g.ROOT / "_settings/private-words.txt").write_text("# none\n")
        self.assertEqual(self.go("run", "demo"), 1)

    def test_approve_needs_the_version_that_was_checked(self):
        self.go("run", "demo"); (self.app / "main.py").write_text("print('Acme later')\n")
        self.assertEqual(self.go("approve", "demo"), 1); self.assertIn("Run GH again", self.out)

    def test_include_names_only_the_exact_place(self):
        (self.app / "home").mkdir(); (self.app / "home/main.py").write_text("ip = '192.168.1.9'")
        self.set(include=["main.py"])
        self.assertEqual(self.go("run", "demo"), 3, self.out)
        self.assertEqual(list(g.on_disk(g.ROOT / "demo")), ["main.py"])

    def test_unsafe_name(self):
        self.assertEqual(self.go("run", "../x"), 1)


class FromCO(Base):
    def test_only_the_co_version(self):
        self.assertEqual(self.go("init", "svc", "--from", "co"), 0)
        s, _ = g.load("svc"); s["replace"] = [{"find": "Acme", "with": "Example"}]; g.save("svc", "settings.json", s)
        self.assertEqual(self.go("run", "svc"), 1); self.assertIn("no CO yet", self.out)
        dev, live = Path(self.t.name) / "dev", Path(self.t.name) / "live"
        for d in (dev, live): d.mkdir()
        (dev / "a.py").write_text("dev version"); (live / "a.py").write_text("live version"); (live / "extra.py").write_text("Acme")
        (dev / "release.json").write_text(json.dumps({"live": str(live)}))
        g.REGISTRY.write_text(json.dumps({"svc": str(dev)})); (g.PIPE / "svc").mkdir(parents=True)
        h = hashlib.sha256((live / "a.py").read_bytes()).hexdigest()
        (g.PIPE / "svc/state.json").write_text(json.dumps({"co": {"time": "t", "files": {"a.py": h}}}))
        self.assertEqual(self.go("run", "svc"), 3, self.out)
        self.assertEqual((g.ROOT / "svc/a.py").read_text(), "live version")
        self.assertFalse((g.ROOT / "svc/extra.py").exists())
        (live / "a.py").write_text("edited")
        self.assertEqual(self.go("run", "svc"), 1); self.assertIn("no longer matches", self.out)


    def two_versions(self, docker_in):
        """An app released as main and public_html; docker_in names the ones that hold a Dockerfile."""
        dev, r = Path(self.t.name) / "dev", Path(self.t.name)
        dev.mkdir(); (g.PIPE / "svc").mkdir(parents=True); state = {}
        for v in ("main", "public_html"):
            (r / v).mkdir(); (r / v / "a.py").write_text(f"{v} version")
            if v in docker_in: (r / v / "Dockerfile.prod").write_text("FROM x")
            rec = {"time": "t", "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (r / v).iterdir()}}
            if v == "main": state["co"] = rec
            else: state["co_extra"] = {v: rec}
        (dev / "release.json").write_text(json.dumps({"live": str(r / "main"), "live_extra": [{"name": "public_html", "live": str(r / "public_html")}]}))
        g.REGISTRY.write_text(json.dumps({"svc": str(dev)})); (g.PIPE / "svc/state.json").write_text(json.dumps(state))
        self.go("init", "svc", "--from", "co")
        return self.go("run", "svc")

    def test_docker_version_is_used_when_it_is_the_main_one(self):
        self.assertEqual(self.two_versions(["main"]), 3, self.out)
        self.assertEqual((g.ROOT / "svc/a.py").read_text(), "main version")

    def test_docker_version_is_used_when_it_is_the_extra_one(self):
        self.assertEqual(self.two_versions(["public_html"]), 3, self.out)
        self.assertEqual((g.ROOT / "svc/a.py").read_text(), "public_html version")

    def test_no_docker_version_among_several_stops(self):
        self.assertEqual(self.two_versions([]), 1); self.assertIn("always uses the Docker version", self.out)


class Places(Base):
    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True)
        self.open = False
        keep = g.open_to_anyone; self.addCleanup(setattr, g, "open_to_anyone", keep)
        g.open_to_anyone = lambda t, repo: self.open
        self.assertEqual(self.go("location-add", "office", "--url", "https://git.example.org", "--git", "ssh://git@git.example.org:2222"), 0, self.out)

    def ready(self):
        self.go("run", "demo"); self.go("approve", "demo"); self.go("upload-on", "demo")

    def test_gitea_upload_and_update(self):
        self.assertEqual(self.go("set-location", "demo", "office"), 1); self.assertIn("needs the account", self.out)
        self.assertEqual(self.go("set-location", "demo", "office", "--owner", "team"), 0, self.out)
        self.ready()
        self.assertEqual(self.go("run", "demo"), 0, self.out)
        self.assertEqual(set(self.sent), {"ssh://git@git.example.org:2222/team/demo.git"})
        self.assertEqual(self.pushed(), "1")
        self.assertFalse([c for c in self.calls if c[0] == "repo"], "GitHub must not be touched")
        (self.app / "main.py").write_text("print('Acme 2')\n")
        self.assertEqual(self.go("run", "demo"), 0, self.out); self.assertEqual(self.pushed(), "2")

    def test_gitea_open_unknown_or_used_repository_is_refused(self):
        self.go("set-location", "demo", "office", "--owner", "team"); self.ready()
        for state in (True, None):
            self.open = state
            self.assertEqual(self.go("run", "demo"), 1); self.assertIn("without signing in", self.out)
        self.open = False
        work = Path(self.t.name) / "w"; subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
        REAL_GIT(work, "-c", "user.name=x", "-c", "user.email=x@y", "commit", "-q", "--allow-empty", "-m", "theirs")
        REAL_GIT(work, "push", "-q", str(self.remote), "main")
        self.assertEqual(self.go("run", "demo"), 1); self.assertIn("already holds files", self.out)
        self.assertEqual(self.pushed(), "1")

    def test_gitea_unreachable(self):
        self.go("set-location", "demo", "office", "--owner", "team"); self.ready()
        self.remote = Path(self.t.name) / "missing.git"
        self.assertEqual(self.go("run", "demo"), 1); self.assertIn("could not open", self.out)

    def test_moving_asks_again_and_default_only_affects_new_apps(self):
        self.go("upload-on", "demo")
        self.go("set-location", "demo", "office", "--owner", "team")
        self.assertFalse(g.load("demo")[0]["upload"])
        self.go("set-location", "demo", "github")
        self.assertNotIn("owner", g.load("demo")[0])
        self.assertEqual(self.go("location-default", "office"), 0)
        self.go("init", "second", "--from", str(self.app))
        self.assertEqual((g.load("demo")[0]["location"], g.load("second")[0]["location"]), ("github", "office"))

    def test_changed_address_turns_uploads_off(self):
        self.go("set-location", "demo", "office", "--owner", "team"); self.go("upload-on", "demo")
        self.assertEqual(self.go("location-add", "office", "--url", "https://other.example.org"), 1)
        self.assertEqual(self.go("location-add", "office", "--url", "https://other.example.org", "--replace"), 0, self.out)
        self.assertFalse(g.load("demo")[0]["upload"])

    def test_bad_addresses(self):
        for u in ("http://git.example.org", "https://me:pw@git.example.org", "file:///c/x", "https://"):
            self.assertEqual(self.go("location-add", "x", "--url", u), 1, u)
        self.assertEqual(self.go("location-add", "x", "--url", "https://a.example.org", "--git", "ssh://git@b.example.org"), 1)
        self.assertEqual(self.go("location-add", "github", "--url", "https://a.example.org", "--replace"), 1)
        self.assertEqual(self.go("set-location", "demo", "nowhere"), 1)


class DockerFolder(Base):
    def test_folder_with_a_docker_version_must_include_it(self):
        (self.app / "docker").mkdir(); (self.app / "docker/Dockerfile").write_text("FROM x")
        self.set(include=["main.py"])
        self.assertEqual(self.go("run", "demo"), 1); self.assertIn("always uses the Docker version", self.out)
        self.set(include=["main.py", "docker/*"])
        self.assertEqual(self.go("run", "demo"), 3, self.out)

    def test_docker_rule_can_be_turned_off(self):
        (self.app / "docker").mkdir(); (self.app / "docker/Dockerfile").write_text("FROM x")
        self.set(include=["main.py"], docker_version=False)
        self.assertEqual(self.go("run", "demo"), 3, self.out)
        self.assertFalse(self.clean("docker/Dockerfile").exists())


class General(Base):
    def test_settings_come_from_the_environment_then_the_local_file(self):
        g.LOCAL = {"owner": "from-file"}
        self.assertEqual(g.setting("GH_COPY_TEST_OWNER", "owner", "default"), "from-file")
        os.environ["GH_COPY_TEST_OWNER"] = "from-env"; self.addCleanup(os.environ.pop, "GH_COPY_TEST_OWNER", None)
        self.assertEqual(g.setting("GH_COPY_TEST_OWNER", "owner", "default"), "from-env")
        g.LOCAL = {}; os.environ.pop("GH_COPY_TEST_OWNER")
        self.assertEqual(g.setting("GH_COPY_TEST_OWNER", "owner", "default"), "default")

    def test_owner_is_the_signed_in_account_unless_set(self):
        s, _ = g.load("demo")
        self.assertIn("github.com/123/demo.git", g.target(s)["address"])
        s["owner"] = "team"; self.assertIn("github.com/team/demo.git", g.target(s)["address"])

    def test_init_starts_the_private_words_file_and_waits_for_words(self):
        (g.ROOT / "_settings/private-words.txt").unlink()
        self.assertEqual(self.go("init", "second", "--from", str(self.app)), 0); self.assertIn("private words", self.out)
        self.assertIn("#", (g.ROOT / "_settings/private-words.txt").read_text())
        self.assertEqual(self.go("run", "demo"), 1); self.assertIn("No private words", self.out)

    def test_local_settings_files_are_never_shared(self):
        (self.app / "gh_copy.local.json").write_text("{}")
        self.go("run", "demo"); self.assertFalse(self.clean("gh_copy.local.json").exists())

    def test_missing_bash_is_explained(self):
        keep = g.find_bash; self.addCleanup(setattr, g, "find_bash", keep); g.find_bash = lambda: None
        self.assertEqual(self.go("run", "demo"), 1); self.assertIn("Bash was not found", self.out)


@unittest.skipUnless(scanner_ready(), "needs gitleaks, or Docker with the gitleaks image")
class Scanner(Base):
    def test_real_scanner_finds_a_planted_key_and_fails_closed(self):
        g.gitleaks = REAL_LEAKS
        self.assertEqual(self.go("run", "demo"), 3, self.out)
        key = "gh" + "p_" + "aB3dE5fG7hJ9kL1mN3pQ5rS7tU9vW1xY3zA5"
        (self.app / "main.py").write_text(f"print('Acme')\nk = f('{key}')\n")
        self.assertEqual(self.go("run", "demo"), 1); self.assertIn("main.py:2: possible secret", self.out)
        self.assertNotIn(key, self.out)
        g.GITLEAKS, keep = "no-such-image:0", g.GITLEAKS
        self.addCleanup(setattr, g, "GITLEAKS", keep)
        os.environ["GH_COPY_GITLEAKS"] = str(Path(self.t.name) / "no-such-gitleaks")
        self.addCleanup(os.environ.pop, "GH_COPY_GITLEAKS", None)
        (self.app / "main.py").write_text("print('Acme')\n")
        self.assertEqual(self.go("run", "demo"), 1); self.assertIn("did not run", self.out)


if __name__ == "__main__":
    unittest.main()
