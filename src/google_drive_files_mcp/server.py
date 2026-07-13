"""MCP server: Google Drive file management (search, move, upload, folders) + Sheets, Docs, and Slides editing, via stdio."""
from __future__ import annotations

import json
from collections.abc import Callable

from googleapiclient.errors import HttpError
from mcp.server.fastmcp import FastMCP

from . import client, docs, sheets, slides
from .auth import DriveAuthError

mcp = FastMCP("google-drive-files")


def _err(msg: str) -> str:
    return json.dumps({"error": msg}, indent=2)


def _run(fn: Callable[[], object]) -> str:
    """Run an operation and return its result as JSON, turning expected failures into a JSON error object."""
    try:
        return json.dumps(fn(), indent=2)
    except (DriveAuthError, ValueError, OSError) as e:
        return _err(str(e))
    except HttpError as e:
        return _err(f"Google API error: {e}")


# ============================================================ Drive: files

@mcp.tool()
def drive_search(query: str, only_folders: bool = False, max_results: int = 20) -> str:
    """Search Google Drive for files and/or folders. Use this to find an item to move and its destination folder.

    Args:
        query: Plain string (auto-wrapped as a filename search) or raw Drive query syntax.
        only_folders: If True, return only folders (handy for picking a destination).
        max_results: Max items to return. Clamped to [1, 100]. Default 20.

    Returns:
        JSON array of {id, name, mime_type, is_folder, parents, web_view_link}.
    """
    return _run(lambda: client.search(query, only_folders=only_folders, max_results=max_results))


@mcp.tool()
def drive_create_folder(name: str, parent: str | None = None) -> str:
    """Create a new folder in Google Drive.

    Args:
        name: The new folder's name.
        parent: Optional destination — folder ID, URL, 'root', or an unambiguous existing folder name.

    Returns:
        JSON {id, name, mime_type, is_folder, parents, web_view_link}.
    """
    return _run(lambda: client.create_folder(name, parent=parent))


@mcp.tool()
def drive_move(file: str, dest_folder: str, keep_existing_parents: bool = False) -> str:
    """Move a file or folder into a destination folder (true move — changes which folder it lives in).

    Args:
        file: The item to move — a Drive URL or file/folder ID.
        dest_folder: Destination — folder ID, URL, 'root', or an unambiguous existing folder name.
        keep_existing_parents: If True, ADD to dest_folder without removing it from its current folder(s).

    Returns:
        JSON {id, name, is_folder, moved_from, moved_to, parents_now, web_view_link}.
    """
    return _run(lambda: client.move(file, dest_folder, keep_existing_parents=keep_existing_parents))


@mcp.tool()
def drive_upload_file(local_path: str, parent: str | None = None, name: str | None = None,
                      mime_type: str | None = None) -> str:
    """Upload a local file (any type, including large binaries like zip/pdf/images) into Google Drive.

    Streams the bytes from the path via a resumable media upload, so file size and binary fidelity are not a
    problem. The file is stored as-is (no Google-format conversion).

    Args:
        local_path: Path to the local file to upload ('~' is expanded).
        parent: Destination folder — ID, URL, 'root', or an unambiguous existing folder name. Default: My Drive root.
        name: Name for the file in Drive. Default: the local file's basename.
        mime_type: Override the MIME type. Default: guessed from the filename, else application/octet-stream.

    Returns:
        JSON {id, name, mime_type, size_bytes, parents, web_view_link, local_path}.
    """
    return _run(lambda: client.upload_file(local_path, parent=parent, name=name, mime_type=mime_type))


# ============================================================ Sheets: inspect

@mcp.tool()
def sheets_get_info(spreadsheet: str) -> str:
    """List a spreadsheet's tabs and their sizes — call this first to learn the tab names and dimensions.

    Args:
        spreadsheet: A Google Sheets URL or a bare spreadsheet ID.

    Returns:
        JSON {spreadsheet_id, title, tabs: [{title, sheet_id, index, rows, cols}]}.
    """
    return _run(lambda: sheets.get_info(spreadsheet))


@mcp.tool()
def sheets_read(spreadsheet: str, range_a1: str, render_option: str = "FORMATTED_VALUE") -> str:
    """Read the values in an A1 range. Use this before writing so you can see what's there.

    Args:
        spreadsheet: Sheets URL or ID.
        range_a1: A1 range, e.g. 'Sheet1!A1:D10' or 'A1:D10' (defaults to the first tab if no tab is given).
        render_option: FORMATTED_VALUE (as shown) | UNFORMATTED_VALUE (raw numbers) | FORMULA (show formulas).

    Returns:
        JSON {range, values (2D array), rows, cols}.
    """
    return _run(lambda: sheets.read(spreadsheet, range_a1, render_option=render_option))


# ============================================================ Sheets: edit values

@mcp.tool()
def sheets_write(spreadsheet: str, range_a1: str, values: list[list], value_input_option: str = "USER_ENTERED") -> str:
    """Overwrite a range with new values. Returns the PRIOR contents (`before`) so the overwrite is auditable.

    Args:
        spreadsheet: Sheets URL or ID.
        range_a1: A1 range to write into, e.g. 'Sheet1!B2:B10'.
        values: 2D array of cell values (rows of columns), e.g. [[1],[2],[3]] or [["Q1", 100]].
        value_input_option: USER_ENTERED (parse numbers/dates, and '=SUM(..)' becomes a formula) | RAW (literal text).

    Returns:
        JSON {updated_range, updated_cells, updated_rows, updated_columns, before, after}.
    """
    return _run(lambda: sheets.write(spreadsheet, range_a1, values, value_input_option=value_input_option))


@mcp.tool()
def sheets_append(spreadsheet: str, range_a1: str, values: list[list], value_input_option: str = "USER_ENTERED") -> str:
    """Append rows after the last row of the table that `range_a1` belongs to (does not overwrite existing rows).

    Args:
        spreadsheet: Sheets URL or ID.
        range_a1: A range inside the target table, e.g. 'Sheet1!A1' or 'Sheet1!A:D'.
        values: 2D array of rows to append.
        value_input_option: USER_ENTERED | RAW.

    Returns:
        JSON {updated_range, appended_rows, updated_cells}.
    """
    return _run(lambda: sheets.append(spreadsheet, range_a1, values, value_input_option=value_input_option))


@mcp.tool()
def sheets_clear(spreadsheet: str, range_a1: str) -> str:
    """Clear the VALUES in a range (formatting is left intact). Returns the prior contents under `before`.

    Args:
        spreadsheet: Sheets URL or ID.
        range_a1: A1 range to clear, e.g. 'Sheet1!A2:D100'.

    Returns:
        JSON {cleared_range, before}.
    """
    return _run(lambda: sheets.clear(spreadsheet, range_a1))


@mcp.tool()
def sheets_batch_write(spreadsheet: str, updates: list[dict], value_input_option: str = "USER_ENTERED") -> str:
    """Write several ranges in one atomic call.

    Args:
        spreadsheet: Sheets URL or ID.
        updates: list of {"range": "<A1>", "values": [[...]]} objects.
        value_input_option: USER_ENTERED | RAW.

    Returns:
        JSON {total_updated_cells, total_updated_ranges}.
    """
    return _run(lambda: sheets.batch_write(spreadsheet, updates, value_input_option=value_input_option))


# ============================================================ Sheets: structure

@mcp.tool()
def sheets_add_tab(spreadsheet: str, title: str, rows: int = 1000, cols: int = 26) -> str:
    """Add a new tab (sheet) to a spreadsheet.

    Returns:
        JSON {sheet_id, title, rows, cols}.
    """
    return _run(lambda: sheets.add_tab(spreadsheet, title, rows=rows, cols=cols))


@mcp.tool()
def sheets_rename_tab(spreadsheet: str, tab: str, new_title: str) -> str:
    """Rename a tab. `tab` is the current tab title (or its numeric sheetId as a string).

    Returns:
        JSON {sheet_id, old_title, new_title}.
    """
    return _run(lambda: sheets.rename_tab(spreadsheet, tab, new_title))


@mcp.tool()
def sheets_delete_tab(spreadsheet: str, tab: str) -> str:
    """Delete a tab (DESTRUCTIVE). `tab` is the tab title (or its numeric sheetId as a string).

    Returns:
        JSON {deleted_sheet_id, deleted_title}.
    """
    return _run(lambda: sheets.delete_tab(spreadsheet, tab))


@mcp.tool()
def sheets_freeze_panes(spreadsheet: str, tab: str, rows: int | None = None, cols: int | None = None) -> str:
    """Freeze (or unfreeze) header rows/columns for a tab so they stay visible while scrolling.

    Args:
        spreadsheet: Sheets URL or ID.
        tab: Tab title (or its numeric sheetId as a string).
        rows: Rows to freeze from the top. 0 unfreezes rows. Omit to leave untouched.
        cols: Columns to freeze from the left. 0 unfreezes columns. Omit to leave untouched.

    Returns:
        JSON {sheet_id, title, frozen_rows, frozen_cols}.
    """
    return _run(lambda: sheets.freeze_panes(spreadsheet, tab, rows=rows, cols=cols))


# ============================================================ Sheets: formatting

@mcp.tool()
def sheets_format(spreadsheet: str, range_a1: str, number_format: str | None = None,
                  bold: bool | None = None, background: str | None = None,
                  wrap: bool | None = None) -> str:
    """Format a range: number pattern, bold, background colour, and/or text wrap. Pass at least one.

    Args:
        spreadsheet: Sheets URL or ID.
        range_a1: A1 range, e.g. 'Sheet1!B2:B10'.
        number_format: A number pattern, e.g. '#,##0.00', '0.00%', '$#,##0.00'.
        bold: True/False to set bold.
        background: Cell background as '#RRGGBB'.
        wrap: True to wrap text in the cell; False to restore Sheets' default overflow behaviour.

    Returns:
        JSON {sheet_id, range, applied}.
    """
    return _run(lambda: sheets.format_cells(spreadsheet, range_a1, number_format=number_format,
                                            bold=bold, background=background, wrap=wrap))


@mcp.tool()
def sheets_set_column_width(spreadsheet: str, range_a1: str, pixel_size: int) -> str:
    """Set column width in pixels for a whole-column range, e.g. 'Sheet1!A:C'.

    Args:
        spreadsheet: Sheets URL or ID.
        range_a1: A whole-column A1 range, e.g. 'Sheet1!A:C' or 'A:C' (defaults to the first tab).
        pixel_size: Width in pixels.

    Returns:
        JSON {sheet_id, dimension, range, pixel_size}.
    """
    return _run(lambda: sheets.set_column_width(spreadsheet, range_a1, pixel_size))


@mcp.tool()
def sheets_set_row_height(spreadsheet: str, range_a1: str, pixel_size: int) -> str:
    """Set row height in pixels for a whole-row range, e.g. 'Sheet1!2:5'.

    Args:
        spreadsheet: Sheets URL or ID.
        range_a1: A whole-row A1 range, e.g. 'Sheet1!2:5' or '2:5' (defaults to the first tab).
        pixel_size: Height in pixels.

    Returns:
        JSON {sheet_id, dimension, range, pixel_size}.
    """
    return _run(lambda: sheets.set_row_height(spreadsheet, range_a1, pixel_size))


# ============================================================ Docs: surgical editing

@mcp.tool()
def docs_get_info(document: str) -> str:
    """Get a Google Doc's title and structure summary (paragraph/table counts, end index).

    Args:
        document: A Google Docs URL or a bare document ID.

    Returns:
        JSON {document_id, title, paragraphs, tables, end_index}.
    """
    return _run(lambda: docs.get_info(document))


@mcp.tool()
def docs_read(document: str) -> str:
    """Read a Doc's text WITH per-segment document character indices — read this before editing.

    The indices let you target surgical edits precisely. Table cells include their row/col.

    Args:
        document: Docs URL or ID.

    Returns:
        JSON {document_id, title, text, end_index, segments: [{text, start_index, end_index, in_table, row, col}]}.
    """
    return _run(lambda: docs.read(document))


@mcp.tool()
def docs_replace_text(document: str, find: str, replace: str, match_case: bool = False) -> str:
    """Replace every occurrence of a phrase with another — all surrounding content/formatting is left intact.

    The cleanest surgical edit: change one phrase without touching anything else in the document.

    Args:
        document: Docs URL or ID.
        find: The exact text to find.
        replace: The replacement text.
        match_case: Whether the match is case-sensitive. Default False.

    Returns:
        JSON {find, replace, occurrences_changed}.
    """
    return _run(lambda: docs.replace_text(document, find, replace, match_case=match_case))


@mcp.tool()
def docs_insert_text(document: str, text: str, index: int | None = None,
                     after_text: str | None = None, before_text: str | None = None) -> str:
    """Insert text at a precise spot — by document index, or right after/before an anchor phrase.

    Provide exactly one of: index, after_text, or before_text. Anchors use the FIRST occurrence of the
    phrase. To insert a new paragraph, include a newline in `text` (e.g. leading '\\n'). Everything else
    stays byte-for-byte the same.

    Args:
        document: Docs URL or ID.
        text: The text to insert.
        index: Document character index to insert at (from docs_read).
        after_text: Insert immediately after the first occurrence of this anchor phrase.
        before_text: Insert immediately before the first occurrence of this anchor phrase.

    Returns:
        JSON {inserted_at_index, chars_inserted}.
    """
    return _run(lambda: docs.insert_text(document, text, index=index,
                                         after_text=after_text, before_text=before_text))


@mcp.tool()
def docs_delete_range(document: str, start_index: int, end_index: int) -> str:
    """Delete one precise content range [start_index, end_index) (indices from docs_read).

    Returns:
        JSON {deleted_range}.
    """
    return _run(lambda: docs.delete_range(document, start_index, end_index))


@mcp.tool()
def docs_append_text(document: str, text: str) -> str:
    """Append text at the end of the document body.

    Returns:
        JSON {inserted_at_index, chars_inserted}.
    """
    return _run(lambda: docs.append_text(document, text))


# ============================================================ Slides: inspect

@mcp.tool()
def slides_get_info(presentation: str) -> str:
    """Get a Google Slides deck's title, slide count, page size, and each slide's objectId — call this first.

    Args:
        presentation: A Google Slides URL or a bare presentation ID.

    Returns:
        JSON {presentation_id, title, slide_count, page_size_pt: {width, height},
        slides: [{object_id, index, element_count}]}.
    """
    return _run(lambda: slides.get_info(presentation))


@mcp.tool()
def slides_read(presentation: str) -> str:
    """Read every slide's text-bearing elements WITH their objectIds — read this before editing.

    You target all other slides_* edits by the objectId returned here. Table cells carry (row, col).

    Args:
        presentation: Slides URL or ID.

    Returns:
        JSON {presentation_id, title, page_size_pt, slides: [{object_id, index,
        elements: [{object_id, kind, text, row, col}]}]}. kind is 'shape' or 'table_cell'.
    """
    return _run(lambda: slides.read(presentation))


# ============================================================ Slides: edit text

@mcp.tool()
def slides_replace_text(presentation: str, find: str, replace: str, match_case: bool = False,
                        slide_object_ids: list[str] | None = None) -> str:
    """Replace every occurrence of a phrase across the deck (the cleanest surgical edit for text).

    Args:
        presentation: Slides URL or ID.
        find: The exact text to find.
        replace: The replacement text.
        match_case: Whether the match is case-sensitive. Default False.
        slide_object_ids: Optional — restrict the replace to these slide objectIds (from slides_read).

    Returns:
        JSON {find, replace, occurrences_changed}.
    """
    return _run(lambda: slides.replace_text(presentation, find, replace, match_case=match_case,
                                            slide_object_ids=slide_object_ids))


@mcp.tool()
def slides_insert_text(presentation: str, object_id: str, text: str, index: int = 0,
                       row: int | None = None, col: int | None = None) -> str:
    """Insert text into a shape (or table cell) at a character index. object_id comes from slides_read.

    Args:
        presentation: Slides URL or ID.
        object_id: The shape's objectId (or the table's objectId for a cell).
        text: The text to insert.
        index: Character index to insert at (0 = start). Default 0.
        row, col: For a table cell only — the 0-based row and column (pass both).

    Returns:
        JSON {object_id, inserted_at_index, chars_inserted}.
    """
    return _run(lambda: slides.insert_text(presentation, object_id, text, index=index, row=row, col=col))


@mcp.tool()
def slides_delete_text(presentation: str, object_id: str, start: int | None = None,
                       end: int | None = None, row: int | None = None, col: int | None = None) -> str:
    """Delete a text range from a shape/cell. Omit start and end to clear ALL of its text.

    Args:
        presentation: Slides URL or ID.
        object_id: The shape's (or table's) objectId.
        start, end: Character range [start, end). Omit both to delete all text.
        row, col: For a table cell only — 0-based row/column (pass both).

    Returns:
        JSON {object_id, deleted_range}.
    """
    return _run(lambda: slides.delete_text(presentation, object_id, start=start, end=end, row=row, col=col))


# ============================================================ Slides: shapes & style

@mcp.tool()
def slides_create_textbox(presentation: str, slide_object_id: str, x_pt: float, y_pt: float,
                          width_pt: float, height_pt: float, text: str | None = None,
                          font_size: float | None = None, color: str | None = None,
                          bold: bool | None = None, align: str | None = None) -> str:
    """Add a text box to a slide at (x, y) with (width, height) in points, with optional styled text.

    Args:
        presentation: Slides URL or ID.
        slide_object_id: The slide to place it on (from slides_read/slides_get_info).
        x_pt, y_pt: Top-left position in points (a 16:9 deck is 720 x 405 pt).
        width_pt, height_pt: Box size in points.
        text: Optional text to fill the box.
        font_size: Optional font size in points.
        color: Optional text colour as '#RRGGBB'.
        bold: Optional bold.
        align: Optional paragraph alignment — left | center | right | justify.

    Returns:
        JSON {object_id, slide_object_id, x_pt, y_pt, width_pt, height_pt}.
    """
    return _run(lambda: slides.create_textbox(presentation, slide_object_id, x_pt, y_pt, width_pt,
                                              height_pt, text=text, font_size=font_size, color=color,
                                              bold=bold, align=align))


@mcp.tool()
def slides_update_text_style(presentation: str, object_id: str, font_size: float | None = None,
                             color: str | None = None, bold: bool | None = None,
                             start: int | None = None, end: int | None = None,
                             row: int | None = None, col: int | None = None) -> str:
    """Set font size (PT), colour (#RRGGBB), and/or bold on a text range in a shape/cell. Pass at least one.

    Args:
        presentation: Slides URL or ID.
        object_id: The shape's (or table's) objectId.
        font_size: Font size in points.
        color: Text colour as '#RRGGBB'.
        bold: True/False.
        start, end: Character range to style. Omit both to style ALL the text.
        row, col: For a table cell only — 0-based row/column (pass both).

    Returns:
        JSON {object_id, applied}.
    """
    return _run(lambda: slides.update_text_style(presentation, object_id, font_size=font_size,
                                                 color=color, bold=bold, start=start, end=end,
                                                 row=row, col=col))


@mcp.tool()
def slides_update_shape_fill(presentation: str, object_id: str, color: str) -> str:
    """Set a shape's solid background fill colour.

    Args:
        presentation: Slides URL or ID.
        object_id: The shape's objectId (from slides_read).
        color: Fill colour as '#RRGGBB'.

    Returns:
        JSON {object_id, fill}.
    """
    return _run(lambda: slides.update_shape_fill(presentation, object_id, color))


@mcp.tool()
def slides_delete_object(presentation: str, object_id: str) -> str:
    """Delete a page element — shape, image, table, or text box — by its objectId (DESTRUCTIVE).

    Args:
        presentation: Slides URL or ID.
        object_id: The element's objectId (from slides_read).

    Returns:
        JSON {deleted_object_id}.
    """
    return _run(lambda: slides.delete_object(presentation, object_id))


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
