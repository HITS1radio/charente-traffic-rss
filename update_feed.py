
import re
import hashlib
import html
import xml.etree.ElementTree as ET

from datetime import datetime, timezone
from email.utils import format_datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


# ==================================================
# HITS 1 - CHARente TRAFFIC RSS
# ==================================================

RSS_FILE = "feed.xml"

DEPARTMENT = "16"
DEPARTMENT_NAME = "Charente"

PARIS = ZoneInfo("Europe/Paris")

ALLOWED_HOURS = {8, 9, 10, 13, 14}

MAX_ITEMS = 100

# Sources officielles Bison Fute

SOURCES = [
    {
        "name": "Evenements routiers",
        "url": (
            "https://tipi.bison-fute.gouv.fr/"
            "bison-fute-ouvert/publicationsDIR/"
            "Evenementiel-DIR/cnir/"
            "RecapTraficFranceEntiere.html"
        ),
        "type": "TRAFIC",
    },
    {
        "name": "Chantiers en cours",
        "url": (
            "https://tipi.bison-fute.gouv.fr/"
            "bison-fute-ouvert/publicationsDIR/"
            "Evenementiel-DIR/cnir/"
            "RecapChantiersEnCours.html"
        ),
        "type": "TRAVAUX",
    },
    {
        "name": "Chantiers previsionnels",
        "url": (
            "https://tipi.bison-fute.gouv.fr/"
            "bison-fute-ouvert/publicationsDIR/"
            "Evenementiel-DIR/cnir/"
            "RecapChantiersPrevi.html"
        ),
        "type": "TRAVAUX",
    },
]


# ==================================================
# SESSION HTTP AVEC NOUVELLES TENTATIVES
# ==================================================

session = requests.Session()

session.headers.update({
    "User-Agent": "Hits1-Charente-Traffic-RSS/2.0",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "fr-FR,fr;q=0.9",
})

retry = Retry(
    total=3,
    backoff_factor=2,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET"],
)

adapter = HTTPAdapter(max_retries=retry)

session.mount("https://", adapter)
session.mount("http://", adapter)


# ==================================================
# NETTOYAGE DES TEXTES
# ==================================================

def clean_text(value):

    value = html.unescape(value or "")
    value = value.replace("\xa0", " ")

    return re.sub(r"\s+", " ", value).strip()


# ==================================================
# TELECHARGEMENT DES SOURCES
# ==================================================

def download_source(source):

    print("Lecture :", source["name"])

    response = session.get(
        source["url"],
        timeout=45,
    )

    response.raise_for_status()

    soup = BeautifulSoup(
        response.content,
        "html.parser",
    )

    for element in soup([
        "script",
        "style",
        "noscript",
    ]):
        element.decompose()

    text = soup.get_text("\n", strip=True)

    text = text.replace("\xa0", " ")

    if "Département" not in text:
        raise RuntimeError(
            "La page reçue ne semble pas être "
            "le récapitulatif Bison Futé attendu."
        )

    return text


# ==================================================
# EXTRACTION DU DEPARTEMENT 16
# ==================================================

def extract_department(text):

    pattern = (
        r"Département\s*16\s*"
        r"\(\s*Charente\s*\)"
        r"(.*?)"
        r"(?=Département\s*\d{1,2}\s*\(|\Z)"
    )

    match = re.search(
        pattern,
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )

    if not match:
        print(
            "Aucun événement Charente dans cette source."
        )
        return []

    section = match.group(1)

    events = []

    for line in section.splitlines():

        line = clean_text(line)

        line = line.lstrip("*•- ").strip()

        if len(line) < 20:
            continue

        if line.lower().startswith((
            "index",
            "sélection",
            "zone :",
            "importance :",
            "événements :",
            "du ",
        )):
            continue

        events.append(line)

    # Suppression des doublons
    return list(dict.fromkeys(events))


# ==================================================
# CLASSIFICATION DES EVENEMENTS
# ==================================================

def classify_event(text, source_type):

    if source_type == "TRAVAUX":
        return "TRAVAUX"

    if re.search(
        r"\b(accident|collision|carambolage)\b",
        text,
        flags=re.IGNORECASE,
    ):
        return "ACCIDENTS"

    return "INFO TRAFIC"


# ==================================================
# CREATION DES ARTICLES
# ==================================================

def build_events(source, lines):

    articles = {}

    for description in lines:

        category = classify_event(
            description,
            source["type"],
        )

        guid_source = (
            category + "|" + description.lower()
        )

        guid = hashlib.sha256(
            guid_source.encode("utf-8")
        ).hexdigest()

        title = (
            "[" + category + "] "
            + description[:180]
        )

        full_description = (
            "Hits 1 - Info Trafic Charente\n\n"
            "Département : Charente (16)\n"
            "Catégorie : " + category + "\n"
            "Source : Bison Futé\n"
            "Rubrique : " + source["name"] + "\n\n"
            + description
            + "\n\nDonnées officielles Bison Futé."
        )

        articles[guid] = {
            "title": title,
            "description": full_description,
            "link": source["url"],
            "category": category,
        }

    return articles


# ==================================================
# GENERATION DU RSS
# ==================================================

def generate_rss(articles):

    now = datetime.now(timezone.utc)

    rss = ET.Element(
        "rss",
        version="2.0",
    )

    channel = ET.SubElement(
        rss,
        "channel",
    )

    ET.SubElement(
        channel,
        "title",
    ).text = "Hits 1 - Info Trafic Charente"

    ET.SubElement(
        channel,
        "link",
    ).text = (
        "https://github.com/"
        "HITS1radio/charente-traffic-rss"
    )

    ET.SubElement(
        channel,
        "description",
    ).text = (
        "Accidents, travaux, chantiers et "
        "informations routières en Charente."
    )

    ET.SubElement(
        channel,
        "language",
    ).text = "fr-FR"

    ET.SubElement(
        channel,
        "generator",
    ).text = "Hits 1 Charente Traffic RSS"

    ET.SubElement(
        channel,
        "lastBuildDate",
    ).text = format_datetime(now)

    ET.SubElement(
        channel,
        "ttl",
    ).text = "60"

    ordered = list(articles.items())[:MAX_ITEMS]

    for guid, article in ordered:

        item = ET.SubElement(
            channel,
            "item",
        )

        ET.SubElement(
            item,
            "title",
        ).text = article["title"]

        ET.SubElement(
            item,
            "description",
        ).text = article["description"]

        ET.SubElement(
            item,
            "link",
        ).text = article["link"]

        ET.SubElement(
            item,
            "guid",
            isPermaLink="false",
        ).text = guid

        ET.SubElement(
            item,
            "category",
        ).text = article["category"]

        ET.SubElement(
            item,
            "pubDate",
        ).text = format_datetime(now)

    ET.indent(rss, space="  ")

    ET.ElementTree(rss).write(
        RSS_FILE,
        encoding="utf-8",
        xml_declaration=True,
    )

    print("----------------------------------")
    print("FLUX RSS GENERE")
    print("Articles :", len(ordered))

    for category in [
        "ACCIDENTS",
        "TRAVAUX",
        "INFO TRAFIC",
    ]:

        count = sum(
            1 for article in articles.values()
            if article["category"] == category
        )

        print(category, ":", count)

    print("----------------------------------")


# ==================================================
# PROGRAMME PRINCIPAL
# ==================================================

def main():

    now = datetime.now(PARIS)

    force = (
        __import__("os").getenv(
            "FORCE_UPDATE",
            "false",
        ).lower() == "true"
    )

    print("==================================")
    print("HITS 1 - CHARente TRAFFIC RSS")
    print("Heure française :", now)
    print("==================================")

    # Vérification des heures autorisées
    if not force and now.hour not in ALLOWED_HOURS:

        print("Hors horaires de mise à jour.")
        return

    all_articles = {}

    successful_sources = 0

    for source in SOURCES:

        text = download_source(source)

        lines = extract_department(text)

        articles = build_events(
            source,
            lines,
        )

        all_articles.update(articles)

        successful_sources += 1

        print(
            source["name"],
            ":",
            len(articles),
            "événement(s)",
        )

    # Ne jamais remplacer le flux si une source
    # n'a pas pu être téléchargée.
    if successful_sources != len(SOURCES):

        raise RuntimeError(
            "Toutes les sources n'ont pas été traitées."
        )

    generate_rss(all_articles)


if __name__ == "__main__":
    main()
