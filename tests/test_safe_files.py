import pytest

from safe_files import max_svg_bytes, validate_svg_bytes

VALID = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></svg>'

def test_svg_over_two_megabytes_is_accepted_when_memory_budget_allows():
    payload = VALID.replace(b"</svg>", b"<!--" + b"x" * (2 * 1024 * 1024) + b"--></svg>")
    if len(payload) <= max_svg_bytes():
        assert "<svg" in validate_svg_bytes(payload, require_viewbox=True)

def test_svg_rejects_malformed_xml_and_active_content():
    with pytest.raises(ValueError, match="Malformed SVG"):
        validate_svg_bytes(b"<svg><path></svg>")
    with pytest.raises(ValueError, match="active"):
        validate_svg_bytes(b'<svg viewBox="0 0 1 1"><script>alert(1)</script></svg>')

def test_svg_rejects_external_resources_and_extreme_viewboxes():
    with pytest.raises(ValueError, match="External"):
        validate_svg_bytes(b'<svg viewBox="0 0 1 1"><image href="https://example.com/a.png"/></svg>')
    with pytest.raises(ValueError, match="viewBox"):
        validate_svg_bytes(b'<svg viewBox="0 0 1000000000 1"/>')

def test_svg_size_budget_is_adaptive_and_never_exceeds_global_file_limit():
    assert 4 * 1024 * 1024 <= max_svg_bytes() <= 64 * 1024 * 1024
