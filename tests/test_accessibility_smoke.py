from html.parser import HTMLParser

from fastapi.testclient import TestClient

from humanity_os.app import create_app


class WorkspaceAccessibilityParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.labels = set()
        self.controls = []
        self.buttons = []
        self._label_depth = 0
        self._button_stack = []
        self.main_count = 0
        self.named_nav_count = 0

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if attributes.get("id"):
            self.ids.append(attributes["id"])
        if tag == "label":
            self._label_depth += 1
            if attributes.get("for"):
                self.labels.add(attributes["for"])
        if tag in {"input", "textarea", "select"} and not (tag == "input" and attributes.get("type") == "hidden"):
            self.controls.append({
                "id": attributes.get("id"),
                "aria_label": attributes.get("aria-label"),
                "inside_label": self._label_depth > 0,
            })
        if tag == "button":
            self._button_stack.append({
                "aria_label": attributes.get("aria-label"),
                "text": "",
            })
        if tag == "main":
            self.main_count += 1
        if tag == "nav" and (attributes.get("aria-label") or attributes.get("aria-labelledby")):
            self.named_nav_count += 1

    def handle_data(self, data):
        for button in self._button_stack:
            button["text"] += data

    def handle_endtag(self, tag):
        if tag == "label" and self._label_depth:
            self._label_depth -= 1
        if tag == "button" and self._button_stack:
            self.buttons.append(self._button_stack.pop())


def test_workspace_controls_have_programmatic_labels_and_named_actions(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    html = client.get("/").text
    parser = WorkspaceAccessibilityParser()
    parser.feed(html)

    assert parser.main_count == 1
    assert parser.named_nav_count >= 1
    assert len(parser.ids) == len(set(parser.ids)), "HTML ids must be unique"
    assert parser.controls
    for control in parser.controls:
        assert control["id"], f"Unidentified form control: {control}"
        assert control["aria_label"] or control["id"] in parser.labels or control["inside_label"], (
            f"Form control has no programmatic label: {control}"
        )
    assert parser.buttons
    for button in parser.buttons:
        assert button["aria_label"] or button["text"].strip(), (
            f"Button has no accessible name: {button}"
        )


def test_workspace_styles_keep_keyboard_focus_and_reduced_motion_support(tmp_path):
    client = TestClient(
        create_app(str(tmp_path / "workspace.sqlite3")),
        client=("127.0.0.1", 50000),
    )
    css = client.get("/static/styles.css").text
    assert ":focus-visible" in css
    assert "prefers-reduced-motion:reduce" in css
