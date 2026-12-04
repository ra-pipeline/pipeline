"""Control plotms execution when its plotting service is unavailable."""

from __future__ import annotations

import os
from pathlib import Path


def is_disabled() -> bool:
    """Return whether PIPELINE_DISABLE_PLOTMS requests placeholder plots."""
    return os.environ.get('PIPELINE_DISABLE_PLOTMS', '').strip().lower() in {'1', 'true', 'yes', 'on'}


def create_placeholder(plotfile: str = '', overwrite: bool = False) -> bool:
    """Write a labeled image for WebLog consumers without starting plotms."""
    if not plotfile:
        return True

    from PIL import Image, ImageDraw

    path = Path(plotfile)
    if path.exists() and not overwrite:
        return True
    path.parent.mkdir(parents=True, exist_ok=True)
    image_format = {'jpg': 'JPEG', 'tif': 'TIFF'}.get(path.suffix[1:].lower(), path.suffix[1:].upper() or 'PNG')
    with Image.new('RGB', (640, 120), color='white') as image:
        ImageDraw.Draw(image).text(
            (20, 40),
            'plotms disabled: PIPELINE_DISABLE_PLOTMS\nPlaceholder image; plotting was not validated.',
            fill='black',
        )
        image.save(path, format=image_format)
    return True
