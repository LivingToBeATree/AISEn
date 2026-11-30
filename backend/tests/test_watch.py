import json

from service import watch


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def read(self, amount=-1):
        return json.dumps(self.payload).encode("utf-8")


def test_probe_returns_oai_sync_failure_from_ready(monkeypatch):
    failure = {
        "status": "blocked",
        "kind": "oai_record",
        "error_type": "OAIRecordError",
        "error": "OAI_RECORD_BLOCKED: broken source record",
    }
    monkeypatch.setattr(
        watch.urllib.request,
        "urlopen",
        lambda *args, **kwargs: FakeResponse({
            "status": "ok",
            "oai_sync_failure": failure,
        }),
    )

    healthy, detail, reported = watch.probe()

    assert healthy is True
    assert detail == "status=200"
    assert reported == failure


def test_watch_alerts_once_for_persistent_oai_sync_failure_and_on_recovery(monkeypatch):
    messages = []
    monkeypatch.setattr(watch, "notify", messages.append)
    failure = {
        "status": "blocked",
        "kind": "oai_record",
        "error_type": "OAIRecordError",
        "error": "OAI_RECORD_BLOCKED: broken source record",
        "occurred_at": "2026-11-30T00:00:00+00:00",
    }

    signature = watch._observe_sync_failure(failure, None)
    assert signature is not None
    assert len(messages) == 1
    assert "BLOCKED" in messages[0]

    # A daily retry rewrites the timestamp but not the actual failure. Do not
    # spam the webhook with the same unresolved record on every poll.
    repeated = dict(failure, occurred_at="2026-12-01T00:00:00+00:00")
    assert watch._observe_sync_failure(repeated, signature) == signature
    assert len(messages) == 1

    assert watch._observe_sync_failure(None, signature) is None
    assert len(messages) == 2
    assert "cleared" in messages[1].lower()
