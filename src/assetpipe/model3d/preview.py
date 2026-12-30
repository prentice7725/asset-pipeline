"""One review PNG: the source model above, the reduced model below, five views each."""
from PIL import Image, ImageDraw, ImageFont

from .blender import VIEWS

BACKGROUND, INK, LINE = (226, 228, 234), (32, 34, 40), 34


def build_sheet(rows, output, *, notes=(), columns=VIEWS):
    """``rows`` is [(label, {column: png})]; ``notes`` are lines under the pictures."""
    with Image.open(rows[0][1][columns[0]]) as first:
        tile = first.width
    font = ImageFont.load_default(20)
    sheet = Image.new('RGB', (tile * len(columns), (tile + LINE) * len(rows) + LINE * len(notes)), BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    top = 0
    for label, views in rows:
        for column, view in enumerate(columns):
            draw.text((tile * column + 10, top + 6), f'{label} / {view}', fill=INK, font=font)
            with Image.open(views[view]) as image:
                image = image.convert('RGBA')
                sheet.paste(image, (tile * column, top + LINE), image)
        top += tile + LINE
    for note in notes:
        draw.text((10, top + 6), note, fill=INK, font=font)
        top += LINE
    sheet.save(output)
    return output
