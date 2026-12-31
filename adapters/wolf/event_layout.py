"""Walk the unpacked WOLF 3.739 sample layout. Only command boundaries confer ownership."""
from __future__ import annotations

import os
import struct
from collections.abc import Iterator
from itertools import groupby


class InvalidLayout(ValueError):
    """Fall back to unassigned messages when a record cannot be verified."""


class EventReader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0
        self.event_ids: set[int] = set()

    def skip(self, size: int):
        self.pos += size
        if self.pos > len(self.data):
            raise InvalidLayout("truncated record")

    def expect(self, marker: bytes):
        if not self.data.startswith(marker, self.pos):
            raise InvalidLayout(f"unexpected marker at {self.pos}")
        self.pos += len(marker)

    def byte(self) -> int:
        self.skip(1)
        return self.data[self.pos - 1]

    def uint(self) -> int:
        self.skip(4)
        return struct.unpack_from("<I", self.data, self.pos - 4)[0]

    def string(self) -> bytes:
        size = self.uint()
        if not size:
            raise InvalidLayout("missing string terminator")
        start = self.pos
        self.skip(size - 1)
        self.expect(b"\0")
        return self.data[start:self.pos - 1]

    def event(self, header_size: int) -> tuple[int, str]:
        event_id = self.uint()
        if event_id > 0x7fffffff or event_id in self.event_ids:
            raise InvalidLayout("invalid or duplicate event ID")
        self.event_ids.add(event_id)
        self.skip(header_size)
        name = self.string()
        if len(name) > 8192 or b"\0" in name:
            raise InvalidLayout("invalid event name")
        try:
            return event_id, name.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise InvalidLayout("unknown event name encoding") from exc

    def route(self):
        for _ in range(self.uint()):
            self.skip(1)  # movement opcode
            self.skip(4 * self.byte())
            self.expect(b"\x01\x00")

    def commands(self, event_id: int, name: str, page: int | None) -> Iterator[tuple[int, dict]]:
        for index in range(self.uint()):
            start = self.pos
            count = self.byte()
            if not count:
                raise InvalidLayout("missing command ID")
            code = self.uint()
            self.skip(4 * (count - 1) + 1)  # remaining integer arguments and indent
            for _ in range(self.byte()):
                self.string()
            route_flag = self.byte()
            if route_flag == 1 and code == 201:
                self.skip(6)
                self.route()
            elif route_flag:
                raise InvalidLayout("unexpected movement route")
            self.expect(b"\0")
            if code in (101, 102):
                yield start, dict(event_id=event_id, event_name=name, page=page, command_index=index)

    def map_events(self):
        self.string()  # tileset label
        self.skip(4)
        width, height, events = self.uint(), self.uint(), self.uint()
        self.skip(4)
        layers = self.uint()
        if not width or not height or not layers:
            raise InvalidLayout("invalid map dimensions")
        self.skip(width * height * layers * 4)
        for _ in range(events):
            self.expect(b"\x6f\x39\x30\0\0")
            event_id, name = self.event(0)
            self.skip(8)  # x, y
            pages = self.uint()
            self.skip(4)
            for page in range(pages):
                self.expect(b"\x79")
                self.skip(4)  # graphic ID
                self.string()  # character image
                self.skip(47)  # graphic settings, conditions and movement flags
                self.route()
                yield from self.commands(event_id, name, page)
                self.expect(b"\x03\0\0\0")
                self.skip(3)
                self.expect(b"\x7a")
            self.expect(b"\x70")
        self.expect(b"\x66")

    def strings(self):
        for _ in range(self.uint()):
            self.string()

    def common_events(self):
        for _ in range(self.uint()):
            self.expect(b"\x8e")
            event_id, name = self.event(11)
            yield from self.commands(event_id, name, None)
            self.string()
            self.string()
            self.expect(b"\x8f")
            # Parameter labels, types, option names/values and defaults.
            self.strings()
            self.skip(self.uint())
            for _ in range(self.uint()):
                self.strings()
            for _ in range(self.uint()):
                self.skip(4 * self.uint())
            self.skip(4 * self.uint())
            self.expect(b"\x90")
            self.skip(4)
            for _ in range(100):  # self-variable names
                self.string()
            self.expect(b"\x91")
            self.string()
            self.expect(b"\x92")
            self.string()
            self.skip(4)
            self.expect(b"\x92")
        self.expect(b"\x92")

    def text_commands(self, is_map: bool) -> Iterator[tuple[int, dict]]:
        if is_map:
            yield from self.map_events()
        else:
            yield from self.common_events()
        if self.pos != len(self.data):
            raise InvalidLayout("unexpected trailing data")


def _event_key(entry):
    source = entry["source"]
    return source["event_id"], source["page"]


def event_scenes(rel: str, entries: list[dict]) -> Iterator[dict]:
    file_label = os.path.splitext(os.path.basename(rel))[0]
    start = 0
    for (event_id, page), group in groupby(entries, _event_key):
        rows = list(group)
        scene = dict(file=rel, scene_id=rel, label=file_label, count=len(rows), entries=rows)
        if event_id is not None:
            name = rows[0]["source"]["event_name"]
            if page is None:
                key = f"ce{event_id}"
                label = f"公共事件 {event_id} {name}"
            else:
                key = f"ev{event_id}_p{page}"
                label = f"{file_label} · 事件 {event_id} {name} · 第 {page + 1} 页"
            scene.update(scene_id=f"{rel}::{key}", label=label.strip(), event_id=event_id,
                         event_name=name, page=page, context_scene_id=rel)
            # Older proofreading hashes used the entire file as one scene.
            if start:
                rows[0]["context_prev_src"] = entries[start - 1]["text"]
            if start + len(rows) < len(entries):
                rows[-1]["context_next_src"] = entries[start + len(rows)]["text"]
        yield scene
        start += len(rows)
