"""Snapshot fields from saved HTML, without a browser.

The live agent reads a page with JavaScript. Tests of board fixtures cannot rely
on that machine having Chrome, so this small parser does the same label lookup in
Python: label[for], wrapping label, aria-label, aria-labelledby, placeholder.

A fixture that is refreshed from a redesigned board and no longer fills is the
point: the test turns red before a real application does.
"""

from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser


class _Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.fields: list[dict] = []
        self.labels: dict[str, str] = {}
        self.label_stack: list[str] = []
        self.current_label: str | None = None
        self.current_field: dict | None = None
        self.current_select: dict | None = None
        self.option_text = ""
        self.skip_depth = 0
        self.legend = ""
        self.in_legend = False
        self.legend_stack: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        data = {name.lower(): (value or "") for name, value in attrs}
        if tag in ("script", "style", "svg"):
            self.skip_depth += 1
            return
        if tag == "label":
            self.current_label = data.get("for") or None
            if self.current_label:
                self.labels[self.current_label] = ""
            self.label_stack.append("")
        elif tag == "legend":
            self.in_legend = True
            self.legend = ""
        elif tag == "input":
            kind = (data.get("type") or "text").lower()
            if kind == "hidden":
                return
            field = {
                "tag": "input",
                "type": kind,
                "name": data.get("name", ""),
                "id": data.get("id", ""),
                "label": data.get("aria-label", ""),
                "placeholder": data.get("placeholder", ""),
                "required": "required" in data,
                "value": data.get("value", ""),
                "choices": None,
                "role": "combobox" if data.get("role") == "combobox" else "",
                "_labelledby": data.get("aria-labelledby", ""),
                "legend": self.legend,
            }
            self.fields.append(field)
            self.current_field = field
            if kind in ("submit", "button", "reset"):
                self.current_field = None
        elif tag == "textarea":
            field = {
                "tag": "textarea",
                "type": "textarea",
                "name": data.get("name", ""),
                "id": data.get("id", ""),
                "label": data.get("aria-label", ""),
                "placeholder": data.get("placeholder", ""),
                "required": "required" in data,
                "value": "",
                "choices": None,
                "role": "",
                "_labelledby": data.get("aria-labelledby", ""),
            }
            self.fields.append(field)
            self.current_field = field
        elif tag == "select":
            field = {
                "tag": "select",
                "type": "select-one",
                "name": data.get("name", ""),
                "id": data.get("id", ""),
                "label": data.get("aria-label", ""),
                "placeholder": "",
                "required": "required" in data,
                "value": "",
                "choices": [],
                "role": "",
                "_labelledby": data.get("aria-labelledby", ""),
            }
            self.fields.append(field)
            self.current_field = field
            self.current_select = field
        elif tag == "option" and self.current_select is not None:
            self.option_text = ""

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        text = unescape(data).strip()
        if not text:
            return
        if self.in_legend:
            self.legend = (self.legend + " " + text).strip()
        if self.current_label is not None:
            self.labels[self.current_label] = (
                self.labels.get(self.current_label, "") + " " + text
            ).strip()
        if self.label_stack:
            self.label_stack[-1] = (self.label_stack[-1] + " " + text).strip()
            if self.current_field is not None and not self.current_field.get("label"):
                self.current_field["label"] = self.label_stack[-1]
        if self.current_select is not None:
            self.option_text += text

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "svg") and self.skip_depth:
            self.skip_depth -= 1
            return
        if tag == "option" and self.current_select is not None:
            text = self.option_text.strip()
            if text:
                self.current_select["choices"].append(text)
            self.option_text = ""
        elif tag == "select":
            self.current_select = None
            self.current_field = None
        elif tag == "legend":
            self.in_legend = False
        elif tag in ("label", "input", "textarea"):
            if tag == "label":
                self.current_label = None
                if self.label_stack:
                    self.label_stack.pop()
            self.current_field = None


def fields_from_html(html: str) -> list[dict]:
    """Raw fields in the shape parse_fields() expects, plus frame=0 and selectors."""
    collector = _Collector()
    collector.feed(html)
    out: list[dict] = []
    for index, field in enumerate(collector.fields):
        field_id = field.get("id") or ""
        label = collector.labels.get(field_id, "")
        if not label and field_id in collector.labels:
            label = collector.labels[field_id]
        if not label:
            label = field.get("label") or ""
        if not label and field.get("_labelledby"):
            parts = [collector.labels.get(token, "") for token in field["_labelledby"].split()]
            label = " ".join(part for part in parts if part)
        if not label:
            label = field.get("placeholder") or ""
        label = re.sub(r"\s+", " ", label).strip()
        field.pop("_labelledby", None)
        field["label"] = label
        field["index"] = index
        field["selector"] = f'[data-lamarin="{index}"]'
        field["group"] = field["name"] if field["type"] in ("radio", "checkbox") else ""
        field["group_label"] = (field.pop("legend", "") or label) if field.get("group") else ""
        field.pop("legend", None)
        field["disabled"] = False
        field["frame"] = 0
        out.append(field)
    return out
