"""Build rapidget.ico from the PNG app icons. Usage: make_ico.py OUTPUT"""

import sys
from pathlib import Path

from PIL import Image

ICONS = Path(__file__).resolve().parents[2] / "data" / "icons" / "hicolor"
SIZES = [256, 128, 64, 48, 32, 16]

Image.open(ICONS / "256x256" / "apps" / "rapidget.png").save(sys.argv[1], sizes=[(s, s) for s in SIZES])
