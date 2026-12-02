
import hashlib
import os
import re
import xml.etree.ElementTree as ET

from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

BASE = "https://livetrafik.com"

SOURCES = {
    "TRAVAUX": BASE + "/fr/travaux/nouvelle-aquitaine/charente",
    "ACCIDENTS": BASE + "/fr/accidents/nouvelle-aquitaine/charente",
    "INFO TRAFIC": BASE + "/fr/info-trafic/nouvelle-aquitaine/charente",
}

RSS_FILE = "feed.xml"
PARIS = ZoneInfo("Europe/Paris")

# Heures françaises autorisées
ALLOWED_HOURS = {8, 9, 10, 13, 14}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; Hits1TrafficRSS/1.0)"
}

MAX_ITEMS = 100


# --------------------------------------------------
# OUTILS
# --------------------------------------------------

def clean_text(text):
    return re.sub(r"\s+", " ", text or "").strip()


def get_page(url):
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    return BeautifulSoup(response.text, "html.parser")


def make_guid(url):
    return hashlib.sha256(
        url.encode("utf-8")
    ).hexdigest()


# --------------------------------------------------
# LECTURE DES PAGES LIVETRAFIK
# --------------------------------------------------

def fetch_events(category, page_url):

    print("Lecture de :", category)

    soup = get_page(page_url)

    event_urls = set()

    for link in soup.find_all("a", href=True):

        href = urljoin(page_url, link["href"])

        if "/fr/signalement/" in href:
            event_urls.add(href)

    print(
        len(event_urls),
        "fiche(s) trouvée(s) pour",
        category
    )

    events = {}

    for event_url in sorted(event_urls):

        try:
            detail = get_page(event_url)

            heading = detail.find("h1")

            if heading:
                title = clean_text(heading.get_text())
            else:
                title = clean_text(detail.title.get_text()) \
                    if detail.title else category

            page_text = clean_text(
                detail.get_text(" ", strip=True)
            )

            # On récupère les informations utiles
            # présentes sur la fiche LiveTrafik.

            useful_parts = []

            for keyword in [
                "En cours",
                "Terminé",
                "Début",
                "Fin",
                "Route",
                "Sens",
                "Direction",
                "Point particulier",
                "Source",
                "Observé",
                "Détails",
                "Fiabilité",
            ]:

                position = page_text.find(keyword)

                if position >= 0:
                    useful_parts.append(
                        page_text[position:position + 250]
                    )

            description = (
                title + ". " +
                " | ".join(useful_parts)
            )

            description = description[:1800]

            guid = make_guid(event_url)

            events[guid] = {
                "title": f"[{category}] {title}",
                "link": event_url,
                "description": description,
                "category": category,
            }

        except Exception as error:

            print(
                "Erreur fiche :",
                event_url,
                error
            )

    return events


# --------------------------------------------------
# LECTURE DE L'ANCIEN FLUX
# --------------------------------------------------

def load_old_items():

    if not os.path.exists(RSS_FILE):
        return {}

    try:

        tree = ET.parse(RSS_FILE)
        channel = tree.getroot().find("channel")

        if channel is None:
            return {}

        old_items = {}

        for item in channel.findall("item"):

            guid = item.findtext("guid", "")

            if not guid:
                continue

            old_items[guid] = {
                "title": item.findtext("title", ""),
                "link": item.findtext("link", ""),
                "description": item.findtext(
                    "description", ""
                ),
                "category": item.findtext(
                    "category", ""
                ),
                "pubDate": item.findtext(
                    "pubDate", ""
                ),
            }

        return old_items

    except Exception as error:

        print("Erreur ancien RSS :", error)
        return {}


# --------------------------------------------------
# GENERATION DU FLUX RSS
# --------------------------------------------------

def write_feed(events):

    old_items = load_old_items()

    now = datetime.now(timezone.utc)

    combined = dict(old_items)

    for guid, event in events.items():

        previous = combined.get(guid)

        if previous:
            event["pubDate"] = previous.get(
                "pubDate",
                format_datetime(now)
            )
        else:
            event["pubDate"] = format_datetime(now)

        combined[guid] = event

    # Conservation des 100 dernières fiches
    ordered = list(combined.items())[-MAX_ITEMS:]

    rss = ET.Element(
        "rss",
        version="2.0"
    )

    channel = ET.SubElement(rss, "channel")

    ET.SubElement(channel, "title").text = (
        "Hits 1 - Info Trafic Charente"
    )

    ET.SubElement(channel, "link").text = (
        "https://livetrafik.com/fr"
    )

    ET.SubElement(channel, "description").text = (
        "Accidents, travaux et informations "
        "routières en Charente."
    )

    ET.SubElement(channel, "language").text = "fr-FR"

    ET.SubElement(channel, "lastBuildDate").text = (
        format_datetime(now)
    )

    for guid, event in ordered:

        item = ET.SubElement(channel, "item")

        ET.SubElement(item, "title").text = (
            event["title"]
        )

        ET.SubElement(item, "link").text = (
            event["link"]
        )

        ET.SubElement(item, "description").text = (
            event["description"]
        )

        ET.SubElement(
            item,
            "guid",
            isPermaLink="false"
        ).text = guid

        ET.SubElement(item, "category").text = (
            event["category"]
        )

        ET.SubElement(item, "pubDate").text = (
            event.get("pubDate", format_datetime(now))
        )

    ET.indent(rss, space="  ")

    ET.ElementTree(rss).write(
        RSS_FILE,
        encoding="utf-8",
        xml_declaration=True
    )

    print("RSS généré :", RSS_FILE)
    print("Nombre d'articles :", len(ordered))


# --------------------------------------------------
# PROGRAMME PRINCIPAL
# --------------------------------------------------

def main():

    paris_now = datetime.now(PARIS)

    force = (
        os.getenv("FORCE_UPDATE", "false").lower()
        == "true"
    )

    print("Heure française :", paris_now)

    if not force and paris_now.hour not in ALLOWED_HOURS:

        print("En dehors des horaires prévus.")
        return

    all_events = {}

    for category, url in SOURCES.items():

        try:

            events = fetch_events(category, url)

            all_events.update(events)

        except Exception as error:

            print(
                "Erreur source",
                category,
                ":",
                error
            )

    if not all_events and not os.path.exists(RSS_FILE):

        raise RuntimeError(
            "Aucune donnée récupérée et aucun flux existant."
        )

    write_feed(all_events)


if __name__ == "__main__":
    main()
