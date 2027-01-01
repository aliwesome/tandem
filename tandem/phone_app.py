"""The iPhone app's own name, icon and screen. The app is PocketNode's (MIT licence); this copies its
sources and changes only how it looks. Each change must match exactly, so a different PocketNode
version stops here with a clear message instead of producing a half-changed app."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

NAME = "Tandem"
HERE = Path(__file__).parent / "ios"

ROWS = '''
// One row per status line, each with its own symbol.
static NSAttributedString *TandemRows(NSString *status) {
    NSDictionary<NSString *, NSString *> *symbols = @{
        @"Mac": @"laptopcomputer", @"Python": @"chevron.left.forwardslash.chevron.right", @"Tasks": @"bolt.fill",
        @"Temperature": @"thermometer.medium", @"Memory": @"memorychip", @"Stored": @"internaldrive"};
    NSArray<NSArray<NSString *> *> *words = @[
        @[@"running ", @"Tasks running "], @[@"  done ", @", done "], @[@"thermal nominal", @"Temperature: cool"],
        @[@"thermal fair", @"Temperature: warm"], @[@"thermal serious", @"Temperature: hot"],
        @[@"thermal critical", @"Temperature: too hot"], @[@"  low power False", @""],
        @[@"  low power True", @", Low Power Mode"], @[@"memory available", @"Memory it may use:"],
        @[@"cache ", @"Stored inputs: "], @[@"  slots ", @", cores "]];
    NSMutableAttributedString *out = [NSMutableAttributedString new];
    UIFont *font = [UIFont systemFontOfSize:17];
    UIColor *ink = [UIColor colorWithWhite:0.62 alpha:1];
    UIColor *tint = [UIColor colorWithRed:1.0 green:0.49 blue:0.23 alpha:1];
    UIImageSymbolConfiguration *size = [UIImageSymbolConfiguration configurationWithPointSize:16];
    NSMutableParagraphStyle *para = [NSMutableParagraphStyle new];
    para.paragraphSpacing = 12;
    para.headIndent = 36;
    para.tabStops = @[[[NSTextTab alloc] initWithTextAlignment:NSTextAlignmentLeft location:36 options:@{}]];
    for (NSString *raw in [status componentsSeparatedByString:@"\\n"]) {
        NSString *line = raw;
        for (NSArray<NSString *> *w in words) line = [line stringByReplacingOccurrencesOfString:w[0] withString:w[1]];
        NSString *first = [line componentsSeparatedByCharactersInSet:[NSCharacterSet characterSetWithCharactersInString:@" :"]].firstObject;
        NSTextAttachment *icon = [NSTextAttachment new];
        icon.image = [[UIImage systemImageNamed:(symbols[first] ?: @"clock") withConfiguration:size]
            imageWithTintColor:tint renderingMode:UIImageRenderingModeAlwaysOriginal];
        if (out.length) [out appendAttributedString:[[NSAttributedString alloc] initWithString:@"\\n"]];
        [out appendAttributedString:[NSAttributedString attributedStringWithAttachment:icon]];
        [out appendAttributedString:[[NSAttributedString alloc] initWithString:[@"\\t" stringByAppendingString:line]]];
    }
    [out addAttributes:@{NSFontAttributeName: font, NSForegroundColorAttributeName: ink, NSParagraphStyleAttributeName: para}
                 range:NSMakeRange(0, out.length)];
    return out;
}

'''


def swap(path, pairs):
    text = path.read_text()
    for old, new in pairs:
        if old not in text:
            raise RuntimeError(f"PocketNode's {path.name} isn't the version Tandem was made for")
        text = text.replace(old, new)
    path.write_text(text)


def prepare(source: Path, dest: Path) -> Path:
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(source, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    swap(dest / "App/Info.plist", [
        ("<key>CFBundleDisplayName</key><string>pocketnode</string>",
         f"<key>CFBundleDisplayName</key><string>{NAME}</string>"),
        ("<string>pocketnode accepts work from your Mac over the local network as well as USB.</string>",
         f"<string>{NAME} takes work from your Mac over Wi-Fi when you allow it.</string>")])
    swap(dest / "App/AppDelegate.m", [
        ("@implementation AppDelegate", ROWS + "@implementation AppDelegate"),
        ('title.text = @"pocketnode";', f'title.text = @"{NAME}";'),
        ("title.textColor = [UIColor colorWithWhite:0.55 alpha:1];",
         "title.textColor = [UIColor colorWithWhite:0.85 alpha:1];\n"
         '    UIImageView *mark = [[UIImageView alloc] initWithImage:[UIImage imageNamed:@"Mark"]];\n'
         "    mark.contentMode = UIViewContentModeScaleAspectFit;\n"
         "    [NSLayoutConstraint activateConstraints:@[[mark.widthAnchor constraintEqualToConstant:84], "
         "[mark.heightAnchor constraintEqualToConstant:60]]];"),
        ("initWithArrangedSubviews:@[title,", "initWithArrangedSubviews:@[mark, title,"),
        ("self.statusLabel.text = s;", "self.statusLabel.attributedText = TandemRows(s);"),
        ('updateTitle:@"pocketnode"', f'updateTitle:@"{NAME}"'),
        ('title:@"pocketnode" subtitle', f'title:@"{NAME}" subtitle')])
    swap(dest / "project.yml", [
        ("        INFOPLIST_FILE: App/Info.plist\n",
         "        INFOPLIST_FILE: App/Info.plist\n        ASSETCATALOG_COMPILER_APPICON_NAME: AppIcon\n")])
    info = {"info": {"author": "xcode", "version": 1}}
    assets = dest / "App/Assets.xcassets"
    for name, kind, file, image in (
            ("AppIcon", "appiconset", "AppIcon.png", {"platform": "ios", "size": "1024x1024"}),
            ("Mark", "imageset", "Mark.png", {})):
        d = assets / f"{name}.{kind}"
        d.mkdir(parents=True)
        shutil.copy2(HERE / file, d / file)
        (d / "Contents.json").write_text(json.dumps({"images": [{"filename": file, "idiom": "universal", **image}], **info}))
    (assets / "Contents.json").write_text(json.dumps(info))
    return dest
