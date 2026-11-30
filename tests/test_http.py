import io
import socket
import time
import urllib.error
import urllib.request

import pytest

from anki_sentence_cards.sources import http


class FakeResp:
    def __init__(self, body=b"{}"):
        self._body = body

    def read(self, amount=None):
        return self._body if amount is None else self._body[:amount]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def transport(monkeypatch):
    """Replaces the one function that touches the network; records calls."""
    state = {"calls": [], "script": [], "sleeps": []}

    def fake_open(req, timeout):
        state["calls"].append((req, timeout))
        item = state["script"].pop(0) if len(state["script"]) > 1 else state["script"][0]
        if isinstance(item, BaseException):
            raise item
        return FakeResp(item)

    monkeypatch.setattr(http, "_urlopen", fake_open)
    monkeypatch.setattr(http, "_sleep", lambda s: state["sleeps"].append(s))
    return state


def _http_error(code):
    return urllib.error.HTTPError("http://x", code, "err", {}, io.BytesIO(b""))


def test_get_json_ok_and_params_encoded(transport):
    transport["script"] = [b'{"a": 1}']
    assert http.get_json("http://x/y", {"q": "a b"}) == {"a": 1}
    req, timeout = transport["calls"][0]
    assert req.full_url == "http://x/y?q=a+b"
    assert timeout <= 10


def test_post_form_sends_body_and_headers(transport):
    transport["script"] = [b"[]"]
    http.post_form("http://x", {"t": "hi"}, headers={"Authorization": "K"})
    req, _ = transport["calls"][0]
    assert req.data == b"t=hi"
    assert req.get_header("Authorization") == "K"


def test_get_bytes(transport):
    transport["script"] = [b"\x00\x01"]
    assert http.get_bytes("http://x") == b"\x00\x01"


def test_timeout_raises_source_error(transport):
    transport["script"] = [socket.timeout("timed out")]
    with pytest.raises(http.SourceError):
        http.get_json("http://x")


def test_retries_twice_then_raises(transport):
    transport["script"] = [urllib.error.URLError("down")]
    with pytest.raises(http.SourceError):
        http.get_json("http://x")
    assert len(transport["calls"]) == 3
    assert len(transport["sleeps"]) == 2


def test_recovers_on_second_attempt(transport):
    transport["script"] = [socket.timeout(), b'{"ok": true}']
    assert http.get_json("http://x") == {"ok": True}
    assert len(transport["calls"]) == 2


def test_http_500_raises_source_error(transport):
    transport["script"] = [_http_error(500)]
    with pytest.raises(http.SourceError) as e:
        http.get_json("http://x")
    assert "500" in str(e.value)
    assert len(transport["calls"]) == 3


def test_http_4xx_not_retried(transport):
    transport["script"] = [_http_error(403)]
    with pytest.raises(http.SourceError):
        http.get_json("http://x")
    assert len(transport["calls"]) == 1


def test_bad_json_raises_source_error(transport):
    transport["script"] = [b"<html>oops</html>"]
    with pytest.raises(http.SourceError):
        http.get_json("http://x")


def test_timeout_is_capped_at_10(transport):
    transport["script"] = [b"{}"]
    http.get_json("http://x", timeout=999)
    assert transport["calls"][0][1] == 10


def test_error_text_has_no_url_or_traceback(transport):
    transport["script"] = [urllib.error.URLError("boom")]
    with pytest.raises(http.SourceError) as e:
        http.get_json("http://secret.example/path?key=SECRET")
    assert "SECRET" not in str(e.value)
    assert "Traceback" not in str(e.value)


def test_bad_url_raises_source_error(transport):
    transport["script"] = [ValueError("unknown url type")]
    with pytest.raises(http.SourceError):
        http.get_json("nonsense")


def test_http_error_is_closed(transport):
    closed = []
    err = _http_error(403)
    err.close = lambda: closed.append(1)
    transport["script"] = [err]
    with pytest.raises(http.SourceError):
        http.get_json("http://x")
    assert closed


def test_real_network_is_blocked_by_default():
    with pytest.raises(AssertionError, match="network in test"):
        http._urlopen(None, 1)


def test_requests_to_one_host_are_limited(monkeypatch):
    """Двадцать слов в шести потоках не должны стучать в Reverso шестью сокетами."""
    import threading
    lock = threading.Lock()
    state = {"now": 0, "max": 0}

    def fake_open(req, timeout):
        with lock:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
        time.sleep(0.03)
        with lock:
            state["now"] -= 1
        return FakeResp(b"{}")

    monkeypatch.setattr(http, "_urlopen", fake_open)
    threads = [threading.Thread(target=http.get_json, args=("https://one.invalid/%d" % i,))
               for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert state["max"] <= http.PER_HOST


def test_different_hosts_do_not_wait_for_each_other(monkeypatch):
    import threading
    lock = threading.Lock()
    state = {"now": 0, "max": 0}

    def fake_open(req, timeout):
        with lock:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
        time.sleep(0.05)
        with lock:
            state["now"] -= 1
        return FakeResp(b"{}")

    monkeypatch.setattr(http, "_urlopen", fake_open)
    threads = [threading.Thread(target=http.get_json, args=("https://host%d.invalid/x" % i,))
               for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert state["max"] == 4


def test_a_flood_of_a_response_is_refused(transport):
    """Nothing this add-on asks for is big. A service that answers with a
    gigabyte — broken, hostile or redirected somewhere else — must not be
    read into memory."""
    transport["script"] = [b"x" * (http.MAX_BYTES + 1)]
    with pytest.raises(http.SourceError, match="слишком много"):
        http.get_bytes("https://x/y")
    assert len(transport["calls"]) == 1  # and not retried twice more
    transport["script"] = [b"x" * http.MAX_BYTES]
    assert len(http.get_bytes("https://x/y")) == http.MAX_BYTES


def _redirect(from_url, to_url):
    req = urllib.request.Request(from_url, headers={"Authorization": "DeepL-Auth-Key secret"})
    handler = http._DropAuthOnHostChange()
    return handler.redirect_request(req, io.BytesIO(b""), 302, "Found", {}, to_url)


def test_the_key_does_not_follow_a_redirect_to_another_host():
    """urllib re-sends every header on a redirect, so a redirect away from
    DeepL would hand the user's key to whoever answers."""
    new = _redirect("https://api-free.deepl.com/v2/translate", "https://evil.test/v2")
    assert new.get_header("Authorization") is None


def test_the_key_survives_a_redirect_inside_the_same_host():
    new = _redirect("https://api-free.deepl.com/v2/translate",
                    "https://api-free.deepl.com/v2/translate/")
    assert new.get_header("Authorization") == "DeepL-Auth-Key secret"
