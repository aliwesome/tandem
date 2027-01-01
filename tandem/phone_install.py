"""Runs pocketnode's own guided setup without a terminal, reporting each step as a line of JSON.
Started by install.py as a separate process, so it can be stopped at any time."""
from __future__ import annotations

import argparse
import json
import sys

from pocketnode.provision import app as app_mod
from pocketnode.provision import setup

from . import phone_app
from .limits import folder


def emit(**kw):
    print("@" + json.dumps(kw), flush=True)


class NeedsPlatform(setup.Stop):
    pass


class Steps(setup.Setup):
    downloads = False

    def confirm(self, question):
        if "downloadPlatform" in question:
            if not self.downloads:
                raise NeedsPlatform("Xcode doesn't have its iOS platform yet. It is a download of several GB.")
            emit(detail="Downloading the iOS platform")
            return True
        return False  # the GPU shader tools: nothing this app runs needs them

    def toolchain(self):
        emit(step="mac")
        super().toolchain()

    def signing(self):
        emit(step="account")
        return super().signing()

    def phone(self):
        emit(step="phone")
        return super().phone()

    def packages(self):
        emit(step="build")
        super().packages()

    def launch(self, udid):
        emit(step="open")
        super().launch(udid)

    def acceptance(self, address):
        emit(step="test")
        return super().acceptance(address)

    def agents(self):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wifi", action="store_true")
    ap.add_argument("--downloads", action="store_true")
    ap.add_argument("--team")
    a = ap.parse_args()
    emit(step="mac")
    teams, _ = app_mod.xcode_teams()
    team = a.team or app_mod.config().get("team")
    if team not in teams:
        team = None
    if len(teams) > 1 and not team:
        emit(teams=teams)
        return 3
    app_mod.save_config(wifi=a.wifi)
    app_mod.SOURCE_DIR = phone_app.prepare(app_mod.SOURCE_DIR, folder() / "iphone-app")
    s = Steps(yes=True, team=team, skill=False, out=lambda t: emit(say=t))
    s.downloads = a.downloads
    try:
        return s.run()
    except Exception as e:  # noqa: BLE001
        emit(say=f"stopped: {type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
