"""Download the official Vazirmatn regular font for local development."""
from pathlib import Path
from urllib.request import urlopen

URL = "https://raw.githubusercontent.com/rastikerdar/vazirmatn/v33.003/fonts/ttf/Vazirmatn-Regular.ttf"
TARGET = Path(__file__).resolve().parents[1] / "assets" / "fonts" / "Vazirmatn-Regular.ttf"


def main():
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(URL, timeout=30) as response:
        data = response.read(2_000_000)
    if len(data) < 100_000 or not data.startswith(b"\x00\x01\x00\x00"):
        raise SystemExit("Downloaded Vazirmatn font failed its basic file validation.")
    TARGET.write_bytes(data)
    print(f"Installed {TARGET} ({len(data):,} bytes)")


if __name__ == "__main__":
    main()
