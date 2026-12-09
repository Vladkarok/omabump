"""The apps-watch part of tests/run: .github/scripts/apps-watch against a
source file and an apps.json of its own, so nothing reaches the network."""

import json
import os

from tap import ROOT, Checks, run, scratch

SCRIPT = os.path.join(ROOT, ".github", "scripts", "apps-watch")


class AppsWatch(Checks):
    def setUp(self):
        self.dir = os.path.join(scratch(), "apps-watch")
        os.makedirs(self.dir, exist_ok=True)
        self.apps = os.path.join(self.dir, "apps.json")
        self.source = os.path.join(self.dir, "source")
        self.menu = os.path.join(self.dir, "menu.jsonc")
        self.pkgbuilds = os.path.join(self.dir, "pkgbuilds")

    def write(self, path, text):
        with open(path, "w") as f:
            f.write(text)

    def write_apps(self, apps):
        self.write(self.apps, json.dumps(apps))

    def watch(self, **extra_env):
        env = {"APPS_WATCH_SOURCE": self.source, "APPS_WATCH_APPS": self.apps}
        env.update(extra_env)
        return run([SCRIPT], env=env, cwd=self.dir)

    def test_watch(self):
        apps = [{"pkg": "claude-code", "source": "repo", "section": "cli"},
                {"pkg": "cursor-cli", "source": "vendor-pkg", "section": "cli"},
                {"pkg": "mise:old", "source": "mise", "section": "cli", "tool": "old"},
                {"pkg": "claude-desktop", "source": "repo"}]
        self.write_apps(apps)
        listed = '#!/bin/bash\ncase "$agent" in\n  claude) package=claude-code ;;\n  cursor-agent) package=cursor-cli ;;\nesac\n'
        self.write(self.source, listed)
        r = self.watch()
        self.same("apps-watch: every package present is no news", (0, ""), (r.rc, r.out))

        self.write(self.source, listed + "  codex) package=openai-codex ;;\n")
        r = self.watch()
        self.same("apps-watch: a package missing from apps.json is news", 3, r.rc)
        self.check("apps-watch: the report names it", "`openai-codex`" in r.out, r.out)

        apps.append({"pkg": "gone-cli", "source": "repo", "section": "cli"})
        self.write_apps(apps)
        r = self.watch()
        self.same("apps-watch: beside a missing package, a CLI entry Omarchy does not name is listed", 3, r.rc)
        self.check("apps-watch: by its pkg", "`gone-cli`" in r.out, r.out)
        self.refuse("apps-watch: a mise CLI entry is not listed", "mise:old" in r.out, r.out)
        apps.append({"pkg": "openai-codex", "source": "repo", "section": "cli"})
        self.write_apps(apps)
        r = self.watch()
        self.same("apps-watch: alone, such an entry is no news (Pi is in no list of Omarchy's)", (0, ""), (r.rc, r.out))

        self.write(self.source, "#!/bin/bash\ninstall_agents() { :; }\n")
        r = self.watch()
        self.same("apps-watch: a source with no map lines is news", 3, r.rc)
        self.check("apps-watch: it says the list moved or changed shape", "moved or changed shape" in r.out, r.out)

        ran = os.path.join(self.dir, "ran")
        self.write(self.source, f"  x) package=$(touch {ran}) ;;\n  y) package=bad;touch ;;\n  Z) package=upper ;;\n")
        r = self.watch()
        self.same("apps-watch: lines of another shape are not accepted", 3, r.rc)
        self.check("apps-watch: and count as no list", "moved or changed shape" in r.out, r.out)
        self.refuse("apps-watch: and nothing in them ran", os.path.exists(ran))
        self.refuse("apps-watch: and none is named as a package", any(w in r.out for w in ("upper", "bad", "touch")), r.out)

        self.write(self.source, f"  claude) package=claude-code ;;\n  x) package=$(touch {ran}) ;;\n")
        r = self.watch()
        self.same("apps-watch: a hostile line beside a good one is left out, the rest read, and nothing is missing",
                  (0, ""), (r.rc, r.out))
        self.refuse("apps-watch: and still did not run", os.path.exists(ran))

        # An apps.json it cannot read, or not a list of entries: an error,
        # never a report of every package missing.
        self.write(self.source, "  claude) package=claude-code ;;\n")
        self.write(self.apps, '[{"pkg": "claude-code"')
        r = self.watch()
        self.same("apps-watch: a malformed apps.json is an error, said so",
                  (1, f"apps-watch: {self.apps} is not a JSON array of objects"), (r.rc, r.out))
        self.write(self.apps, '{"pkg": "claude-code"}')
        self.same("apps-watch: an apps.json that is no list is an error", 1, self.watch().rc)
        self.write(self.apps, '["claude-code"]')
        self.same("apps-watch: a list of other than entries is an error", 1, self.watch().rc)
        self.write_apps(apps)
        r = self.watch()
        self.same("apps-watch: the good file again: no news", (0, ""), (r.rc, r.out))

    def test_desktop_menu_and_promoted_recipes(self):
        apps = [
            {"pkg": "claude-code", "source": "repo", "section": "cli"},
            {"pkg": "claude-desktop", "source": "repo"},
            {"pkg": "t3code-bin", "source": "repo", "appImage": "~/.local/share/t3code/T3-Code.AppImage"},
            {"pkg": "herdr-app", "source": "repo"},
            {"pkg": "antigravity", "source": "indicator", "installed": ["antigravity", "antigravity-appimage"]},
            {"pkg": "zcode", "source": "vendor-pkg"},
            {"pkg": "mise:foo", "source": "mise", "section": "cli", "tool": "foo"},
        ]
        self.write_apps(apps)
        self.write(self.source, "  claude) package=claude-code ;;\n")
        menu = (
            '  "install.ai.desktop.claude": {"disabled":"omarchy-pkg-present claude-desktop"},\n'
            '  "install.ai.desktop.t3-code": {"disabled":"[[ -f \\"$HOME/.local/share/t3code/T3-Code.AppImage\\" ]]"},\n'
            '  "install.ai.desktop.herdr": {"disabled":"[[ -f \\"$HOME/.local/share/herdr-app/herdr-app\\" ]]"},\n'
        )
        self.write(self.menu, menu)
        self.write(self.pkgbuilds, "claude-desktop\nherdr-app\nt3code-bin\n")
        r = self.watch(APPS_WATCH_MENU=self.menu, APPS_WATCH_PKGBUILDS=self.pkgbuilds)
        self.same("apps-watch: desktop menu and pkgbuilds in sync is no news", (0, ""), (r.rc, r.out))

        # A new desktop app appears in Omarchy's menu.
        self.write(self.menu, menu + '  "install.ai.desktop.amp": {"disabled":"omarchy-pkg-present amp-desktop-bin"},\n')
        r = self.watch(APPS_WATCH_MENU=self.menu, APPS_WATCH_PKGBUILDS=self.pkgbuilds)
        self.same("apps-watch: a missing desktop app is news", 3, r.rc)
        self.check("apps-watch: desktop report names the missing package", "`amp-desktop-bin`" in r.out, r.out)

        # An indicator entry now has a recipe in omarchy-pkgs.
        self.write(self.menu, menu)
        self.write(self.pkgbuilds, "claude-desktop\nantigravity\n")
        r = self.watch(APPS_WATCH_MENU=self.menu, APPS_WATCH_PKGBUILDS=self.pkgbuilds)
        self.same("apps-watch: an indicator now in omarchy-pkgs is news", 3, r.rc)
        self.check("apps-watch: promoted report names antigravity", "`antigravity`" in r.out, r.out)
        self.refuse("apps-watch: mise or repo entries are not reported as promoted", "mise:foo" in r.out, r.out)

        # Menu moved or changed shape (no install.ai.desktop.* entries).
        self.write(self.menu, '{"install.other": {}}\n')
        self.write(self.pkgbuilds, "claude-desktop\n")
        r = self.watch(APPS_WATCH_MENU=self.menu, APPS_WATCH_PKGBUILDS=self.pkgbuilds)
        self.same("apps-watch: menu with no desktop AI entries is news", 3, r.rc)
        self.check("apps-watch: says desktop menu moved or changed shape", "moved or changed shape" in r.out, r.out)
