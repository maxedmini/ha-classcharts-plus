"""Parse Class Charts detentions into plain dicts (shared by sensor and event)."""
from __future__ import annotations

import re
from html import unescape

STATUS = {"yes": "attended", "no": "not attended", "pending": "pending", "upscaled": "upscaled"}


def _text(value) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub("<[^<]+?>", " ", str(value or "")))).strip()


def _name(teacher) -> str | None:
    if not isinstance(teacher, dict):
        return _text(teacher) or None
    parts = [teacher.get("title"), teacher.get("first_name"), teacher.get("last_name")]
    return " ".join(p for p in parts if p) or None


def parse_detentions(data: dict | None) -> list[dict]:
    payload = (data or {}).get("detentions") or {}
    raw = payload.get("data") if isinstance(payload, dict) else payload
    out = []
    for d in raw if isinstance(raw, list) else []:
        if not isinstance(d, dict):
            continue
        lesson = d.get("lesson") if isinstance(d.get("lesson"), dict) else {}
        subject = lesson.get("subject") if isinstance(lesson.get("subject"), dict) else {}
        behaviour = d.get("lesson_pupil_behaviour") if isinstance(d.get("lesson_pupil_behaviour"), dict) else {}
        dtype = d.get("detention_type") if isinstance(d.get("detention_type"), dict) else {}
        attended = str(d.get("attended") or "").lower()
        out.append({
            "id": d.get("id"),
            "date": str(d.get("date") or "")[:10] or None,
            "time": d.get("time"),
            "length": d.get("length"),
            "location": d.get("location"),
            "type": dtype.get("name") or (d.get("detention_type") if isinstance(d.get("detention_type"), str) else None),
            "reason": _text(behaviour.get("reason")) or None,
            "subject": subject.get("name") or lesson.get("name"),
            "teacher": _name(d.get("teacher")),
            "notes": _text(d.get("notes"))[:500] or None,
            "status": STATUS.get(attended, attended or None),
        })
    return sorted(out, key=lambda d: (d["date"] or "", str(d["time"] or "")))
