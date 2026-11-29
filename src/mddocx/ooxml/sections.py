"""Concrete Word geometry for sections that omit page attributes."""

from docx.shared import Twips


_WORD_DEFAULTS_TWIPS = {
    "page_width": 12240,
    "page_height": 15840,
    "top_margin": 1440,
    "bottom_margin": 1440,
    "left_margin": 1440,
    "right_margin": 1440,
    "header_distance": 720,
    "footer_distance": 720,
    "gutter": 0,
}


def ensure_section_geometry(section) -> None:
    """Fill missing geometry using Word defaults, retaining every explicit value."""
    for name, twips in _WORD_DEFAULTS_TWIPS.items():
        if getattr(section, name) is None:
            setattr(section, name, Twips(twips))
