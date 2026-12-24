"""Draws a square social media picture as SVG. The browser turns it into a PNG."""

import base64
from functools import lru_cache
from html import escape
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

STYLES = {  # background, shape, text, button, button text
    "night": ("#122b45", "#1f4a70", "#ffffff", "#ffc857", "#33230a"),
    "leaf": ("#e3efe4", "#b9d8bd", "#123524", "#177a53", "#ffffff"),
    "clay": ("#c4532f", "#dd7850", "#ffffff", "#2b1409", "#ffffff"),
    "sky": ("#d8ebfa", "#a8d0f0", "#0d2f4f", "#0d4f8b", "#ffffff"),
}


class Picture(BaseModel):
    headline: str = Field(min_length=3, max_length=70)
    line: str = Field(default="", max_length=120, description="One smaller line under the headline")
    button: str = Field(default="", max_length=28)
    style: Literal["night", "leaf", "clay", "sky"] = "night"


@lru_cache
def fonts():
    folder = Path(__file__).parent.parent / "static"
    face = '@font-face{{font-family:"Anek";font-weight:100 800;src:url(data:font/woff2;base64,{}) format("woff2"){}}}'
    read = lambda name: base64.b64encode((folder / name).read_bytes()).decode()
    return face.format(read("anek-latin.woff2"), "") + face.format(read("anek-bangla.woff2"), ";unicode-range:U+0951-0952,U+0964-0965,U+0980-09FE,U+200C-200D")


def wrap(text, width):
    lines = [""]
    for word in text.split():
        if lines[-1] and len(lines[-1]) + 1 + len(word) > width:
            lines.append(word)
        else:
            lines[-1] = f"{lines[-1]} {word}".strip()
    return lines


def draw(picture, company):
    back, shape, ink, button, button_ink = STYLES[picture.style]
    size = 124 if len(picture.headline) <= 34 else 100
    lines = wrap(picture.headline, 1750 // size)
    small = wrap(picture.line, 40)
    top = 540 - (len(lines) * size * 1.08 + (len(small) * 56 + 30 if picture.line else 0) + (130 if picture.button else 0)) / 2 + size * 0.75
    parts = []
    for i, text in enumerate(lines):
        parts.append(f'<text x="90" y="{top + i * size * 1.08:.0f}" font-size="{size}" font-weight="760">{escape(text)}</text>')
    y = top + (len(lines) - 1) * size * 1.08 + 80
    if picture.line:
        for i, text in enumerate(small):
            parts.append(f'<text x="92" y="{y + i * 56:.0f}" font-size="44" font-weight="450">{escape(text)}</text>')
        y += len(small) * 56
    if picture.button:
        wide = 80 + len(picture.button) * 23
        parts.append(f'<rect x="90" y="{y:.0f}" width="{wide}" height="92" rx="46" fill="{button}"/>'
                     f'<text x="{90 + wide / 2:.0f}" y="{y + 61:.0f}" font-size="42" font-weight="680" text-anchor="middle" fill="{button_ink}">{escape(picture.button)}</text>')
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1080" viewBox="0 0 1080 1080"><style>{fonts()}text{{font-family:"Anek",sans-serif}}</style>'
        f'<rect width="1080" height="1080" fill="{back}"/><circle cx="960" cy="130" r="330" fill="{shape}"/><circle cx="60" cy="1060" r="210" fill="{shape}" opacity="0.55"/>'
        f'<g fill="{ink}">{"".join(parts)}<text x="90" y="1000" font-size="38" font-weight="620">{escape(company)}</text></g></svg>'
    )
