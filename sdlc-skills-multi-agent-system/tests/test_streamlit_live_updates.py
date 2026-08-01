import queue

from ui.streamlit_app import drain_live_events


class FakeStatusBox:
    def __init__(self):
        self.messages = []

    def write(self, message):
        self.messages.append(message)


def test_drain_live_events_renders_queued_events_on_caller_thread():
    events = queue.Queue()
    events.put(("TEXT", "agent output"))
    events.put(("TOOL_CALL", {"name": "read_file", "args": {"path": "README.md"}}))
    events.put(("STATUS_CHANGE", {"title": "Build", "status": "IN_PROGRESS"}))
    status_box = FakeStatusBox()

    assert drain_live_events(events, status_box) == 3
    assert len(status_box.messages) == 3
    assert "agent output" in status_box.messages[0]
    assert "read_file" in status_box.messages[1]
    assert "Build" in status_box.messages[2]
    assert events.empty()
