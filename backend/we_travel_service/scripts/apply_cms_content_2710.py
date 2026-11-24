"""Content changes from the client's "Web + Admin comments 27/10" (Trips site CMS).

PROPOSED texts — run with --apply only after the client approves them
(they can also be pasted in Admin → Content). Dry run by default:

    python backend/we_travel_service/scripts/apply_cms_content_2710.py
    python backend/we_travel_service/scripts/apply_cms_content_2710.py --apply

What it sets (English first, then Spanish and French explicitly, so the
automatic translation of the English save is replaced by these texts):
  1. Club → "Why join the club" card 04: trips to architecture biennials and
     events (no accreditation / exclusive-access promise).
  2. Club → new "Passport" benefit card (client's text, "stamp").
  3. Services → "What we handle": the right description and line icon per card.
  4. Home → the 4 tiles: proper titles and links (and real photos where none).
  5. Spanish marquee: "SER VISITO" → "SER VISITADO".
  6. Contact → Passport intro: "stamp" instead of "visa", and a real Spanish /
     French text (both still held the English one). Spanish discount table:
     "Tour libre" → "Visita gratuita". Figures are NOT changed.
  7. Home map marquee, top line (the old built-in "DARE TO LIVE A DIFFERENT
     EXPERIENCE" line): the proposed phrase, per language.
  8. About submenu: "CSR" → "RSC" (Spanish) / "RSE" (French).
"""
import json
import os
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, REPO_ROOT)

CLUB_CARD_04 = {
    "ENG": ("Biennales & architecture events",
            "Trips built around the major architecture biennials and events — such as the Oslo Architecture Triennale, the Venice Biennale and Milan Design Week — with architect-led visits of the exhibitions and the city."),
    "ESP": ("Bienales y eventos de arquitectura",
            "Viajes organizados en torno a las grandes bienales y eventos de arquitectura —como la Trienal de Arquitectura de Oslo, la Bienal de Venecia o la Milan Design Week—, con visitas guiadas por arquitectos a las exposiciones y a la ciudad."),
    "FRA": ("Biennales et événements d'architecture",
            "Des voyages organisés autour des grandes biennales et événements d'architecture — comme la Triennale d'architecture d'Oslo, la Biennale de Venise ou la Milan Design Week — avec des visites guidées par des architectes des expositions et de la ville."),
}
PASSPORT_CARD = {
    "ENG": ("Your Artchitectours Passport",
            "As a club member, you'll receive your own Passport. Each time you travel with us, you can collect a new stamp in your Passport and unlock discounts on future trips."),
    "ESP": ("Tu Pasaporte Artchitectours",
            "Como miembro del club, recibirás tu propio Pasaporte. Cada vez que viajes con nosotros, podrás conseguir un nuevo sello en tu Pasaporte y desbloquear descuentos en tus próximos viajes."),
    "FRA": ("Votre Passeport Artchitectours",
            "En tant que membre du club, vous recevrez votre propre Passeport. À chaque voyage avec nous, vous obtiendrez un nouveau tampon dans votre Passeport et débloquerez des réductions sur vos prochains voyages."),
}
# keyword in the (English) card title → (icon, {lang: description})
SERVICES = [
    ("itinerary", "Route", {
        "ENG": "Advice on the itinerary according to the purpose of your trip or guided tour: the buildings, themes and pace that suit your group.",
        "ESP": "Asesoramiento sobre el itinerario según el objetivo de tu viaje o visita guiada: los edificios, los temas y el ritmo que mejor se adaptan a tu grupo.",
        "FRA": "Conseil sur l'itinéraire selon l'objectif de votre voyage ou visite guidée : les bâtiments, les thèmes et le rythme adaptés à votre groupe."}),
    ("room", "Presentation", {
        "ENG": "We book meeting rooms and organise presentations, lectures and seminars at your destination, with the technical set-up they need.",
        "ESP": "Reservamos salas y organizamos presentaciones, conferencias y seminarios en el destino, con el equipo técnico necesario.",
        "FRA": "Nous réservons des salles et organisons présentations, conférences et séminaires sur place, avec l'équipement technique nécessaire."}),
    ("contact", "Handshake", {
        "ENG": "Meetings and studio visits with renowned local architects, urban planners and designers, arranged through our network.",
        "ESP": "Encuentros y visitas a estudios de arquitectos, urbanistas y diseñadores locales de renombre, a través de nuestra red de contactos.",
        "FRA": "Rencontres et visites d'agences avec des architectes, urbanistes et designers locaux reconnus, grâce à notre réseau."}),
    ("research", "BookOpen", {
        "ENG": "Research and documentation on the sites and cities you will visit, so every visit is prepared and placed in context.",
        "ESP": "Investigación y documentación sobre los lugares y ciudades que visitarás, para que cada visita esté preparada y contextualizada.",
        "FRA": "Recherche et documentation sur les sites et les villes visités, pour que chaque visite soit préparée et mise en contexte."}),
    ("logistics", "Bus", {
        "ENG": "Complete logistics: transport, accommodation, on-site support, visas and everything in between.",
        "ESP": "Logística completa: transporte, alojamiento, asistencia en destino, visados y todo lo demás.",
        "FRA": "Logistique complète : transport, hébergement, assistance sur place, visas et tout le reste."}),
    ("ticket", "Ticket", {
        "ENG": "Tickets and reservations for museums, exhibitions and buildings, booked in advance.",
        "ESP": "Entradas y reservas para museos, exposiciones y edificios, gestionadas con antelación.",
        "FRA": "Billets et réservations pour musées, expositions et bâtiments, réservés à l'avance."}),
]
HOME_TILES = [  # position in the CMS list → (link, {lang: (title, subtitle)})
    ("/trips?type=catalog", {"ENG": ("See our trips catalogue", "Catalogue"), "ESP": ("Ver nuestro catálogo de viajes", "Catálogo"), "FRA": ("Voir notre catalogue de voyages", "Catalogue")}),
    ("/about#csr", {"ENG": ("CO₂ commitment", "Sustainability"), "ESP": ("Compromiso CO₂", "Sostenibilidad"), "FRA": ("Engagement CO₂", "Durabilité")}),
    ("/club", {"ENG": ("Travel Club", "Architecture Trips Club"), "ESP": ("Club de viajes", "Architecture Trips Club"), "FRA": ("Club de voyages", "Architecture Trips Club")}),
    ("/about#reviews", {"ENG": ("Reviews", "Testimonials"), "ESP": ("Opiniones", "Testimonios"), "FRA": ("Avis", "Témoignages")}),
]
PASSPORT_INTRO = {
    "ENG": "Artchitectours wants to reward your loyalty — thank you for trusting us. Every trip or guided tour booked earns you a stamp in your digital passport (delivered as a PDF); collect them to unlock better discounts on what comes next.",
    "ESP": "Artchitectours quiere premiar tu fidelidad: gracias por confiar en nosotros. Cada viaje o visita guiada que reserves te da un sello en tu pasaporte digital (en PDF); colecciónalos para conseguir mejores descuentos en lo que venga después.",
    "FRA": "Artchitectours souhaite récompenser votre fidélité — merci de votre confiance. Chaque voyage ou visite guidée réservé vous donne un tampon dans votre passeport numérique (au format PDF) ; collectionnez-les pour débloquer de meilleures réductions sur les suivants.",
}
MAP_MARQUEE_TOP = {
    "ENG": "YOU SEE THE WORLD DIFFERENTLY · ARCHITECTURE IS TO BE LIVED · EXPLORE THE WORLD'S ARCHITECTURE",
    "ESP": "VES EL MUNDO DE OTRA MANERA · LA ARQUITECTURA SE VIVE · DESCUBRE LA ARQUITECTURA DEL MUNDO",
    "FRA": "VOUS VOYEZ LE MONDE AUTREMENT · L'ARCHITECTURE SE VIT · DÉCOUVREZ L'ARCHITECTURE DU MONDE",
}
CSR_LABEL = {"ESP": "RSC", "FRA": "RSE"}
LANGS = ("ENG", "ESP", "FRA")


def main(apply: bool) -> int:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(REPO_ROOT, ".env"))
    from backend.we_travel_service.app import models
    from backend.we_travel_service.app.crud import CmsPageCRUD, CmsSectionItemCRUD
    from backend.we_travel_service.app.db_config import SessionLocal

    db = SessionLocal()
    plan = []

    def section(slug, key):
        page = CmsPageCRUD.get_or_create(db, slug)
        return page, CmsPageCRUD.get_or_create_section(db, page, key)

    def item_update(item, data_by_lang, label):
        for lang in LANGS:
            data = data_by_lang.get(lang)
            if not data:
                continue
            plan.append((label, lang, json.dumps(data, ensure_ascii=False)[:160]))
            if apply:
                CmsSectionItemCRUD.update(db, item, data, lang)

    try:
        # 1. Club card 04
        _, privileges = section("club", "privileges")
        items = sorted(privileges.items, key=lambda i: i.sort_order or 0)
        card = next((i for i in items if (i.subtitle or "").strip() == "04" or "biennale" in (i.title or "").lower()), None)
        if card is None:
            plan.append(("club card 04", "-", "not found — add it in Admin → Content → Club page"))
        else:
            item_update(card, {lang: {"title": t, "body": b, "image_url": "CalendarDays"} for lang, (t, b) in CLUB_CARD_04.items()}, "club card 04")
        # 2. Passport card (section, one per language)
        page, _ = section("club", "passport_benefit")
        for lang in LANGS:
            t, b = PASSPORT_CARD[lang]
            data = {"title": t, "subtitle": "05", "body": b, "image_url": "Stamp"}
            plan.append(("club passport card", lang, t))
            if apply:
                CmsPageCRUD.upsert_section(db, page, "passport_benefit", data, lang)
        # 3. Services cards
        _, handle = section("services", "what_we_handle")
        for it in sorted(handle.items, key=lambda i: i.sort_order or 0):
            title = (it.title or "").lower()
            match = next((s for s in SERVICES if s[0] in title), None)
            if match is None:
                plan.append(("services card", "-", f"no description for {it.title!r} — fill it in the Admin"))
                continue
            _, icon, texts = match
            item_update(it, {lang: {"body": texts[lang], "image_url": icon} for lang in LANGS}, f"services: {it.title[:40]}")
        # 4. Home tiles (titles, labels, links; photos stay as uploaded)
        _, tiles = section("home", "proposed_trips")
        for idx, it in enumerate(sorted(tiles.items, key=lambda i: i.sort_order or 0)[:4]):
            link, names = HOME_TILES[idx]
            item_update(it, {lang: {"title": names[lang][0], "subtitle": names[lang][1], "link_url": link} for lang in LANGS}, f"home tile {idx + 1}")
        # 5. Spanish marquee typo
        for slug, key in (("trips", "map_marquee_top"), ("trips", "map_marquee_bottom"), ("home", "map_marquee_bottom")):
            page, sec = section(slug, key)
            tr = db.query(models.CmsSectionTranslation).filter(
                models.CmsSectionTranslation.section_id == sec.id, models.CmsSectionTranslation.language == "ESP"
            ).first()
            if tr and tr.title and "SER VISITO" in tr.title:
                new = tr.title.replace("SER VISITO", "SER VISITADO")
                plan.append((f"{slug}/{key}", "ESP", new[:120]))
                if apply:
                    tr.title = new
        # 6. Passport intro (stamp wording, real ES/FR text) and the Spanish "Tour libre"
        page, passport = section("contact", "passport")
        for lang in LANGS:
            tr = db.query(models.CmsSectionTranslation).filter(
                models.CmsSectionTranslation.section_id == passport.id,
                models.CmsSectionTranslation.language == lang,
            ).first()
            if tr is not None and (tr.body or "").strip() == PASSPORT_INTRO[lang]:
                continue
            plan.append(("contact/passport intro", lang, PASSPORT_INTRO[lang][:120]))
            if apply:
                if tr is None:
                    CmsPageCRUD.upsert_section(db, page, "passport", {"body": PASSPORT_INTRO[lang]}, lang)
                else:
                    tr.body = PASSPORT_INTRO[lang]
        _, visits = section("contact", "passport_visits")
        for it in visits.items:
            tr = db.query(models.CmsSectionItemTranslation).filter(
                models.CmsSectionItemTranslation.item_id == it.id,
                models.CmsSectionItemTranslation.language == "ESP",
            ).first()
            if tr and (tr.body or "").strip().lower() == "tour libre":
                plan.append(("contact/passport_visits", "ESP", f"{tr.title}: Tour libre → Visita gratuita"))
                if apply:
                    tr.body = "Visita gratuita"
        # 7. Home map marquee, top line
        page, _ = section("home", "map_marquee_top")
        for lang in LANGS:
            plan.append(("home/map_marquee_top", lang, MAP_MARQUEE_TOP[lang]))
            if apply:
                CmsPageCRUD.upsert_section(db, page, "map_marquee_top", {"title": MAP_MARQUEE_TOP[lang]}, lang)
        # 8. About submenu label for CSR in Spanish / French (menu JSON in the item body)
        _, menu = section("global-header", "main_menu")
        for it in menu.items:
            for lang, label in CSR_LABEL.items():
                tr = db.query(models.CmsSectionItemTranslation).filter(
                    models.CmsSectionItemTranslation.item_id == it.id,
                    models.CmsSectionItemTranslation.language == lang,
                ).first()
                if not tr or not tr.body or "#csr" not in tr.body:
                    continue
                try:
                    sub = json.loads(tr.body)
                except ValueError:
                    continue
                changed = False
                for entry in sub if isinstance(sub, list) else []:
                    if str(entry.get("to", "")).endswith("#csr") and entry.get("label") != label:
                        entry["label"] = label
                        changed = True
                if changed:
                    plan.append(("global-header/main_menu About", lang, f"CSR → {label}"))
                    if apply:
                        tr.body = json.dumps(sub, ensure_ascii=False)
        for row in plan:
            print(" | ".join(row))
        if not apply:
            print(f"\nDry run: {len(plan)} change(s). Re-run with --apply after the client approves the texts.")
            return 0
        db.commit()
        print(f"\nApplied {len(plan)} change(s).")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv))
