from pathlib import Path

import pocketnode

from tandem.phone_app import prepare


def test_iphone_app_gets_its_name_icon_and_screen(tmp_path):
    app = prepare(Path(pocketnode.__file__).parent / "ios", tmp_path / "ios")
    assert "<string>Tandem</string>" in (app / "App/Info.plist").read_text()
    assert "TandemRows(s)" in (app / "App/AppDelegate.m").read_text()
    assert (app / "App/Assets.xcassets/AppIcon.appiconset/AppIcon.png").exists()
