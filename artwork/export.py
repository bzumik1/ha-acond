# /// script
# requires-python = ">=3.14"
# dependencies = ["resvg-py==0.6.0", "pillow==13.0.0"]
# ///
"""Export Home Assistant brand images from ACOND's original vector paths."""

import re
from io import BytesIO
from pathlib import Path

import resvg_py
from PIL import Image

ROOT = Path(__file__).resolve().parent
BRAND = ROOT.parent / "custom_components/acond/brand"
SOURCE = ROOT / "acond.svg"


def export() -> None:
    """Preserve the exact letter outlines in each vector variant."""
    source = SOURCE.read_text()
    paths = re.findall(r"<path [^>]+/>", source)
    if len(paths) != 6 or "<image" in source:
        raise ValueError("Expected the six original ACOND outline paths")
    for dark in (False, True):
        for icon in (False, True):
            width, height = (256, 256) if icon else (672, 128)
            box = "-1.6 -4.4 28.8 28.8" if icon else "0 0 105 20"
            content = "\n".join(paths[:2] if icon else paths)
            if dark:
                content = content.replace("#263878", "#FFFFFF").replace(
                    "#B92E2E", "#F45252"
                )
            name = ("dark_" if dark else "") + ("icon" if icon else "logo")
            vector = (
                f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
                f'height="{height}" viewBox="{box}">\n{content}\n</svg>\n'
            )
            if icon or dark:
                (ROOT / f"{name}.svg").write_text(vector)
            for scale, suffix in ((1, ""), (2, "@2x")):
                data = resvg_py.svg_to_bytes(svg_string=vector, zoom=2 * scale)
                with Image.open(BytesIO(data)) as img:
                    img.resize(
                        (width * scale, height * scale), Image.Resampling.LANCZOS
                    ).save(BRAND / f"{name}{suffix}.png", optimize=True)


if __name__ == "__main__":
    export()
