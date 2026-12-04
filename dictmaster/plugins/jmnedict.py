# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import gzip
import html
import io
import re
from pathlib import Path
from urllib.parse import quote

from lxml import etree

from dictmaster.plugin import BasePlugin
from dictmaster.slob_tags import (
    TAG_COPYRIGHT,
    TAG_LABEL,
    TAG_LICENSE_NAME,
    TAG_LICENSE_URL,
    TAG_SOURCE,
    TAG_URI,
)
from dictmaster.stages.fetcher import Fetcher
from dictmaster.stages.processor import Processor
from dictmaster.util import FLAGS

SOURCE_URL = "https://www.edrdg.org/pub/Nihongo/JMnedict.xml.gz"
DICTIONARY_ID = "dev.muntashir.dictionary.jmnedict.ja-en"
_LINK_NUMBER_POSTFIX = re.compile(r"・[0-9]+$")
_READING_INFO = {
    "gikun (meaning as reading) or jukujikun (special kanji reading)": "gikun/jukujikun",
    "out-dated or obsolete kana usage": "obsolete kana usage",
    "word containing irregular kana usage": "irregular kana usage",
}


def _text(element):
    if element is None or element.text is None:
        return ""
    return element.text.strip()


def _escape(value):
    return html.escape(str(value), quote=False)


def _link(term, label=None):
    term = str(term).strip()
    if not term:
        return ""
    return f'<a href="bword://{quote(term, safe="-._~")}">{_escape(label or term)}</a>'


def _render_entry(entry):
    kanji = list(dict.fromkeys(_text(item.find("keb")) for item in entry.findall("k_ele")))
    kanji = [item for item in kanji if item]

    readings = []
    for item in entry.findall("r_ele"):
        value = _text(item.find("reb"))
        if not value:
            continue
        props = []
        if item.find("re_nokanji") is not None:
            props.append("no kanji")
        info = _text(item.find("re_inf"))
        if info:
            props.append(_READING_INFO.get(info, info))
        readings.append((value, list(dict.fromkeys(props))))

    keys = list(dict.fromkeys(kanji + [reading for reading, _ in readings]))
    keys.extend(
        f"{written}・{reading}"
        for written in kanji
        for reading, _ in readings
    )
    keys = list(dict.fromkeys(keys))
    if not keys:
        return None, None

    body = ["<div><b>"]
    if kanji:
        body.append(" | ".join(_escape(item) for item in kanji))
    else:
        body.append(_escape(readings[0][0]))
    body.append("</b></div>")

    if readings:
        body.append('<div><font color="green">')
        for index, (reading, props) in enumerate(readings):
            if index:
                body.append(" | ")
            body.append(_escape(reading))
            if props:
                body.append(" <small>(" + _escape("; ".join(props)) + ")</small>")
        body.append("</font></div>")

    translations = entry.findall("trans")
    if translations:
        body.append("<ol>")
        for translation in translations:
            pieces = []
            for kind in translation.findall("name_type"):
                value = _text(kind)
                if value:
                    pieces.append("<i>" + _escape(value[:1].upper() + value[1:]) + "</i>")
            pieces.extend(_escape(_text(detail)) for detail in translation.findall("trans_det") if _text(detail))
            references = []
            for reference in translation.findall("xref"):
                value = _text(reference)
                if value:
                    target = _LINK_NUMBER_POSTFIX.sub("", value)
                    references.append(_link(target))
            if references:
                pieces.append("Related: " + " | ".join(references))
            if pieces:
                body.append("<li>" + "<br/>".join(pieces) + "</li>")
        body.append("</ol>")

    primary = kanji[0] if kanji else readings[0][0]
    return primary, ("".join(body), keys[1:])


class Plugin(BasePlugin):
    dictname = "JMnedict (Japanese Names)"
    enumerate = False
    slob_tags = {
        TAG_LABEL: dictname,
        TAG_URI: DICTIONARY_ID,
        TAG_COPYRIGHT: (
            "JMnedict/ENAMDICT. Copyright © James William Breen and the "
            "Electronic Dictionary Research and Development Group (EDRDG). "
            "Licensed under the EDRDG General Dictionary Licence (CC BY-SA 4.0). "
            "The source and license are acknowledged in the app. Source: "
            "https://www.edrdg.org/pub/Nihongo/"
        ),
        TAG_SOURCE: "https://www.edrdg.org/pub/Nihongo/",
        TAG_LICENSE_NAME: "EDRDG General Dictionary Licence (CC BY-SA 4.0)",
        TAG_LICENSE_URL: "https://www.edrdg.org/edrdg/licence.html",
    }

    def __init__(self, dirname, popts=None):
        super().__init__(dirname)
        self.stages["Fetcher"] = Fetcher(self)
        self.stages["Processor"] = JMnedictProcessor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["RAW_FETCHER"]),
        )


class JMnedictProcessor(Processor):
    """Stream JMnedict XML into linked Japanese name articles."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        if self._loaded:
            return

        compressed = self._curr_row["data"]
        with gzip.GzipFile(fileobj=io.BytesIO(compressed), mode="rb") as source:
            context = etree.iterparse(
                source,
                events=("end",),
                tag="entry",
                resolve_entities=True,
                no_network=True,
            )
            for _event, entry in context:
                word, rendered = _render_entry(entry)
                if word and rendered:
                    definition, alternatives = rendered
                    self.append(word, definition, alts=alternatives)
                parent = entry.getparent()
                if parent is not None:
                    while entry.getprevious() is not None:
                        del parent[0]
                if self._canceled:
                    break
        self._loaded = True
