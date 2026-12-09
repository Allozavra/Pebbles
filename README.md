# Pebbles 🐸

> **WIP pet project** — a tiny, lightweight, always-on desktop frog pond widget for Windows.

Pebbles lives quietly in the corner of your desktop: frogs breathe, sleep, hop around the pond, react to your cursor according to their personality, and the pond water shifts colors with the real time of day.

## Features (WIP)

- **Lightweight & transparent desktop widget** — built with pure Python (`Tkinter` + `Pillow`), no heavy game engine.
- **Procedural pixel-art frogs** — assembled on the fly from modular Aseprite layers (`Body`, 3-channel `Color` stencil, `Eyes`, `Mouth`, `Mutation`) with harmonious HSV palettes (monochrome, dyad, triad across dark, pastel, muted, and vivid moods).
- **Random frog personalities** — `curious` (hops toward cursor), `shy` (hops away), `chill`, `hyper`, and `sleepy` (frequently curls up and sleeps).
- **Tactile interactions** — squish a frog with a click, drag-and-drop it around the pond, click the water for ripples, or drag the water to move the widget.
- **Time-of-day atmosphere** — pond colors smoothly follow your system clock, with daytime sun glints, dawn/sunset sun reflections, night star reflections, rare shooting stars, and fireflies.
- **Rain mode** — toggleable rain splashes (`Right-click → Toggle Rain`).

## Project structure

```text
Pebbles/
├── art/              # Aseprite source files (frog.aseprite, pond.aseprite)
├── assets/           # Exported modular PNG sprites (frog/, pond/)
├── src/
│   └── pebbles.py    # Main desktop widget
├── run_pebbles.bat   # Double-click launcher for Windows (no console)
├── requirements.txt
└── LICENSE
```

## Running from source

Requires Python 3.10+ and Pillow:

```bash
pip install -r requirements.txt
python src/pebbles.py
```

On Windows you can also double-click `run_pebbles.bat` to launch without a console window.

## Controls

- **Left-click on frog**: squish (wakes up sleeping frogs)
- **Hold & drag frog**: stretch and move frog to another spot in the pond
- **Left-click on water**: spawn a ripple
- **Hold & drag water**: move the pond window on your desktop
- **Right-click**: menu (Add Random Frog, Reroll All Frogs, Toggle Rain, Time of Day preview, Quit)

## Building standalone `.exe`

```bash
pip install pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name Pebbles --add-data "assets;assets" src/pebbles.py
```

## License

MIT
