# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import html
import re
from collections import OrderedDict
from urllib.parse import quote

import yaml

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

SOURCE_URL = (
    "https://raw.githubusercontent.com/mhagiwara/cc-kedict/"
    "625a7556e7579d415727358d5b6e873aa5a50338/kedict.yml"
)
DICTIONARY_ID = "dev.muntashir.dictionary.cc-kedict.ko-en"


class _Yaml12SafeLoader(yaml.SafeLoader):
    """Use YAML 1.2 boolean spellings so words like `on` remain text."""


_Yaml12SafeLoader.yaml_implicit_resolvers = {
    key: [
        (tag, pattern)
        for tag, pattern in resolvers
        if tag != "tag:yaml.org,2002:bool"
    ]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
_Yaml12SafeLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool",
    re.compile(r"^(?:true|false)$", re.IGNORECASE),
    list("tTfF"),
)

_POS_NAMES = {
    "n": "noun",
    "v": "verb",
    "a": "adjective",
    "adv": "adverb",
    "propn": "proper noun",
    "det": "determiner",
    "pron": "pronoun",
    "part": "particle",
    "pref": "prefix",
    "suf": "suffix",
    "num": "numeral",
    "intj": "interjection",
    "abbrev": "abbreviation",
}
_POS_ORDER = {
    "n": 0, "v": 1, "a": 2, "adv": 3, "pron": 4, "det": 5,
    "part": 6, "pref": 7, "suf": 8, "num": 9, "propn": 10,
    "intj": 11, "abbrev": 12,
}
_CONJ_LABELS = (
    "Formal non-polite",
    "Informal non-polite",
    "Informal polite",
    "Formal polite",
)

_STYLES = (
    "<style>"
    ".kedic .head{font-size:1.08em;margin:0 0 .3em}"
    ".kedic .meta{opacity:.76;font-size:.94em;margin:.15em 0}"
    ".kedic .pos{color:#4f855c;margin:.55em 0 .2em}"
    ".kedic ol{margin:.15em 0;padding-left:1.45em}"
    ".kedic li{margin:.2em 0}"
    ".kedic .example{margin:.22em 0 .38em 1em}"
    ".kedic .korean{font-size:1.02em}"
    ".kedic .romanization{opacity:.72;font-style:italic}"
    ".kedic .translation{margin-left:.3em}"
    ".kedic .section{margin-top:.35em}"
    ".kedic .section-name{font-style:italic;opacity:.8}"
    ".kedic ul{margin:.1em 0;padding-left:1.25em}"
    "</style>"
)


def _esc(value):
    return html.escape(str(value), quote=False)


def _link(term):
    term = str(term).strip()
    if not term:
        return ""
    return f'<a href="bword://{quote(term, safe="-._~")}">{_esc(term)}</a>'


def _render_definition(definition):
    return _esc(definition).replace("\\n", "<br/>")


def _render_examples(examples):
    result = []
    for example in examples or []:
        korean = _esc(example.get("example", ""))
        romanization = _esc(example.get("transliteration", ""))
        translation = _esc(example.get("translation", ""))
        lines = []
        if korean:
            lines.append(f'<span class="korean">{korean}</span>')
        if romanization:
            lines.append(f'<span class="romanization">{romanization}</span>')
        if translation:
            lines.append(f'<span class="translation">{translation}</span>')
        if lines:
            result.append('<div class="example">' + "<br/>".join(lines) + "</div>")
    return "".join(result)


def _render_article(word, records):
    romaja = list(dict.fromkeys(record.get("romaja", "") for record in records if record.get("romaja")))
    hanja = list(dict.fromkeys(record.get("hanja", "") for record in records if record.get("hanja")))
    head = '<div class="head"><b>' + _esc(word) + "</b>"
    if hanja:
        head += ' <span class="meta">' + _esc("; ".join(hanja)) + "</span>"
    if romaja:
        head += ' <span class="romanization">' + _esc("; ".join(romaja)) + "</span>"
    head += "</div>"

    by_pos = OrderedDict()
    for record in records:
        pos = record.get("pos", "")
        group = by_pos.setdefault(pos, {"defs": [], "notes": [], "tags": [], "syns": [], "ants": [], "rels": [], "cf": [], "ders": [], "conj": []})
        group["defs"].extend(record.get("defs") or [])
        for key in ("notes", "tags", "syns", "ants", "rels", "cf", "ders"):
            group[key].extend(record.get(key) or [])
        if record.get("conj"):
            group["conj"].append(record["conj"])

    body = []
    for pos in sorted(by_pos, key=lambda item: (_POS_ORDER.get(item, 99), item)):
        data = by_pos[pos]
        body.append('<div class="pos">' + _esc(_POS_NAMES.get(pos, pos or "entry")) + "</div><ol>")
        for definition in data["defs"]:
            if isinstance(definition, str):
                definition = {"def": definition}
            text = definition.get("def", "")
            body.append("<li>" + _render_definition(text) + _render_examples(definition.get("examples")) + "</li>")
        body.append("</ol>")

        for key, title in (("notes", "Notes"), ("syns", "Synonyms"), ("ants", "Antonyms"),
                           ("rels", "Related words"), ("cf", "See also"), ("ders", "Derived terms")):
            values = list(dict.fromkeys(str(value) for value in data[key] if value))
            if not values:
                continue
            content = " · ".join(_link(value) if key != "notes" else _esc(value) for value in values)
            body.append('<div class="section"><span class="section-name">' + title + ":</span> " + content + "</div>")

        conjugations = []
        for forms in data["conj"]:
            for index, form in enumerate(forms):
                if index < len(_CONJ_LABELS):
                    conjugations.append((_CONJ_LABELS[index], form))
                else:
                    conjugations.append((f"Form {index + 1}", form))
        if conjugations:
            rows = "".join(
                '<li><span class="section-name">' + _esc(label) + ":</span> " + _link(form) + "</li>"
                for label, form in conjugations
            )
            body.append('<div class="section"><span class="section-name">Conjugations:</span><ul>' + rows + "</ul></div>")

    return _STYLES + '<div class="kedic">' + head + "".join(body) + "</div>"


class Plugin(BasePlugin):
    dictname = "CC-KEDICT (Korean–English)"
    enumerate = False
    slob_tags = {
        TAG_LABEL: dictname,
        TAG_URI: DICTIONARY_ID,
        TAG_COPYRIGHT: (
            "CC-KEDICT by Masato Hagiwara and contributors, based mostly on English Wiktionary. "
            "Licensed under Creative Commons Attribution-ShareAlike 3.0 Unported. "
            "Source: https://github.com/mhagiwara/cc-kedict"
        ),
        TAG_SOURCE: "https://github.com/mhagiwara/cc-kedict",
        TAG_LICENSE_NAME: "Creative Commons Attribution-ShareAlike 3.0 Unported",
        TAG_LICENSE_URL: "https://creativecommons.org/licenses/by-sa/3.0/",
    }

    def __init__(self, dirname, popts=None):
        super().__init__(dirname)
        self.stages["Fetcher"] = Fetcher(self)
        self.stages["Processor"] = CcKedictProcessor(self)

    def get_content_type(self, word, definition):
        return "text/html; charset=utf-8"

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (SOURCE_URL, FLAGS["RAW_FETCHER"]),
        )


class CcKedictProcessor(Processor):
    """Render CC-KEDICT YAML records with grouped parts of speech and examples."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)
        self._loaded = False

    def process(self):
        if self._loaded:
            return

        records_by_word = OrderedDict()
        for record in yaml.load(self._curr_row["data"].decode("utf-8"), Loader=_Yaml12SafeLoader):
            if not isinstance(record, dict) or not record.get("word"):
                continue
            records_by_word.setdefault(record["word"], []).append(record)

        for word, records in records_by_word.items():
            alts = []
            for record in records:
                alts.extend(record.get("syns") or [])
                alts.extend(record.get("conj") or [])
                if record.get("romaja"):
                    alts.append(record["romaja"])
                if record.get("hanja"):
                    alts.append(record["hanja"])
            self.append(word, _render_article(word, records), alts=alts)
            if self._canceled:
                break
        self._loaded = True
