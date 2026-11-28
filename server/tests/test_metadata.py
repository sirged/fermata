"""metadata.musicxml_info on compressed .mxl files."""

import zipfile

import pytest

from fermata import metadata

XML = (
    '<?xml version="1.0"?><score-partwise version="4.0">'
    "<work><work-title>score_a</work-title></work>"
    '<identification><creator type="composer">composer_a</creator></identification>'
    "</score-partwise>"
)


def _mxl(tmp_path, xml: str):
    path = tmp_path / "score.mxl"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("META-INF/container.xml", "<container/>")
        z.writestr("score.xml", xml)
    return path


def test_an_mxl_gives_its_title_and_composer(tmp_path):
    assert metadata.musicxml_info(_mxl(tmp_path, XML)) == ("score_a", "composer_a")


def test_an_mxl_member_past_the_cap_is_not_read(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(metadata, "MUSICXML_MEMBER_LIMIT", len(XML) - 1)

    assert metadata.musicxml_info(_mxl(tmp_path, XML)) == (None, None)
    assert "score.xml" in caplog.text


@pytest.mark.parametrize("exc", [RuntimeError("File is encrypted"), NotImplementedError("deflate64")])
def test_an_unreadable_mxl_member_gives_no_title_instead_of_raising(tmp_path, monkeypatch, exc):
    def refuse(*_args, **_kwargs):
        raise exc

    monkeypatch.setattr(metadata, "read_capped", refuse)
    assert metadata.musicxml_info(_mxl(tmp_path, XML)) == (None, None)
