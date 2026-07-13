"""Google Slides in-place editing via presentations.batchUpdate.

Read first (slides_read) to get each shape's objectId and text, then target edits by objectId:
replace text across the deck, insert/delete text in a shape, restyle a text range, recolour a
shape's fill, add a text box, or delete an element. Positions and sizes are in points (PT);
colours are #RRGGBB. Table cells are addressed by the table's objectId plus a (row, col).
"""
from __future__ import annotations

import re
from uuid import uuid4

from .auth import slides_service
from .client import extract_file_id  # /d/<id> URL + bare-id extraction (works for Slides URLs too)

_EMU_PER_PT = 12700
_OBJECT_ID_RE = re.compile(r"^[a-zA-Z0-9_]{5,50}$")
_ALIGNMENTS = {"left": "START", "center": "CENTER", "right": "END", "justify": "JUSTIFIED"}


def presentation_id(presentation: str) -> str:
    """Accept a Slides URL or a bare presentation ID."""
    return extract_file_id(presentation)


# ---------------------------------------------------------------- pure helpers

def hex_to_rgb(hex_color: str) -> dict:
    """'#RRGGBB' (or 'RRGGBB') -> {red, green, blue} floats in [0, 1] (Slides rgbColor shape)."""
    h = (hex_color or "").strip().lstrip("#")
    if len(h) != 6 or any(c not in "0123456789abcdefABCDEF" for c in h):
        raise ValueError(f"invalid hex color: {hex_color!r} (expected #RRGGBB)")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return {"red": r, "green": g, "blue": b}


def new_object_id(prefix: str = "obj") -> str:
    """A fresh, API-valid element objectId ([A-Za-z0-9_], 5-50 chars)."""
    return f"{prefix}_{uuid4().hex[:16]}"


def emu_to_pt(magnitude, unit: str = "EMU") -> float:
    """Convert a Slides Dimension magnitude to points (rounded to 0.1pt)."""
    if unit == "PT":
        return round(float(magnitude), 1)
    return round(float(magnitude) / _EMU_PER_PT, 1)  # EMU (Slides' native unit)


def _run_text(text_holder: dict) -> str:
    """Concatenate the textRun content of a shape/cell 'text' object."""
    parts = []
    for te in (text_holder.get("text") or {}).get("textElements", []):
        tr = te.get("textRun")
        if tr and "content" in tr:
            parts.append(tr["content"])
    return "".join(parts)


def iter_slide_text(slide: dict):
    """Yield {object_id, kind, text, row, col} for one slide's text-bearing elements.

    kind is 'shape' or 'table_cell'. For a table cell, object_id is the TABLE's id and row/col locate it.
    """
    for pe in slide.get("pageElements", []):
        oid = pe.get("objectId", "")
        if "shape" in pe and "text" in pe["shape"]:
            yield {"object_id": oid, "kind": "shape", "text": _run_text(pe["shape"]), "row": None, "col": None}
        elif "table" in pe:
            for r, trow in enumerate(pe["table"].get("tableRows", [])):
                for c, cell in enumerate(trow.get("tableCells", [])):
                    if "text" in cell:
                        yield {"object_id": oid, "kind": "table_cell",
                               "text": _run_text(cell), "row": r, "col": c}


def iter_text_elements(pres: dict):
    """Yield text-bearing elements across all slides, each tagged with its slide."""
    for s_idx, slide in enumerate(pres.get("slides", [])):
        s_oid = slide.get("objectId", "")
        for e in iter_slide_text(slide):
            yield {"slide_object_id": s_oid, "slide_index": s_idx, **e}


def _dim(magnitude_pt: float) -> dict:
    return {"magnitude": magnitude_pt, "unit": "PT"}


def _text_range(start: int | None = None, end: int | None = None) -> dict:
    """A Slides TextRange: ALL by default, else FROM_START_INDEX or FIXED_RANGE."""
    if start is None and end is None:
        return {"type": "ALL"}
    if end is None:
        return {"type": "FROM_START_INDEX", "startIndex": start}
    return {"type": "FIXED_RANGE", "startIndex": start or 0, "endIndex": end}


def _cell_location(row: int | None, col: int | None) -> dict | None:
    if row is None and col is None:
        return None
    if row is None or col is None:
        raise ValueError("table edits need both row and col")
    return {"rowIndex": row, "columnIndex": col}


def text_style_request(object_id: str, start=None, end=None, font_size=None, color=None,
                       bold=None, cell: dict | None = None) -> dict | None:
    """Build an updateTextStyle request, or None if no style fields were given."""
    style: dict = {}
    fields: list[str] = []
    if bold is not None:
        style["bold"] = bold
        fields.append("bold")
    if font_size is not None:
        style["fontSize"] = {"magnitude": font_size, "unit": "PT"}
        fields.append("fontSize")
    if color is not None:
        style["foregroundColor"] = {"opaqueColor": {"rgbColor": hex_to_rgb(color)}}
        fields.append("foregroundColor")
    if not fields:
        return None
    body = {"objectId": object_id, "style": style,
            "textRange": _text_range(start, end), "fields": ",".join(fields)}
    if cell is not None:
        body["cellLocation"] = cell
    return {"updateTextStyle": body}


def paragraph_align_request(object_id: str, align: str, cell: dict | None = None) -> dict:
    """Build an updateParagraphStyle request that sets text alignment."""
    alignment = _ALIGNMENTS.get((align or "").lower())
    if alignment is None:
        raise ValueError(f"align must be one of {sorted(_ALIGNMENTS)}, got {align!r}")
    body = {"objectId": object_id, "style": {"alignment": alignment},
            "textRange": {"type": "ALL"}, "fields": "alignment"}
    if cell is not None:
        body["cellLocation"] = cell
    return {"updateParagraphStyle": body}


def fill_request(object_id: str, color: str) -> dict:
    """Build an updateShapeProperties request that sets a solid background fill."""
    return {"updateShapeProperties": {
        "objectId": object_id,
        "shapeProperties": {"shapeBackgroundFill": {"solidFill": {"color": {"rgbColor": hex_to_rgb(color)}}}},
        "fields": "shapeBackgroundFill.solidFill.color",
    }}


def textbox_requests(slide_object_id: str, object_id: str, x_pt: float, y_pt: float,
                     width_pt: float, height_pt: float, text: str | None = None,
                     font_size=None, color=None, bold=None, align=None) -> list[dict]:
    """Build the batchUpdate requests to create a TEXT_BOX (plus optional text and styling)."""
    reqs: list[dict] = [{"createShape": {
        "objectId": object_id,
        "shapeType": "TEXT_BOX",
        "elementProperties": {
            "pageObjectId": slide_object_id,
            "size": {"width": _dim(width_pt), "height": _dim(height_pt)},
            "transform": {"scaleX": 1, "scaleY": 1, "translateX": x_pt, "translateY": y_pt, "unit": "PT"},
        },
    }}]
    if text:
        reqs.append({"insertText": {"objectId": object_id, "insertionIndex": 0, "text": text}})
        style = text_style_request(object_id, font_size=font_size, color=color, bold=bold)
        if style:
            reqs.append(style)
        if align:
            reqs.append(paragraph_align_request(object_id, align))
    return reqs


# ---------------------------------------------------------------- inspect

def _load(presentation: str):
    svc = slides_service()
    pid = presentation_id(presentation)
    pres = svc.presentations().get(presentationId=pid).execute()
    return svc, pid, pres


def _batch(svc, pid: str, requests: list[dict]) -> dict:
    return svc.presentations().batchUpdate(presentationId=pid, body={"requests": requests}).execute()


def _page_size_pt(pres: dict) -> dict:
    ps = pres.get("pageSize", {})
    w, h = ps.get("width", {}), ps.get("height", {})
    return {"width": emu_to_pt(w.get("magnitude", 0), w.get("unit", "EMU")),
            "height": emu_to_pt(h.get("magnitude", 0), h.get("unit", "EMU"))}


def get_info(presentation: str) -> dict:
    """Title, slide count, page size, and each slide's objectId + element count."""
    _svc, pid, pres = _load(presentation)
    slides = [{"object_id": s.get("objectId", ""), "index": i,
               "element_count": len(s.get("pageElements", []))}
              for i, s in enumerate(pres.get("slides", []))]
    return {"presentation_id": pid, "title": pres.get("title", ""),
            "slide_count": len(slides), "page_size_pt": _page_size_pt(pres), "slides": slides}


def read(presentation: str) -> dict:
    """Read every slide's text-bearing elements WITH their objectIds — read this before editing."""
    _svc, pid, pres = _load(presentation)
    slides = []
    for i, slide in enumerate(pres.get("slides", [])):
        elems = [{"object_id": e["object_id"], "kind": e["kind"],
                  "text": e["text"], "row": e["row"], "col": e["col"]}
                 for e in iter_slide_text(slide)]
        slides.append({"object_id": slide.get("objectId", ""), "index": i, "elements": elems})
    return {"presentation_id": pid, "title": pres.get("title", ""),
            "page_size_pt": _page_size_pt(pres), "slides": slides}


# ---------------------------------------------------------------- edits

def replace_text(presentation: str, find: str, replace: str, match_case: bool = False,
                 slide_object_ids: list[str] | None = None) -> dict:
    """Replace every occurrence of `find` with `replace` across the deck (or only on given slides)."""
    if not find:
        raise ValueError("`find` text is empty")
    svc, pid, _pres = _load(presentation)
    req: dict = {"replaceAllText": {"containsText": {"text": find, "matchCase": match_case},
                                    "replaceText": replace}}
    if slide_object_ids:
        req["replaceAllText"]["pageObjectIds"] = slide_object_ids
    resp = _batch(svc, pid, [req])
    changed = resp.get("replies", [{}])[0].get("replaceAllText", {}).get("occurrencesChanged", 0)
    return {"find": find, "replace": replace, "occurrences_changed": changed}


def insert_text(presentation: str, object_id: str, text: str, index: int = 0,
                row: int | None = None, col: int | None = None) -> dict:
    """Insert `text` into a shape (or table cell) at a character index (from slides_read)."""
    if not object_id:
        raise ValueError("object_id is required (get it from slides_read)")
    if index < 0:
        raise ValueError(f"index must be >= 0, got {index}")
    cell = _cell_location(row, col)
    svc, pid, _pres = _load(presentation)
    ins: dict = {"objectId": object_id, "insertionIndex": index, "text": text}
    if cell is not None:
        ins["cellLocation"] = cell
    _batch(svc, pid, [{"insertText": ins}])
    return {"object_id": object_id, "inserted_at_index": index, "chars_inserted": len(text)}


def delete_text(presentation: str, object_id: str, start: int | None = None, end: int | None = None,
                row: int | None = None, col: int | None = None) -> dict:
    """Delete a text range from a shape/cell. Omit start & end to clear ALL of its text."""
    if not object_id:
        raise ValueError("object_id is required")
    if start is not None and end is not None and start >= end:
        raise ValueError("start must be < end")
    cell = _cell_location(row, col)
    svc, pid, _pres = _load(presentation)
    dt: dict = {"objectId": object_id, "textRange": _text_range(start, end)}
    if cell is not None:
        dt["cellLocation"] = cell
    _batch(svc, pid, [{"deleteText": dt}])
    return {"object_id": object_id, "deleted_range": [start, end]}


def create_textbox(presentation: str, slide_object_id: str, x_pt: float, y_pt: float,
                   width_pt: float, height_pt: float, text: str | None = None,
                   font_size: float | None = None, color: str | None = None,
                   bold: bool | None = None, align: str | None = None) -> dict:
    """Create a TEXT_BOX on a slide at (x, y) with (width, height) in points, with optional styled text."""
    if not slide_object_id:
        raise ValueError("slide_object_id is required (from slides_read/slides_get_info)")
    if width_pt <= 0 or height_pt <= 0:
        raise ValueError("width_pt and height_pt must be > 0")
    svc, pid, _pres = _load(presentation)
    oid = new_object_id("tb")
    reqs = textbox_requests(slide_object_id, oid, x_pt, y_pt, width_pt, height_pt,
                            text=text, font_size=font_size, color=color, bold=bold, align=align)
    _batch(svc, pid, reqs)
    return {"object_id": oid, "slide_object_id": slide_object_id,
            "x_pt": x_pt, "y_pt": y_pt, "width_pt": width_pt, "height_pt": height_pt}


def update_text_style(presentation: str, object_id: str, font_size: float | None = None,
                      color: str | None = None, bold: bool | None = None,
                      start: int | None = None, end: int | None = None,
                      row: int | None = None, col: int | None = None) -> dict:
    """Set font size (PT), colour (#RRGGBB), and/or bold on a text range in a shape/cell. Pass at least one."""
    if not object_id:
        raise ValueError("object_id is required")
    cell = _cell_location(row, col)
    req = text_style_request(object_id, start=start, end=end, font_size=font_size,
                             color=color, bold=bold, cell=cell)
    if req is None:
        raise ValueError("pass at least one of: font_size, color, bold")
    svc, pid, _pres = _load(presentation)
    _batch(svc, pid, [req])
    return {"object_id": object_id, "applied": req["updateTextStyle"]["fields"]}


def update_shape_fill(presentation: str, object_id: str, color: str) -> dict:
    """Set a shape's solid background fill colour (#RRGGBB)."""
    if not object_id:
        raise ValueError("object_id is required")
    svc, pid, _pres = _load(presentation)
    _batch(svc, pid, [fill_request(object_id, color)])
    return {"object_id": object_id, "fill": color}


def delete_object(presentation: str, object_id: str) -> dict:
    """Delete a page element (shape, image, table, text box) by its objectId (DESTRUCTIVE)."""
    if not object_id:
        raise ValueError("object_id is required")
    svc, pid, _pres = _load(presentation)
    _batch(svc, pid, [{"deleteObject": {"objectId": object_id}}])
    return {"deleted_object_id": object_id}
