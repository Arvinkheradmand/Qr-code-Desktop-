"""Verify the bundled Vazirmatn font family or restore missing official files."""
from pathlib import Path
from urllib.request import urlopen

BASE_URL = "https://raw.githubusercontent.com/rastikerdar/vazirmatn/v33.003/fonts/ttf/"
FONT_NAMES = (
    "Vazirmatn-Regular.ttf",
    "Vazirmatn-SemiBold.ttf",
    "Vazirmatn-Bold.ttf",
)
TARGET_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"


def main():
    TARGET_DIR.mkdir(parents=True, exist_ok=True)
    for name in FONT_NAMES:
        target = TARGET_DIR / name
        if target.is_file() and target.stat().st_size > 100_000:
            continue
        with urlopen(BASE_URL + name, timeout=30) as response:
            data = response.read(2_000_000)
        if len(data) < 100_000 or int.from_bytes(data[:4], "big") != 0x00010000:
            raise SystemExit(f"Downloaded {name} failed basic font validation.")
        target.write_bytes(data)
        print(f"Restored {name} ({len(data):,} bytes)")


if __name__ == "__main__":
    main()
