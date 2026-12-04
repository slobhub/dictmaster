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

SOURCE_URL = "https://www.edrdg.org/pub/Nihongo/JMdict_e.gz"
DICTIONARY_ID = "dev.muntashir.dictionary.jmdict.ja-en"
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
_LINK_NUMBER_POSTFIX = re.compile(r"・[0-9]+$")
_READING_INFO = {
    "gikun (meaning as reading) or jukujikun (special kanji reading)": "gikun/jukujikun",
    "out-dated or obsolete kana usage": "obsolete kana usage",
    "word containing irregular kana usage": "irregular kana usage",
}
_GLOSS_TYPES = {
    "lit": "Literal",
    "fig": "Figurative",
    "expl": "Explanation",
    "tm": "Trademark",
}
_LANGUAGES = {
    "chi": "Chinese", "dut": "Dutch", "eng": "English", "fre": "French",
    "ger": "German", "ita": "Italian", "kor": "Korean", "lat": "Latin",
    "por": "Portuguese", "rus": "Russian", "spa": "Spanish", "swe": "Swedish",
}
_GENDERS = {"m": "masculine", "f": "feminine", "n": "neuter", "uk": "unknown"}


def _text(element):
    if element is None or element.text is None:
        return ""
    return element.text.strip()


def _escape(value):
    return html.escape(str(value), quote=False)


def _styled(value):
    if not value:
        return ""
    return '<small><span style="color:#4f855c">' + _escape(value) + "</span></small>"


def _tag(label, value):
    if not value:
        return ""
    return _styled(label + ": " + str(value))


def _tag_html(label, value):
    if not value:
        return ""
    return '<small><span style="color:#4f855c">' + _escape(label) + ": " + value + "</span></small>"


def _link(term):
    term = str(term).strip()
    if not term:
        return ""
    return f'<a href="bword://{quote(term, safe="-._~")}">{_escape(term)}</a>'


def _read_forms(entry):
    kanji = []
    for element in entry.findall("k_ele"):
        value = _text(element.find("keb"))
        if not value:
            continue
        info = list(dict.fromkeys(_text(item) for item in element.findall("ke_inf") if _text(item)))
        kanji.append((value, info))

    readings = []
    for element in entry.findall("r_ele"):
        value = _text(element.find("reb"))
        if not value:
            continue
        info = []
        if element.find("re_nokanji") is not None:
            info.append("no kanji")
        info.extend(
            _READING_INFO.get(_text(item), _text(item))
            for item in element.findall("re_inf")
            if _text(item)
        )
        restrictions = list(dict.fromkeys(_text(item) for item in element.findall("re_restr") if _text(item)))
        if restrictions:
            info.append("only with " + ", ".join(restrictions))
        readings.append((value, list(dict.fromkeys(info)), restrictions))
    return kanji, readings


def _entry_keys(kanji, readings):
    keys = [value for value, _info in kanji]
    keys.extend(value for value, _info, _restrictions in readings)
    all_kanji = {value for value, _info in kanji}
    for reading, info, restrictions in readings:
        if "no kanji" in info:
            continue
        permitted = restrictions or all_kanji
        for written, _kanji_info in kanji:
            if written in permitted:
                keys.append(f"{written}・{reading}")
    return list(dict.fromkeys(keys))


def _render_sense(sense):
    parts = []

    pos = list(dict.fromkeys(_text(item) for item in sense.findall("pos") if _text(item) and _text(item) != "unclassified"))
    if pos:
        parts.append(_styled("; ".join(pos)))

    for tag, label in (("field", "Field"), ("misc", "Usage"), ("dial", "Dialect")):
        values = list(dict.fromkeys(_text(item) for item in sense.findall(tag) if _text(item)))
        if values:
            parts.append(_tag(label, "; ".join(values)))

    for item in sense.findall("s_inf"):
        value = _text(item)
        if value:
            parts.append("<i>" + _escape(value) + "</i>")

    for item in sense.findall("lsource"):
        value = _text(item)
        if not value:
            continue
        language = _LANGUAGES.get(item.get(_XML_LANG, ""), item.get(_XML_LANG, ""))
        attributes = []
        source_type = item.get("ls_type")
        if source_type:
            attributes.append(source_type)
        if item.get("ls_wasei") == "y":
            attributes.append("wasei");
        detail = (", ".join(([language] if language else []) + attributes))
        parts.append("<i>From " + _escape(value) + (" (" + _escape(detail) + ")" if detail else "") + "</i>")

    for item in sense.findall("gloss"):
        value = _text(item)
        if not value:
            continue
        gloss_type = _GLOSS_TYPES.get(item.get("g_type", ""))
        gender = _GENDERS.get(item.get("g_gend", ""), item.get("g_gend", ""))
        labels = [label for label in (gloss_type, gender) if label]
        parts.append(("<i>" + _escape("; ".join(labels)) + ":</i> " if labels else "") + _escape(value))

    for tag, label in (("stagk", "Kanji"), ("stagr", "Reading")):
        values = list(dict.fromkeys(_text(item) for item in sense.findall(tag) if _text(item)))
        if values:
            parts.append(_tag("Applies to " + label.lower(), ", ".join(values)))

    for tag, label in (("xref", "Related"), ("ant", "Antonym")):
        terms = []
        for item in sense.findall(tag):
            value = _text(item)
            if not value:
                continue
            target = _LINK_NUMBER_POSTFIX.sub("", value)
            terms.append(_link(target))
        if terms:
            parts.append(_tag_html(label, " | ".join(terms)))

    for example in sense.findall("example"):
        text = _text(example.find("ex_text"))
        sentences = [_text(item) for item in example.findall("ex_sent") if _text(item)]
        if text or sentences:
            parts.append("<div><i>Example:</i> " + _escape(text) + "<br/>" + "<br/>".join(_escape(item) for item in sentences) + "</div>")

    if not parts:
        return ""
    return "<li>" + "<br/>".join(parts) + "</li>"


def _render_entry(entry):
    kanji, readings = _read_forms(entry)
    keys = _entry_keys(kanji, readings)
    if not keys:
        return None, None

    body = []
    if kanji:
        forms = []
        for value, info in kanji:
            form = "<b>" + _escape(value) + "</b>"
            display_info = [item for item in info if item != "search-only kanji form"]
            if display_info:
                form += " <small>(" + _escape("; ".join(display_info)) + ")</small>"
            forms.append(form)
        body.append("<div>" + " | ".join(forms) + "</div>")

    if readings:
        body.append('<div><font color="green">')
        for index, (value, info, _restrictions) in enumerate(readings):
            if index:
                body.append(" | ")
            body.append(_escape(value))
            if info:
                body.append(" <small>(" + _escape("; ".join(info)) + ")</small>")
        body.append("</font></div>")

    senses = [_render_sense(sense) for sense in entry.findall("sense")]
    senses = [sense for sense in senses if sense]
    if senses:
        if len(senses) == 1:
            body.append(senses[0][4:-5])
        else:
            body.append("<ol>" + "".join(senses) + "</ol>")

    primary = kanji[0][0] if kanji else readings[0][0]
    return primary, ('<div style="margin-bottom:.45em">' + "".join(body) + "</div>", keys[1:])


class Plugin(BasePlugin):
    dictname = "JMdict (Japanese–English)"
    enumerate = False
    slob_tags = {
        TAG_LABEL: dictname,
        TAG_URI: DICTIONARY_ID,
        TAG_COPYRIGHT: (
            "JMdict English edition. Copyright © James William Breen and the "
            "Electronic Dictionary Research and Development Group (EDRDG). "
            "Licensed under the EDRDG General Dictionary Licence (CC BY-SA 4.0). "
            "Source: https://www.edrdg.org/wiki/index.php/JMdict-EDICT_Dictionary_Project"
        ),
        TAG_SOURCE: "https://www.edrdg.org/wiki/index.php/JMdict-EDICT_Dictionary_Project",
        TAG_LICENSE_NAME: "EDRDG General Dictionary Licence (CC BY-SA 4.0)",
        TAG_LICENSE_URL: "https://www.edrdg.org/edrdg/licence.html",
    }

    def __init__(self, dirname, popts=None):
        super().__init__(dirname)
        self.stages["Fetcher"] = Fetcher(self)
        self.stages["Processor"] = JMdictProcessor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["RAW_FETCHER"]),
        )


class JMdictProcessor(Processor):
    """Stream JMdict XML into linked Japanese dictionary entries."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        if self._loaded:
            return

        with gzip.GzipFile(fileobj=io.BytesIO(self._curr_row["data"]), mode="rb") as source:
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
