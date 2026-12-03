# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import html
import re
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit

from dictmaster.plugin import BasePlugin
from dictmaster.slob_tags import (
    TAG_COPYRIGHT,
    TAG_LABEL,
    TAG_LICENSE_NAME,
    TAG_LICENSE_URL,
    TAG_SOURCE,
    TAG_URI,
)
from dictmaster.stages.fetcher import ZipFetcher
from dictmaster.stages.processor import Processor
from dictmaster.stages.unzipper import Unzipper
from dictmaster.util import FLAGS

SOURCE_URL = "https://foldoc.org/foldoc.tar.gz"
DICTIONARY_ID = "dev.muntashir.dictionary.foldoc.en"
SITE_URL = "https://foldoc.org/"

# Small, theme-independent styles for the semantic markup emitted below.
_STYLES = (
    "<style>"
    ".foldoc p{margin:.45em 0}"
    ".foldoc .subject{font-style:italic;opacity:.78}"
    ".foldoc .updated{font-size:.9em;opacity:.72}"
    ".foldoc pre{white-space:pre-wrap;overflow-wrap:anywhere}"
    "</style>"
)

_ENTITY_RE = re.compile(r"&amp;([A-Za-z0-9_]+;)")
_SUBJECT_RE = re.compile(r"^(\d+\. )?&lt;([^@]+?)&gt;")
_DATE_RE = re.compile(r"^\((\d{4}-\d{2}-\d{2})\)")
_INTERNAL_REF_RE = re.compile(r"\{([^{}]+)\}")
_EXTERNAL_REF_RE = re.compile(r"\{([^{}]+?)\s+\(([^{}]*)\)\}", re.S)
_BARE_EXTERNAL_REF_RE = re.compile(r"\{\(([^{}]+)\)\}")
_RFC_RE = re.compile(r"\{\(rfc:([^)]*)\)\}", re.I)
_IMAGE_RE = re.compile(r"\{([^{}]+?)\s+\(img:([^{}]+?)\)\}")
_NEWS_RE = re.compile(r"\{news:([^{}]+)\}")
_ITALIC_RE = re.compile(r"__(.+?)__", re.S)


def _text_to_html(text):
    escaped = html.escape(text, quote=False)
    # FOLDOC source deliberately uses named character entities.
    return _ENTITY_RE.sub(r"&\1", escaped)


def _target_link(label, target):
    label_html = _text_to_html(label)
    if target.startswith(("http://", "https://", "mailto:")):
        href = target
    elif target.startswith("/") or target.endswith(".html"):
        href = urljoin(SITE_URL, target)
    else:
        href = quote(target.replace("\n", " "), safe="-._~")
    return f'<a href="{html.escape(href, quote=True)}">{label_html}</a>'


def _image_html(match):
    source = match.group(2)
    if not urlsplit(source).scheme:
        source = urljoin(SITE_URL, source)
    caption = _text_to_html(match.group(1))
    return (
        '<figure><img src="'
        + html.escape(source, quote=True)
        + '" alt="'
        + caption
        + '"><figcaption>'
        + caption
        + "</figcaption></figure>"
    )


def _format_references(text):
    # Protect literal braces as Foldoc.pm does before converting references.
    text = text.replace(r"\{", "\x01").replace(r"\}", "\x02")
    text = _RFC_RE.sub(
        lambda match: "{Full text (https://www.ietf.org/rfc/rfc"
        + match.group(1)
        + ".txt)}",
        text,
    )
    text = _IMAGE_RE.sub(_image_html, text)
    text = _NEWS_RE.sub(
        lambda match: _target_link(
            match.group(1), "https://groups.google.com/group/" + match.group(1)
        ),
        text,
    )
    text = _BARE_EXTERNAL_REF_RE.sub(
        lambda match: "<em>" + _target_link(match.group(1), match.group(1)) + "</em>",
        text,
    )
    text = _EXTERNAL_REF_RE.sub(
        lambda match: "<em>"
        + _target_link(match.group(1), match.group(2))
        + "</em>",
        text,
    )
    text = _INTERNAL_REF_RE.sub(
        lambda match: _target_link(match.group(1), match.group(1)),
        text,
    )
    text = _ITALIC_RE.sub(r"<i>\1</i>", text)
    return text.replace("\x01", "{").replace("\x02", "}").replace(r"\}", "}")


def _render_entry(term, source_lines):
    rendered = []
    preformatted = []
    in_pre = False

    def close_pre():
        nonlocal in_pre
        if in_pre:
            rendered.append("<pre>" + "\n".join(preformatted) + "</pre>")
            preformatted.clear()
            in_pre = False

    for source_line in source_lines:
        line = source_line[1:] if source_line.startswith("\t") else source_line
        line_html = _text_to_html(line)

        if line.startswith((" ", "\t")):
            in_pre = True
            preformatted.append(line_html)
            continue

        close_pre()
        if not line:
            rendered.append("<p></p>")
            continue

        subject = _SUBJECT_RE.match(line_html)
        if subject:
            number = subject.group(1) or ""
            rendered.append(
                '<p class="subject">&lt;<i>'
                + number
                + subject.group(2)
                + "</i>&gt;</p><p>"
            )
            continue

        date = _DATE_RE.match(line)
        if date:
            rendered.append(
                '<p class="updated">Last updated: '
                + date.group(1)
                + "</p>"
                + line_html[date.end():]
            )
            continue
        rendered.append(line_html)

    close_pre()
    body = _format_references("\n".join(rendered))
    return (
        _STYLES
        + '<div class="foldoc"><b>'
        + _text_to_html(term)
        + "</b><br/>"
        + body
        + "</div>"
    )


class Plugin(BasePlugin):
    dictname = "Free On-line Dictionary of Computing (FOLDOC)"
    enumerate = False
    slob_tags = {
        TAG_LABEL: dictname,
        TAG_URI: DICTIONARY_ID,
        TAG_COPYRIGHT: (
            "FOLDOC © Denis Howe 1985–2025. Licensed under the GNU Free "
            "Documentation License 1.1 or later, with no invariant sections "
            "or cover texts; the license is included as a dictionary entry."
        ),
        TAG_SOURCE: "https://foldoc.org/source.html",
        TAG_LICENSE_NAME: "GNU Free Documentation License 1.1 or later",
        TAG_LICENSE_URL: "https://www.gnu.org/licenses/fdl-1.1.html",
    }

    def __init__(self, dirname, popts=None):
        super().__init__(dirname)
        self.stages["Fetcher"] = ZipFetcher(self)
        self.stages["Unzipper"] = Unzipper(self)
        self.stages["Processor"] = FoldocProcessor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["ZIP_FETCHER"]),
        )


class FoldocProcessor(Processor):
    """Render the official FOLDOC source markup into styled HTML entries."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        source = Path(self._curr_row["uri"])
        if source.name != "Dictionary" or self._loaded:
            return

        lines = self._curr_row["data"].decode("utf-8").splitlines()
        index = 0
        while index < len(lines):
            if not lines[index] or lines[index].startswith("\t"):
                index += 1
                continue

            term = lines[index]
            index += 1
            body = []
            while index < len(lines) and (not lines[index] or lines[index].startswith("\t")):
                body.append(lines[index])
                index += 1

            definition = _render_entry(term, body)
            self.append(term, definition)
            if self._canceled:
                break

        self._loaded = True
