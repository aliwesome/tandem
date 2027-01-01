<img src="tandem/web/icon.png" width="96" alt="Tandem icon">

# Tandem

Tandem lets a Mac hand Python work to an iPhone and shows what each one is doing. You decide how much of the iPhone it may use.

![Tandem sharing a job between a Mac and an iPhone](docs/screenshot.png)

The work runs through [PocketNode](https://github.com/umqadir/pocketnode). Tandem adds the Mac app, the live view, the limits and the guided iPhone install.

## What it does

- Splits a job between the Mac and iPhone, or brings the iPhone in only when the Mac is busy.
- Shows cores in use, temperature level, memory, traffic, delay, and why each task ran where it did.
- Limits cores at each temperature, memory, speed, data, delay, run time and rest breaks.
- **Safeguard** works out every limit from the two devices and the measured connection, and says why.
- Uses the cable first and Wi-Fi when the cable is out, if you allow it.
- Runs your own code: write a function `task(i)`.

## Requirements

- A Mac with Apple silicon and macOS 14 or later
- Xcode 26 or later, signed in to an Apple account (a free one works)
- An iPhone with iOS 26 or later, Developer Mode on, and a cable

There is also a demo iPhone that runs on the Mac, so you can try Tandem without Xcode or a phone. It needs [uv](https://docs.astral.sh/uv/).

## Build and run

```sh
bash scripts/build.sh
open dist/Tandem.app
```

The first start downloads its own Python environment.

To put the app on the iPhone, choose **Install on iPhone** and follow the steps. The QR code opens a page on the iPhone that starts the install from the Mac. With a free Apple account the app stops opening after 7 days; install it again to renew it.

## Good to know

- iOS reports four temperature levels, not degrees, and picks which cores are used.
- Lowering a limit holds back new tasks. Running tasks finish, unless the time limit stops them.
- The iPhone's memory isn't added to the Mac's. Each task uses the memory of the device it runs on.
- Keep Tandem open on the iPhone while it works.
- Wi-Fi traffic is authenticated but not encrypted. Use it only on a network you trust.
- Short jobs often finish before sharing them pays off.

Settings are in `~/Library/Application Support/Tandem`, and the log is `~/Library/Logs/Tandem.log`.

## Development

```sh
uv venv --python 3.13
uv pip install -r requirements.txt pytest
.venv/bin/python -m pytest
.venv/bin/python -m tandem --demo --browser
```

Tandem reads a few PocketNode internals, so its version is pinned in `requirements.txt`.

## License

[MIT](LICENSE). The iPhone app is PocketNode's, built with Tandem's name, icon and screen. Its licence is in [tandem/ios/PocketNode-LICENSE](tandem/ios/PocketNode-LICENSE).
