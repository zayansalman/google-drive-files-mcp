"""Unit tests for pure functions and pre-network guards in slides.py — no network, no auth."""
import pytest

from google_drive_files_mcp.slides import (
    _OBJECT_ID_RE,
    _text_range,
    create_textbox,
    delete_text,
    emu_to_pt,
    fill_request,
    hex_to_rgb,
    insert_text,
    iter_slide_text,
    iter_text_elements,
    new_object_id,
    paragraph_align_request,
    presentation_id,
    replace_text,
    text_style_request,
    textbox_requests,
    update_text_style,
)

PRES_ID = "1A2b3C4d5E6f7G8h9I0jKlMnOpQrStUvWxYz12345"


def _shape(oid, *texts):
    return {"objectId": oid, "shape": {"text": {"textElements": [
        {"textRun": {"content": t}} for t in texts
    ]}}}


def _table(oid, rows):
    return {"objectId": oid, "table": {"tableRows": [
        {"tableCells": [{"text": {"textElements": [{"textRun": {"content": c}}]}} for c in row]}
        for row in rows
    ]}}


class TestPresentationId:
    def test_url(self):
        assert presentation_id(f"https://docs.google.com/presentation/d/{PRES_ID}/edit") == PRES_ID

    def test_bare_id(self):
        assert presentation_id(PRES_ID) == PRES_ID


class TestHexToRgb:
    def test_white(self):
        assert hex_to_rgb("#FFFFFF") == {"red": 1.0, "green": 1.0, "blue": 1.0}

    def test_no_hash_and_black(self):
        assert hex_to_rgb("000000") == {"red": 0.0, "green": 0.0, "blue": 0.0}

    def test_midtone(self):
        rgb = hex_to_rgb("#2f7a31")
        assert round(rgb["red"], 3) == round(0x2f / 255, 3)

    @pytest.mark.parametrize("bad", ["#FFF", "#GGGGGG", "", "12345"])
    def test_invalid_raises(self, bad):
        with pytest.raises(ValueError):
            hex_to_rgb(bad)


class TestNewObjectId:
    def test_is_api_valid(self):
        oid = new_object_id("tb")
        assert _OBJECT_ID_RE.match(oid)
        assert oid.startswith("tb_")


class TestEmuToPt:
    def test_emu(self):
        assert emu_to_pt(914400, "EMU") == 72.0  # 1 inch = 72pt

    def test_pt_passthrough(self):
        assert emu_to_pt(18, "PT") == 18.0


class TestIterText:
    def test_shape_and_table(self):
        slide = {"objectId": "s1", "pageElements": [
            _shape("sh1", "Hello ", "World"),
            _table("tb1", [["A1", "B1"]]),
        ]}
        items = list(iter_slide_text(slide))
        assert items[0] == {"object_id": "sh1", "kind": "shape", "text": "Hello World",
                            "row": None, "col": None}
        assert (items[1]["object_id"], items[1]["kind"], items[1]["text"], items[1]["row"], items[1]["col"]) \
            == ("tb1", "table_cell", "A1", 0, 0)
        assert (items[2]["row"], items[2]["col"], items[2]["text"]) == (0, 1, "B1")

    def test_iter_text_elements_tags_slide(self):
        pres = {"slides": [{"objectId": "s1", "pageElements": [_shape("sh1", "x")]}]}
        (item,) = list(iter_text_elements(pres))
        assert item["slide_object_id"] == "s1" and item["slide_index"] == 0 and item["object_id"] == "sh1"


class TestTextRange:
    def test_all(self):
        assert _text_range() == {"type": "ALL"}

    def test_from_start(self):
        assert _text_range(3) == {"type": "FROM_START_INDEX", "startIndex": 3}

    def test_fixed(self):
        assert _text_range(2, 5) == {"type": "FIXED_RANGE", "startIndex": 2, "endIndex": 5}


class TestStyleRequests:
    def test_none_when_empty(self):
        assert text_style_request("sh1") is None

    def test_fields_and_color(self):
        req = text_style_request("sh1", font_size=18, color="#FFFFFF", bold=True)["updateTextStyle"]
        assert req["objectId"] == "sh1"
        assert set(req["fields"].split(",")) == {"bold", "fontSize", "foregroundColor"}
        assert req["style"]["fontSize"] == {"magnitude": 18, "unit": "PT"}
        assert req["style"]["foregroundColor"]["opaqueColor"]["rgbColor"]["red"] == 1.0

    def test_cell_location(self):
        req = text_style_request("tb1", bold=True, cell={"rowIndex": 1, "columnIndex": 2})["updateTextStyle"]
        assert req["cellLocation"] == {"rowIndex": 1, "columnIndex": 2}

    def test_align_mapping(self):
        req = paragraph_align_request("sh1", "center")["updateParagraphStyle"]
        assert req["style"]["alignment"] == "CENTER" and req["fields"] == "alignment"

    def test_align_invalid_raises(self):
        with pytest.raises(ValueError):
            paragraph_align_request("sh1", "sideways")

    def test_fill_request(self):
        req = fill_request("sh1", "#000000")["updateShapeProperties"]
        assert req["objectId"] == "sh1"
        assert req["shapeProperties"]["shapeBackgroundFill"]["solidFill"]["color"]["rgbColor"]["red"] == 0.0


class TestTextboxRequests:
    def test_create_only(self):
        reqs = textbox_requests("s1", "tb_x", 10, 20, 300, 60)
        assert len(reqs) == 1
        cs = reqs[0]["createShape"]
        assert cs["objectId"] == "tb_x" and cs["shapeType"] == "TEXT_BOX"
        assert cs["elementProperties"]["pageObjectId"] == "s1"
        assert cs["elementProperties"]["transform"]["translateX"] == 10
        assert cs["elementProperties"]["size"]["width"] == {"magnitude": 300, "unit": "PT"}

    def test_create_with_text_style_align(self):
        reqs = textbox_requests("s1", "tb_x", 0, 0, 300, 60, text="Hi",
                                font_size=18, color="#FFFFFF", bold=True, align="center")
        kinds = [next(iter(r)) for r in reqs]
        assert kinds == ["createShape", "insertText", "updateTextStyle", "updateParagraphStyle"]
        assert reqs[1]["insertText"]["text"] == "Hi"


class TestGuards:
    def test_replace_empty_find(self):
        with pytest.raises(ValueError):
            replace_text(PRES_ID, "", "x")

    def test_insert_empty_object_id(self):
        with pytest.raises(ValueError):
            insert_text(PRES_ID, "", "x")

    def test_insert_negative_index(self):
        with pytest.raises(ValueError, match=">= 0"):
            insert_text(PRES_ID, "sh1", "x", index=-1)

    def test_insert_half_cell_raises(self):
        with pytest.raises(ValueError, match="row and col"):
            insert_text(PRES_ID, "tb1", "x", row=0)

    def test_delete_bad_range(self):
        with pytest.raises(ValueError, match="< end"):
            delete_text(PRES_ID, "sh1", start=5, end=5)

    def test_create_textbox_bad_size(self):
        with pytest.raises(ValueError, match="> 0"):
            create_textbox(PRES_ID, "s1", 0, 0, 0, 60)

    def test_create_textbox_empty_slide(self):
        with pytest.raises(ValueError):
            create_textbox(PRES_ID, "", 0, 0, 300, 60)

    def test_update_style_no_fields(self):
        with pytest.raises(ValueError, match="at least one"):
            update_text_style(PRES_ID, "sh1")
