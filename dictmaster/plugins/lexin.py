# This file is part of dictmaster
# Copyright (C) 2026 Muntashir Al-Islam
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

import html
import json
import os
from collections import defaultdict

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


POPTS_DEFAULT = ["sv"]
DATA_COMMIT = "3ecf3a8450611a737384c66e1baa6b97e6227af7"
DATA_URL = "https://raw.githubusercontent.com/sprakradet/lexin-json"
SOURCE_URL = "https://sprakresurser.isof.se/lexin/"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"

VARIANTS = {
    "sv": {
        "file": "swe",
        "label": "Svenska ord (LEXIN)",
        "id": "dev.muntashir.dictionary.lexin.sv",
        "target_language": None,
    },
    "sv-ara": {
        "file": "ara",
        "label": "LEXIN (Swedish–Arabic)",
        "id": "dev.muntashir.dictionary.lexin.sv-ara",
        "target_language": "Arabic",
    },
    "sv-per": {
        "file": "per",
        "label": "LEXIN (Swedish–Persian)",
        "id": "dev.muntashir.dictionary.lexin.sv-per",
        "target_language": "Persian",
    },
    "sv-som": {
        "file": "som",
        "label": "LEXIN (Swedish–Somali)",
        "id": "dev.muntashir.dictionary.lexin.sv-som",
        "target_language": "Somali",
    },
}
TARGET_HTML_LANG = {
    "sv-ara": ("ar", "rtl"),
    "sv-per": ("fa", "rtl"),
    "sv-som": ("so", "ltr"),
}

POS_LABELS = {
    "subst.": "noun",
    "subst. plural": "plural noun",
    "subst. bestämd form singular": "noun, singular definite",
    "subst. bestämd form plural": "noun, plural definite",
    "verb": "verb",
    "verb, ingen böjning": "verb, uninflected",
    "adj.": "adjective",
    "adj., ingen böjning": "adjective, uninflected",
    "adv.": "adverb",
    "prep.": "preposition",
    "pron.": "pronoun",
    "räkn.": "numeral",
    "interj.": "interjection",
    "förk.": "abbreviation",
    "konj.": "conjunction",
    "förled": "prefix",
    "infinitivmärke": "infinitive marker",
    "bestämd artikel": "definite article",
    "obestämd artikel": "indefinite article",
    "namn": "name",
}


def _escape(value):
    return html.escape(str(value or ""), quote=False)


def _content(value):
    if isinstance(value, dict):
        return str(value.get("Content") or "").strip()
    return str(value or "").strip()


def _values(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _translation_map(items):
    translations = defaultdict(list)
    for item in _values(items):
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("ID") or "")
        content = _content(item)
        if content:
            translations[item_id].append(content)
    return translations


def _translated_for(item, translations):
    item_id = str(item.get("ID") or "")
    if item_id in translations:
        return translations[item_id]
    prefix = item_id + "_"
    return [
        text
        for key, values in translations.items()
        if key.startswith(prefix)
        for text in values
    ]


def _target_text(value, variant, italic=False):
    lang, direction = TARGET_HTML_LANG[variant]
    content = _escape(value)
    if italic:
        content = f"<i>{content}</i>"
    return f'<span lang="{lang}" dir="{direction}">{content}</span>'


def _field(label, values, css_class="field", target_variant=None):
    values = [value for value in values if str(value or "").strip()]
    if not values:
        return ""
    if target_variant:
        values = [_target_text(value, target_variant) for value in values]
    else:
        values = [_escape(value) for value in values]
    return (
        f'<div class="{css_class}"><span class="field-name">{_escape(label)}: '
        f"</span>{'; '.join(values)}</div>"
    )


def _example_html(source, target=None, target_variant=None):
    source_text = _escape(_content(source))
    target_text = (
        _target_text(target, target_variant, italic=True)
        if target and target_variant
        else _escape(target or "")
    )
    if not source_text and not target_text:
        return ""
    if not source_text:
        return (
            '<div class="example" style="margin:.35em 0 0 1em">'
            f"{target_text}</div>"
        )
    if target_text:
        return (
            '<div class="example" style="margin:.35em 0 0 1em">'
            f"{source_text}<br/>{target_text}</div>"
        )
    return (
        '<div class="example" style="margin:.35em 0 0 1em">'
        f"{source_text}</div>"
    )


def _sense_html(lexeme, bilingual, target_variant=None):
    parts = []
    definition = _content(lexeme.get("Definition"))
    if definition:
        parts.append(f'<div class="definition">{_escape(definition)}</div>')

    target = lexeme.get("TargetLang") or {}
    if bilingual:
        translations = [
            _content(item) for item in _values(target.get("Translation"))
        ]
        translations.append(_content(target.get("Definition")))
        parts.append(
            _field(
                "Translation",
                translations,
                "translations",
                target_variant=target_variant,
            )
        )

    comments = [
        _content(lexeme.get("Comment")),
        _content(lexeme.get("Gramcom")),
    ]
    comments.extend(_content(item) for item in _values(lexeme.get("Graminfo")))
    parts.append(_field("Note", comments, "notes"))

    examples = _values(lexeme.get("Example"))
    target_examples = _translation_map(target.get("Example")) if bilingual else {}
    for example in examples:
        translated = _translated_for(example, target_examples)
        if translated:
            parts.append(_example_html(example, translated[0], target_variant))
            for extra in translated[1:]:
                parts.append(_example_html({}, extra, target_variant))
        else:
            parts.append(_example_html(example))

    compounds = _values(lexeme.get("Compound"))
    target_compounds = _translation_map(target.get("Compound")) if bilingual else {}
    compound_values = []
    for compound in compounds:
        source_text = _content(compound)
        translated = _translated_for(compound, target_compounds)
        if source_text:
            target_html = (
                " — "
                + ", ".join(
                    _target_text(text, target_variant)
                    if bilingual and target_variant
                    else _escape(text)
                    for text in translated
                )
                if translated
                else ""
            )
            compound_values.append(_escape(source_text) + target_html)
    if compound_values:
        parts.append(
            '<div class="compounds"><span class="field-name">Compounds: '
            + "</span>"
            + "; ".join(compound_values)
            + "</div>"
        )

    idioms = _values(lexeme.get("Idioms"))
    target_idioms = {
        str(item.get("ID") or ""): item
        for item in _values(target.get("Idioms"))
        if isinstance(item, dict)
    }
    for idiom in idioms:
        idiom_text = _content(idiom)
        idiom_definition = _content(idiom.get("Definition"))
        target_idiom = target_idioms.get(str(idiom.get("ID") or ""), {})
        idiom_translations = _translation_map(target_idiom.get("Translation"))
        translations = [
            text
            for values in idiom_translations.values()
            for text in values
        ]
        value = f"<b>{_escape(idiom_text)}</b>"
        if idiom_definition:
            value += " — " + _escape(idiom_definition)
        if translations:
            translated_html = "; ".join(
                _target_text(text, target_variant, italic=True)
                if bilingual and target_variant
                else "<i>" + _escape(text) + "</i>"
                for text in translations
            )
            value += " — " + translated_html
        if idiom_text:
            parts.append(f'<div class="idiom" style="margin:.35em 0 0 1em">{value}</div>')

    cycles = _values(lexeme.get("Cycle"))
    for cycle in cycles:
        cycle_definition = _content(cycle.get("Definition"))
        cycle_examples = _values(cycle.get("Example"))
        if cycle_definition:
            parts.append(f'<div class="cycle">{_escape(cycle_definition)}</div>')
        for example in cycle_examples:
            parts.append(_example_html(example))

    return "".join(part for part in parts if part)


class Plugin(BasePlugin):
    def __init__(self, dirname, popts=POPTS_DEFAULT):
        if len(popts) != 1 or popts[0] not in VARIANTS:
            raise ValueError("LEXIN variant must be sv, sv-ara, sv-per, or sv-som")
        self.variant = popts[0]
        self.variant_info = VARIANTS[self.variant]
        self.dictname = self.variant_info["label"]
        self.dictionary_url = (
            f"{DATA_URL}/{DATA_COMMIT}/lexin-entries-"
            f"{self.variant_info['file']}.json"
        )
        self.slob_tags = {
            TAG_LABEL: self.dictname,
            TAG_URI: self.variant_info["id"],
            TAG_COPYRIGHT: "© Institute for Language and Folklore (Isof), Lexin contributors",
            TAG_SOURCE: SOURCE_URL,
            TAG_LICENSE_NAME: "Creative Commons Attribution 4.0 International",
            TAG_LICENSE_URL: LICENSE_URL,
        }
        super().__init__(os.path.join(dirname, self.variant))
        self.stages["Fetcher"] = Fetcher(self)
        self.stages["Processor"] = LexinProcessor(self)

    def post_setup(self, cursor):
        self.set_name(self.dictname, cursor=cursor)
        cursor.execute(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            (self.dictionary_url, FLAGS["RAW_FETCHER"]),
        )


class LexinProcessor(Processor):
    """Convert official LSL4 JSON data into readable SLOB articles."""

    def __init__(self, plugin):
        super().__init__(plugin, auto_synonyms=False)

    def process(self):
        raw = self._curr_row["data"]
        payload = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        if payload.get("WordBase") != "LSL4":
            raise ValueError("Expected the LEXIN LSL4 word base")
        entries = payload.get("entries")
        if not isinstance(entries, dict):
            raise ValueError("LEXIN LSL4 data has no entries map")

        grouped = defaultdict(lambda: {"records": [], "aliases": set()})
        for record in entries.values():
            if not isinstance(record, dict):
                continue
            term = str(record.get("Value") or "").strip()
            if not term:
                continue
            item = grouped[term]
            item["records"].append(record)
            for index in _values(record.get("indices")):
                if isinstance(index, (list, tuple)) and len(index) > 1:
                    alias = str(index[1] or "").strip()
                    # LEXIN indexes compound components as fragments like
                    # "hund-" and "-hund". They are useful in its own
                    # search UI, but are not words and produce noisy matches
                    # in SLOB's ordinary headword search.
                    if (
                        alias
                        and alias != term
                        and not alias.startswith("-")
                        and not alias.endswith("-")
                    ):
                        item["aliases"].add(alias)

        for term, item in grouped.items():
            if self._canceled:
                break
            chunks = [
                '<div class="lexin"><div class="headword"><b>'
                + _escape(term)
                + "</b></div>"
            ]
            rendered_pos = None
            for record in item["records"]:
                pos = str(record.get("Type") or "").strip()
                pos_label = POS_LABELS.get(pos, pos)
                if pos_label and pos_label != rendered_pos:
                    chunks.append(
                        '<div class="pos" style="margin:.15em 0 .4em;'
                        'color:green">'
                        + _escape(pos_label)
                        + "</div>"
                    )
                    rendered_pos = pos_label

                phonetics = [
                    _content(value) for value in _values(record.get("Phonetic"))
                ]
                phonetics = [value for value in phonetics if value]
                if phonetics:
                    chunks.append(_field("Pronunciation", phonetics, "phonetics"))

                inflections = []
                for form in _values(record.get("Inflection")):
                    content = _content(form)
                    form_name = str(form.get("Form") or "").strip() if isinstance(form, dict) else ""
                    if content:
                        inflections.append(
                            (form_name + " " + content).strip()
                        )
                chunks.append(_field("Inflections", inflections, "inflections"))

                for lexeme_index, lexeme in enumerate(_values(record.get("Lexeme"))):
                    if not isinstance(lexeme, dict):
                        continue
                    sense = _sense_html(
                        lexeme,
                        bilingual=self.plugin.variant_info["target_language"] is not None,
                        target_variant=(
                            self.plugin.variant
                            if self.plugin.variant_info["target_language"]
                            else None
                        ),
                    )
                    if sense:
                        margin = ".6em" if lexeme_index else ".25em"
                        chunks.append(
                            f'<div class="sense" style="margin-top:{margin}">{sense}</div>'
                        )

            chunks.append("</div>")
            self.append(term, "".join(chunks), sorted(item["aliases"]))
