# This file is part of dictmaster
# Copyright (C) 2018  Thomas Vogt
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.

import base64
import json
import mimetypes
import os
import re
from datetime import datetime
from html import escape
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from pyquery import PyQuery as pq
from lxml import etree
import zipfile

from dictmaster.util import FLAGS
from dictmaster.plugin import BasePlugin
from dictmaster.stages.fetcher import ZipFetcher
from dictmaster.stages.unzipper import Unzipper
from dictmaster.stages.processor import HtmlABProcessor, Processor
from dictmaster.slob_tags import (
    TAG_COPYRIGHT,
    TAG_LABEL,
    TAG_LICENSE_NAME,
    TAG_SOURCE,
    TAG_URI,
)

wfb_categories = [
    "Introduction",
    "Geography",
    "People and Society",
    "Government",
    "Economy",
    "Energy",
    "Communications",
    "Transportation",
    "Military",
    "Transnational Issues"
]

FACTBOOK_ARCHIVE_URL = (
    "https://github.com/MilkMp/CIA-World-Factbooks-Archive-1990-2025/"
    "releases/download/raw-sources-v1/factbook-json-2025.zip"
)
FACTBOOK_MEDIA_ARCHIVE_URL = (
    "https://github.com/MilkMp/CIA-World-Factbooks-Archive-1990-2025/"
    "releases/download/raw-sources-v1/factbook-2020.zip"
)

excluded_subcats = [
    "Map references",
    "Area - comparative"
]

ctry_shorts = {
    "Aruba": "aa",
    "Antigua and Barbuda": "ac",
    "United Arab Emirates": "ae",
    "Afghanistan": "af",
    "Algeria": "ag",
    "Azerbaijan": "aj",
    "Albania": "al",
    "Armenia": "am",
    "Andorra": "an",
    "Angola": "ao",
    "American Samoa": "aq",
    "Argentina": "ar",
    "Australia": "as",
    "Ashmore and Cartier Islands": "at",
    "Austria": "au",
    "Anguilla": "av",
    "Akrotiri": "ax",
    "Antarctica": "ay",
    "Bahrain": "ba",
    "Barbados": "bb",
    "Botswana": "bc",
    "Bermuda": "bd",
    "Belgium": "be",
    "Bahamas, The": "bf",
    "Bangladesh": "bg",
    "Belize": "bh",
    "Bosnia and Herzegovina": "bk",
    "Bolivia": "bl",
    "Burma": "bm",
    "Benin": "bn",
    "Belarus": "bo",
    "Solomon Islands": "bp",
    "Navassa Island": "bq",
    "Brazil": "br",
    "Bhutan": "bt",
    "Bulgaria": "bu",
    "Bouvet Island": "bv",
    "Brunei": "bx",
    "Burundi": "by",
    "Canada": "ca",
    "Cambodia": "cb",
    "Curacao": "cc",
    "Chad": "cd",
    "Sri Lanka": "ce",
    "Congo, Republic of the": "cf",
    "Congo, Democratic Republic of the": "cg",
    "China": "ch",
    "Chile": "ci",
    "Cayman Islands": "cj",
    "Cocos (Keeling) Islands": "ck",
    "Cameroon": "cm",
    "Comoros": "cn",
    "Colombia": "co",
    "Northern Mariana Islands": "cq",
    "Coral Sea Islands": "cr",
    "Costa Rica": "cs",
    "Central African Republic": "ct",
    "Cuba": "cu",
    "Cabo Verde": "cv",
    "Cook Islands": "cw",
    "Cyprus": "cy",
    "Denmark": "da",
    "Djibouti": "dj",
    "Dominica": "do",
    "Jarvis Island": "dq",
    "Dominican Republic": "dr",
    "Dhekelia": "dx",
    "Ecuador": "ec",
    "European Union": "ee",
    "Egypt": "eg",
    "Ireland": "ei",
    "Equatorial Guinea": "ek",
    "Estonia": "en",
    "Eritrea": "er",
    "El Salvador": "es",
    "Ethiopia": "et",
    "Czech Republic": "ez",
    "Czechia": "ez",
    "Finland": "fi",
    "Fiji": "fj",
    "Falkland Islands (Islas Malvinas)": "fk",
    "Micronesia, Federated States of": "fm",
    "Faroe Islands": "fo",
    "French Polynesia": "fp",
    "Baker Island": "fq",
    "France": "fr",
    "French Southern and Antarctic Lands": "fs",
    "Gambia, The": "ga",
    "Gabon": "gb",
    "Georgia": "gg",
    "Ghana": "gh",
    "Gibraltar": "gi",
    "Grenada": "gj",
    "Guernsey": "gk",
    "Greenland": "gl",
    "Germany": "gm",
    "Guam": "gq",
    "Greece": "gr",
    "Guatemala": "gt",
    "Guinea": "gv",
    "Guyana": "gy",
    "Gaza Strip": "gz",
    "Haiti": "ha",
    "Hong Kong": "hk",
    "Heard Island and McDonald Islands": "hm",
    "Honduras": "ho",
    "Howland Island": "hq",
    "Croatia": "hr",
    "Hungary": "hu",
    "Iceland": "ic",
    "Indonesia": "id",
    "Isle of Man": "im",
    "India": "in",
    "British Indian Ocean Territory": "io",
    "Clipperton Island": "ip",
    "Iran": "ir",
    "Israel": "is",
    "Italy": "it",
    "Cote d'Ivoire": "iv",
    "Iraq": "iz",
    "Japan": "ja",
    "Jersey": "je",
    "Jamaica": "jm",
    "Jan Mayen": "jn",
    "Jordan": "jo",
    "Johnston Atoll": "jq",
    "Kenya": "ke",
    "Kyrgyzstan": "kg",
    "Korea, North": "kn",
    "Kingman Reef": "kq",
    "Kiribati": "kr",
    "Korea, South": "ks",
    "Christmas Island": "kt",
    "Kuwait": "ku",
    "Kosovo": "kv",
    "Kazakhstan": "kz",
    "Laos": "la",
    "Lebanon": "le",
    "Latvia": "lg",
    "Lithuania": "lh",
    "Liberia": "li",
    "Slovakia": "lo",
    "Palmyra Atoll": "lq",
    "Liechtenstein": "ls",
    "Lesotho": "lt",
    "Luxembourg": "lu",
    "Libya": "ly",
    "Madagascar": "ma",
    "Macau": "mc",
    "Moldova": "md",
    "Mongolia": "mg",
    "Montserrat": "mh",
    "Malawi": "mi",
    "Montenegro": "mj",
    "Macedonia": "mk",
    "Mali": "ml",
    "Monaco": "mn",
    "Morocco": "mo",
    "Mauritius": "mp",
    "Midway Islands": "mq",
    "Mauritania": "mr",
    "Malta": "mt",
    "Oman": "mu",
    "Maldives": "mv",
    "Mexico": "mx",
    "Malaysia": "my",
    "Mozambique": "mz",
    "New Caledonia": "nc",
    "Niue": "ne",
    "Norfolk Island": "nf",
    "Niger": "ng",
    "Vanuatu": "nh",
    "Nigeria": "ni",
    "Netherlands": "nl",
    "Norway": "no",
    "Nepal": "np",
    "Nauru": "nr",
    "Suriname": "ns",
    "Nicaragua": "nu",
    "New Zealand": "nz",
    "South Sudan": "od",
    "Southern Ocean": "oo",
    "Paraguay": "pa",
    "Pitcairn Islands": "pc",
    "Peru": "pe",
    "Paracel Islands": "pf",
    "Spratly Islands": "pg",
    "Pakistan": "pk",
    "Poland": "pl",
    "Panama": "pm",
    "Portugal": "po",
    "Papua New Guinea": "pp",
    "Palau": "ps",
    "Guinea-Bissau": "pu",
    "Qatar": "qa",
    "Serbia": "ri",
    "Marshall Islands": "rm",
    "Saint Martin": "rn",
    "Romania": "ro",
    "Philippines": "rp",
    "Puerto Rico": "rq",
    "Russia": "rs",
    "Rwanda": "rw",
    "Saudi Arabia": "sa",
    "Saint Pierre and Miquelon": "sb",
    "Saint Kitts and Nevis": "sc",
    "Seychelles": "se",
    "South Africa": "sf",
    "Senegal": "sg",
    "Saint Helena, Ascension, and Tristan da Cunha": "sh",
    "Slovenia": "si",
    "Sint Maarten": "sk",
    "Sierra Leone": "sl",
    "San Marino": "sm",
    "Singapore": "sn",
    "Somalia": "so",
    "Spain": "sp",
    "Saint Lucia": "st",
    "Sudan": "su",
    "Svalbard": "sv",
    "Sweden": "sw",
    "South Georgia and South Sandwich Islands": "sx",
    "Syria": "sy",
    "Switzerland": "sz",
    "Saint Barthelemy": "tb",
    "Trinidad and Tobago": "td",
    "Thailand": "th",
    "Tajikistan": "ti",
    "Turks and Caicos Islands": "tk",
    "Tokelau": "tl",
    "Tonga": "tn",
    "Togo": "to",
    "Sao Tome and Principe": "tp",
    "Tunisia": "ts",
    "Timor-Leste": "tt",
    "Turkey": "tu",
    "Tuvalu": "tv",
    "Taiwan": "tw",
    "Turkmenistan": "tx",
    "Tanzania": "tz",
    "Uganda": "ug",
    "United Kingdom": "uk",
    "United States Pacific Island Wildlife Refuges": "um",
    "Ukraine": "up",
    "United States": "us",
    "Burkina Faso": "uv",
    "Uruguay": "uy",
    "Uzbekistan": "uz",
    "Saint Vincent and the Grenadines": "vc",
    "Venezuela": "ve",
    "British Virgin Islands": "vi",
    "Vietnam": "vm",
    "Virgin Islands": "vq",
    "Holy See (Vatican City)": "vt",
    "Namibia": "wa",
    "West Bank": "we",
    "Wallis and Futuna": "wf",
    "Western Sahara": "wi",
    "Wake Island": "wq",
    "Samoa": "ws",
    "Swaziland": "wz",
    "Indian Ocean": "xo",
    "Arctic Ocean": "xq",
    "World": "xx",
    "Yemen": "ym",
    "Zambia": "za",
    "Atlantic Ocean": "zh",
    "Zimbabwe": "zi",
    "Pacific Ocean": "zn"
}
for c in list(ctry_shorts.keys()):
    ctry_shorts[c.upper()] = ctry_shorts[c]

class Plugin(BasePlugin):
    dictname = "CIA World Factbook 2025"
    slob_tags = {
        TAG_LABEL: "CIA World Factbook 2025",
        TAG_URI: "dev.muntashir.dictionary.factbook.2025",
        TAG_COPYRIGHT: (
            "The World Factbook 2025, Central Intelligence Agency. "
            "U.S. Government work; public domain."
        ),
        TAG_LICENSE_NAME: "Public domain (U.S. Government work)",
        TAG_SOURCE: FACTBOOK_ARCHIVE_URL,
    }

    def __init__(self, dirname, popts=[]):
        super().__init__(dirname)
        processor = FactbookJsonProcessor(self)
        self.stages['Fetcher'] = ZipFetcher(self)
        self.stages['Unzipper'] = FactbookJsonUnzipper(self)
        self.stages['Processor'] = processor

    def post_setup(self, cursor):
        cursor.executemany(
            "INSERT INTO raw (uri, flag) VALUES (?, ?)",
            [
                (FACTBOOK_ARCHIVE_URL, FLAGS["ZIP_FETCHER"]),
                (FACTBOOK_MEDIA_ARCHIVE_URL, FLAGS["ZIP_FETCHER"]),
            ],
        )

class FactbookUnzipper(Unzipper):
    def zfile_filter(self, zfilename):
        return zfilename[-5:] == ".html" and zfilename[-12:-7] == "geos/"

    def zfile_resfilter(self, zfilename):
        regex = [
            r"graphics/maps/[^/]*-map.gif$",
            r"graphics/locator/[^/]*/[^/]*_large_locator.gif$",
            r"graphics/flags/large/[^/]*-lgflag.gif$"
        ]
        return any(re.search(r, zfilename) != None for r in regex)

class FactbookProcessor(HtmlABProcessor):
    def do_pre_html(self, encoded_str):
        data = encoded_str.decode("utf-8")
        idx = data.rfind("<!DOCTYPE html>")
        if idx > 0:
            end = data.find("</html>")
            data = data[idx:end + len("</html>")]
        return data

    def do_html(self, doc):
        doc = doc("ul.expandcollapse")
        HtmlABProcessor.do_html(self, doc)

    def do_html_alts(self, dt_html, dd, term):
        d = pq(dd)
        alts = []
        regex = [
            [r"^Introduction :: (.*)$",r"\1"],
            [r"^(.*) :: (.*)$", r""]
        ]
        for hw in d.find("h2"):
            candidate = d(hw).text().strip()
            for r in regex:
                candidate = re.sub(r[0],r[1],candidate)
            candidate = candidate.strip()
            if candidate != term and candidate != "":
                alts.append(candidate)
        return alts

    def do_html_term(self, doc):
        term = doc("h2").eq(0).text().strip()
        regex = [
            [r"^(.*)\s*::\s*(.*)$",r"\2 \1"]
        ]
        for r in regex:
            term = re.sub(r[0], r[1], term)
        return term.strip()

    def do_html_definition(self, dt_html, html, term):
        d = pq(html)
        curr = d("div:first-child")[0]
        curr_cat = ""
        for cat in wfb_categories:
            if cat in term:
                curr_cat = cat
                curr_ctry = term[:-len(cat)-1]
        out = ""
        if curr_cat == "Government":
            out += '<p><img src="{0}-lgflag.gif" /></p>'.format(ctry_shorts[curr_ctry])
        if curr_cat == "Geography":
            out += '<p><img src="{0}_large_locator.gif" /></p>'.format(ctry_shorts[curr_ctry])
            out += '<p><img src="{0}-map.gif" /></p>'.format(ctry_shorts[curr_ctry])
        end = False
        while not end:
            curr_title = d(curr).find("a:first-child").text().strip(" :")
            if curr_title in excluded_subcats:
                curr = d(curr).nextAll("div#field")
                try: curr = curr[0]
                except: end = True
            else:
                out += "<p>"
                out += '<b style="color:#C49;">%s</b><br />' % curr_title
                curr = d(curr).nextAll("div")[0]
                while (not end) and d(curr).attr("id") != "field":
                    spans = d(curr).find("span.category_data")
                    if len(spans) == 0:
                        dat = "%s" % d(curr).text()
                        out += "%s<br />" % dat
                    else:
                        dat = d(curr).find("span.category_data").text().strip()
                        d(curr).find("span.category_data").remove()
                        subcat = d(curr).text()
                        if "population pyramid" in subcat:
                            # TODO: include pyramid graphics
                            dat = "The pyramid graphics are not included in this"\
                                + " version of the dictionary."
                        out += "<b>%s</b> %s<br />" % (subcat, dat)
                    curr = d(curr).nextAll("div")
                    try: curr = curr[0]
                    except: end = True
                out += "</p>"
        if curr_cat == "Introduction":
            out += '<hr align="left" width="25%" />'
            for cat in wfb_categories[1:]:
                out += '<p><a href="bword://{0} {1}">{1}</a></p>'.format(curr_ctry, cat)
        return out


class FactbookJsonUnzipper(Unzipper):
    def zfile_filter(self, zfilename):
        return zfilename.lower().endswith(".json") and "/" in zfilename

    def zfile_resfilter(self, zfilename):
        return re.search(
            r"factbook-2020/attachments/(?:maps|flags|locator-maps)/"
            r"[^/]+\.(?:jpg|jpeg|png|gif)$",
            zfilename,
            re.IGNORECASE,
        ) is not None

    def archive_files(self, filename):
        if not zipfile.is_zipfile(filename):
            yield from super().archive_files(filename)
            return
        with zipfile.ZipFile(filename) as archive:
            for member in archive.infolist():
                if member.is_dir():
                    continue
                if self.zfile_filter(member.filename) or self.zfile_resfilter(
                    member.filename
                ):
                    yield member.filename, archive.read(member)


class FactbookJsonProcessor(Processor):
    _alias_fields = {
        "conventional long form",
        "conventional short form",
        "local long form",
        "local short form",
        "abbreviation",
    }

    def process(self):
        country = json.loads(self._curr_row["data"].decode("utf-8"))
        name = country["name"].strip()
        self.append(name, self.build_definition(country), self.get_aliases(country, name))

    def build_definition(self, country):
        parts = [f"<h1>{escape(country['name'])}</h1>"]

        media = self.country_media(country)
        if media["flag"]:
            parts.append(
                '<p><img style="max-width:100%;height:auto" '
                f'src="{media["flag"]}" alt="Flag of {escape(country["name"])}"></p>'
            )
        metadata = []
        region = country.get("region")
        if region:
            metadata.append(f"<b>Region:</b> {escape(region)}")
        updated = self.format_update_date(country.get("updated"))
        if updated:
            metadata.append(f"<b>Last updated:</b> {escape(updated)}")
        if metadata:
            parts.append(f"<p>{'<br>'.join(metadata)}</p>")

        sections = []
        geography_maps = ""
        for index, category in enumerate(country.get("categories", [])):
            if category.get("title", "").casefold() == "geography":
                geography_maps = "".join(
                    f'<img style="max-width:100%;height:auto" src="{src}" '
                    f'alt="{alt}">'
                    for src, alt in (
                        (media["locator"], f"Locator map for {country['name']}"),
                        (media["map"], f"Map of {country['name']}"),
                    )
                    if src
                )
            rendered_fields = []
            for field in category.get("fields", []):
                content = field.get("content") or field.get("value") or ""
                if not content.strip():
                    continue
                content = self.remove_dead_links(content)
                title = escape(field.get("name", ""))
                rendered_fields.append(f"<h3>{title}</h3>{content}")
            if rendered_fields:
                title = category.get("title", "")
                anchor = f"category-{index}"
                sections.append(
                    (anchor, title, f'<h2 id="{anchor}">{escape(title)}</h2>'
                     + "".join(rendered_fields))
                )

        if sections:
            links = "".join(
                f'<li><a href="#{anchor}">{escape(title)}</a></li>'
                for anchor, title, _ in sections
            )
            parts.append(f"<h2>Contents</h2><ul>{links}</ul>")
        if geography_maps:
            parts.append(f"<p>{geography_maps}</p>")
        parts.extend(section for _, _, section in sections)

        return "\n".join(parts)

    @staticmethod
    def remove_dead_links(content):
        if "<a" not in content.casefold():
            return content
        soup = BeautifulSoup(content, "html.parser")
        for link in soup.find_all("a"):
            href = link.get("href", "")
            parsed = urlsplit(href)
            host = (parsed.hostname or "").casefold()
            is_external = (
                parsed.scheme.casefold() in {"http", "https"}
                and host
                and host != "cia.gov"
                and not host.endswith(".cia.gov")
            )
            if not is_external:
                link.unwrap()
        return str(soup)

    @staticmethod
    def format_update_date(value):
        if not value:
            return ""
        try:
            date = datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        except (AttributeError, TypeError, ValueError):
            return ""
        return f"{date.strftime('%B')} {date.day}, {date.year}"

    def country_media(self, country):
        resource_dir = os.path.join(self.plugin.output_directory, "res")
        media_types = {"flag": "flag", "map": "map", "locator-map": "locator"}
        result = {kind: "" for kind in media_types.values()}
        for media in country.get("media", []):
            kind = media_types.get(media.get("type"))
            filename = os.path.basename(media.get("src", ""))
            if not kind or not filename:
                continue
            path = os.path.join(resource_dir, filename)
            if os.path.isfile(path):
                mime_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
                with open(path, "rb") as image_file:
                    encoded = base64.b64encode(image_file.read()).decode("ascii")
                result[kind] = f"data:{mime_type};base64,{encoded}"
        return result

    def get_aliases(self, country, name):
        aliases = []
        seen = {name.casefold()}
        for category in country.get("categories", []):
            for field in category.get("fields", []):
                if field.get("name", "").casefold() != "country name":
                    continue
                for subfield in field.get("subfields", []):
                    if subfield.get("name", "").casefold() not in self._alias_fields:
                        continue
                    value = subfield.get("value") or subfield.get("content") or ""
                    value = pq(value).text().strip()
                    candidates = re.split(r"\s+or\s+", value, flags=re.IGNORECASE)
                    for candidate in candidates:
                        candidate = candidate.strip(" \t\r\n.,;")
                        if candidate and candidate.casefold() not in seen:
                            seen.add(candidate.casefold())
                            aliases.append(candidate)
        return aliases

