"""Unlike the other Stage 2 tests (which inject a fake transport to skip the
network entirely), this one checks the real `_socket_transport` function
itself: that a GET sends a bounded Range header and reads at most
MAX_PREFIX_BYTES, which is the actual mechanism behind "never download an
entire file during access checking". http.client is mocked here (no socket
is opened), so this is still fully offline.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from ingestion_agent.access import http_utils as http


def _fake_response(status=200, headers=None, read_return=b"x" * 100):
    resp = MagicMock()
    resp.status = status
    resp.getheaders.return_value = list((headers or {}).items())
    resp.read.return_value = read_return
    return resp


def test_get_sends_bounded_range_header() -> None:
    fake_conn = MagicMock()
    fake_conn.getresponse.return_value = _fake_response()
    with patch("http.client.HTTPSConnection", return_value=fake_conn):
        http._socket_transport("GET", "https://example.org/huge-file.bin", timeout=5.0)
    _method, _path, sent_headers = fake_conn.request.call_args[0][0], fake_conn.request.call_args[0][1], fake_conn.request.call_args[1]["headers"]
    assert sent_headers["Range"] == f"bytes=0-{http.MAX_PREFIX_BYTES - 1}"


def test_get_reads_at_most_max_prefix_bytes() -> None:
    fake_conn = MagicMock()
    fake_conn.getresponse.return_value = _fake_response()
    with patch("http.client.HTTPSConnection", return_value=fake_conn):
        http._socket_transport("GET", "https://example.org/huge-file.bin", timeout=5.0)
    fake_conn.getresponse.return_value.read.assert_called_once_with(http.MAX_PREFIX_BYTES)


def test_head_sends_no_range_header_and_does_not_read_body() -> None:
    fake_conn = MagicMock()
    fake_conn.getresponse.return_value = _fake_response()
    with patch("http.client.HTTPSConnection", return_value=fake_conn):
        http._socket_transport("HEAD", "https://example.org/huge-file.bin", timeout=5.0)
    sent_headers = fake_conn.request.call_args[1]["headers"]
    assert "Range" not in sent_headers
    fake_conn.getresponse.return_value.read.assert_not_called()


def test_connection_is_always_closed() -> None:
    fake_conn = MagicMock()
    fake_conn.getresponse.return_value = _fake_response()
    with patch("http.client.HTTPSConnection", return_value=fake_conn):
        http._socket_transport("GET", "https://example.org/f.pdf", timeout=5.0)
    fake_conn.close.assert_called_once()
