"""Raaga pages say what people search: the name as they type it ("Mohanam raga", "raag Yaman"), arohanam and
avarohanam (aroh and avroh), the parent melakarta or thaat, and the songs; in the title, the description, the
headings and schema.org (alternate names and an FAQ), while the page keeps the name's own spelling.

    python -m pytest tests/test_raaga_seo.py
"""
from __future__ import annotations

import json
from pathlib import Path
import re

from tools import build_pages as B

MOHANAM = {
    "parent_mela": "28 Harikambhoji", "janya_type": "audava-audava (5 notes in both arohana and avarohana)",
    "arohana": "S R2 G3 P D2 S", "avarohana": "S D2 P G3 R2 S", "jeeva_swaras": "R2, G3, D2", "nyasa_swaras": "G3, P",
    "kritis": "Mohana Rama (Tyagaraja); Nannu Palimpa (Tyagaraja); Kapali (Papanasam Sivan)",
    "film_songs": "Paarkathey Paarkathey (Gentleman, A.R. Rahman)", "confusing_with": "Shivaranjani (same scale)",
    "sources": "https://en.wikipedia.org/wiki/Mohanam", "tell": "Bright and sunny.", "rasa": "joyful",
}
YAMAN = {"thaat": "Kalyan", "jati": "sampurna (7)", "aroha": "N. R G M P D N S'", "avaroha": "S' N D P M G R S",
         "pakad": "N. R G, R G, P M G R, S", "vadi": "Ga", "samvadi": "Ni", "samay": "first prahar of the night (early evening)",
         "tell": "Tivra Ma throughout.", "confusing_with": "Bhoop", "sources": ["https://en.wikipedia.org/wiki/Yaman"]}


def page(name, ref, trad="carnatic", swaras=("S", "R2", "G3", "P", "D2"), **links):
    return B.build_page(name, list(swaras), ref, [], B.TRAD[trad], **links)


def ld(html):
    return [json.loads(m) for m in re.findall(r'<script type="application/ld\+json">\n(.*?)\n</script>', html, re.S)]


def test_plain_spelling():
    assert B.plain("Mōhanaṁ") == "Mohanam"
    assert B.plain("Kēdāragauḷa") == "Kedaragaula"
    assert B.plain("Yaman kalyāṇ") == "Yaman kalyan"
    assert B.plain("Behāg") == "Behag"


def test_a_carnatic_title_and_description_say_what_people_search():
    h = page("Mōhanaṁ", MOHANAM)
    title = re.search(r"<title>(.*?)</title>", h).group(1)
    assert title == "Mohanam raga: arohanam, avarohanam and songs · twelveswaras"
    desc = re.search(r'<meta name="description" content="([^"]*)"', h).group(1)
    assert desc.startswith("Mohanam ragam (Mōhanaṁ): play the scale, hear how it moves and find its kritis. "
                           "Arohanam S R2 G3 P D2 S. Mohanam is an audava (five-note) janya of melakarta 28, Harikambhoji.")
    assert "avarohanam" not in desc                                     # the full answer stays on the page
    assert "Mohana Rama" in desc and "a audava" not in desc
    assert f'<meta property="og:title" content="{title}">' in h
    assert '<h1 class="title">Mōhanaṁ</h1>' in h                       # the page keeps the name's own spelling
    assert "Also written Mohanam" in h
    assert "arohanam" in h and "avarohanam" in h
    assert re.search(r"<h2>Songs in Mohanam: kritis and film songs</h2>", h)


def test_carnatic_schema_alternate_names_and_faq():
    term, faq = ld(page("Mōhanaṁ", MOHANAM))
    assert term["@type"] == "DefinedTerm" and term["name"] == "Mōhanaṁ"
    assert term["alternateName"] == ["Mohanam", "Mohanam raga", "Mohanam ragam"]
    qa = {q["name"]: q["acceptedAnswer"]["text"] for q in faq["mainEntity"]}
    assert qa["What is the arohanam and avarohanam of Mohanam?"] == "Arohanam: S R2 G3 P D2 S. Avarohanam: S D2 P G3 R2 S."
    assert qa["What is the parent melakarta of Mohanam?"] == "Mohanam is a janya of melakarta 28, Harikambhoji."
    assert "Mohana Rama (Tyagaraja)" in qa["Which songs are in Mohanam raga?"]


def test_a_hindustani_page_says_raag_aroh_avroh_pakad_thaat_and_time():
    h = page("Yaman kalyāṇ", YAMAN, "hindustani", ("S", "R2", "G3", "M2", "P", "D2", "N3"))
    title = re.search(r"<title>(.*?)</title>", h).group(1)
    assert title == "Raag Yaman kalyan (Hindustani): aroh, avroh and pakad · twelveswaras"
    desc = re.search(r'<meta name="description" content="([^"]*)"', h).group(1)
    assert desc.startswith("Raag Yaman kalyan (Yaman kalyāṇ): play the scale, hear its pakad and how it moves. "
                           "Aroh N. R G M P D N S&#x27;. Kalyan thaat, sampurna (7). Pakad N. R G, R G, P M G R, S.")
    assert "avroh" not in desc
    term, faq = ld(h)
    assert term["alternateName"] == ["Yaman kalyan", "Raag Yaman kalyan", "Rag Yaman kalyan"]
    qa = {q["name"]: q["acceptedAnswer"]["text"] for q in faq["mainEntity"]}
    assert qa["What is the aroh and avroh of raag Yaman kalyan?"] == "Aroh: N. R G M P D N S'. Avroh: S' N D P M G R S."
    assert qa["Which thaat is raag Yaman kalyan in?"] == "Kalyan thaat."
    assert qa["When is raag Yaman kalyan sung?"] == "The first prahar of the night (early evening)."


def test_missing_facts_leave_no_empty_sentence_or_question():
    h = page("Abhōgi", {"tell": "Sweet."})
    desc = re.search(r'<meta name="description" content="([^"]*)"', h).group(1)
    assert "Arohanam ," not in desc and "None" not in desc and desc.startswith("Abhogi ragam (Abhōgi): play the scale")
    assert len(ld(h)) == 1                                                # no FAQ without answers


def test_the_built_pages_carry_it():
    from pathlib import Path
    s = (Path(B.ROOT) / "site" / "raaga" / "mohanam.html").read_text(encoding="utf-8")
    assert "<title>Mohanam raga: arohanam, avarohanam and songs · twelveswaras</title>" in s


def test_the_parent_mela_is_read_from_its_free_text_and_said_one_way():
    m = B.mela
    assert m("28 Harikambhoji") == (28, "Harikambhoji", False)
    assert m("Janya of 15th melakarta Mayamalavagowla") == (15, "Mayamalavagowla", False)
    assert m("Kharaharapriya (22nd melakarta)") == (22, "Kharaharapriya", False)
    assert m("29 Dheera Shankarabharanam (sources place Behag under Shankarabharanam, NOT Harikambhoji)") == (29, "Dheerasankarabharanam", False)
    assert m("22nd melakarta (Kharaharapriya), it is itself the 22nd melakarta, not a janya") == (22, "Kharaharapriya", True)
    assert m("8th melakarta (Hanumatodi is itself the janaka/melakarta raga)") == (8, "Hanumatodi", True)
    assert m("Sources disagree: ragasurabhi and karnatik classify it as janya of 28th mela Harikambhoji; some 29th") is None
    assert m("") is None


def test_a_melakarta_raaga_says_so_and_composers_stay_out_of_the_description():
    ref = dict(MOHANAM, parent_mela="22nd melakarta (Kharaharapriya), it is itself the 22nd melakarta, not a janya",
               arohana="S R2 G2 M1 P D2 N2 S", avarohana="S N2 D2 P M1 G2 R2 S",
               kritis="Marivere Gati – Syama Sastri; Chakkani Raja (Tyagaraja); Mitri Bhagyame, Tyagaraja")
    h = page("Karaharapriya", ref, swaras=("S", "R2", "G2", "M1", "P", "D2", "N2"))
    desc = re.search(r'<meta name="description" content="([^"]*)"', h).group(1)
    assert desc.startswith("Kharaharapriya ragam: play the scale, hear how it moves and find its kritis. "
                           "Arohanam S R2 G2 M1 P D2 N2 S. Kharaharapriya is a sampurna (seven-note) raaga, melakarta 22. ")
    assert "Kritis: Marivere Gati, Chakkani Raja, Mitri Bhagyame." in desc
    qa = {q["name"]: q["acceptedAnswer"]["text"] for q in ld(h)[1]["mainEntity"]}
    assert qa["Is Kharaharapriya a melakarta raga?"] == "Yes: melakarta 22."


# --- Kharaharapriya: the spelling people know, not the dataset's ---------------------------------

def test_kharaharapriya_is_shown_and_addressed_by_its_usual_spelling():
    # The dataset (and so the model) spells it Karaharapriya; Wikipedia, karnatik.com and teachers write
    # Kharaharapriya ("khara" is the katapayadi prefix that makes it the 22nd mela).
    from tools.build_data import slug

    assert slug("Karaharapriya") == "kharaharapriya"
    h = page("Karaharapriya", MOHANAM, swaras=("S", "R2", "G2", "M1", "P", "D2", "N2"))
    assert re.search(r"<title>Kharaharapriya raga: ", h)
    assert '<h1 class="title">Kharaharapriya</h1>' in h
    assert "https://twelveswaras.com/raaga/kharaharapriya" in h
    term = ld(h)[0]
    assert term["name"] == "Kharaharapriya" and "Karaharapriya" in term["alternateName"]


def test_the_old_and_dataset_spellings_redirect_to_the_page():
    rules = {tuple(r.split()[:2]): r.split()[2] for r in
             (Path(__file__).resolve().parent.parent / "site" / "_redirects").read_text().splitlines()
             if r.strip() and not r.startswith("#")}
    for old in ("/raaga/karaharapriya", "/raaga/karaharapriya.html"):
        assert rules[(old, "/raaga/kharaharapriya")] == "301"
    assert rules[("/raaga/og/karaharapriya.png", "/raaga/og/kharaharapriya.png")] == "301"



# --- the note-count label counts up and down separately, as the convention does ------------------

def test_the_label_counts_the_arohanam_and_avarohanam_separately():
    # The first term is the notes going up, the second the notes coming down (Wikipedia "Janya";
    # Kambhoji shadava-sampurna, Malahari audava-shadava).
    assert B.jati_label("S R1 M1 P D1 S", "S N3 D1 P M1 G3 R1 S") == "audava-sampurna (five notes up, seven down)"
    assert B.jati_label("S R2 M1 P D2 S", "S D2 P M1 G3 R2 S") == "audava-shadava (five notes up, six down)"
    assert B.jati_label("S R2 G3 P D2 S", "S D2 P G3 R2 S") == "audava (five-note)"
    assert B.jati_label("S R2 G3 M1 P M1 D2 N2 S", "S N2 D2 P M1 G3 M1 R2 G3 R2 S") == "sampurna (seven-note)"
    assert B.jati_label("N. R G M P D N S'", "S' N D P M G, G m G R S") == "sampurna (seven-note)"
    assert B.jati_label("", "") == ""


def test_saveri_and_sama_pages_say_audava_sampurna_and_audava_shadava():
    def desc(page):
        html = (Path(__file__).resolve().parent.parent / "site" / "raaga" / page).read_text()
        return re.search(r'<meta name="description" content="([^"]*)"', html).group(1)

    assert "an audava-sampurna (five notes up, seven down) janya of melakarta 15" in desc("saveri.html")
    assert "an audava-shadava (five notes up, six down) janya of melakarta 28" in desc("sama.html")
    # bhashanga (notes from outside the parent) is said with the counts, not instead of them
    assert "an audava-sampurna (five notes up, seven down) bhashanga janya of melakarta 29" in desc("bilahari.html")


def test_bhashanga_is_a_carnatic_word_only():
    # Yaman uses both Ma: more than seven notes in all, but "bhashanga" is not a Hindustani term.
    label, _ = B.heading(8, {}, True, "N. R G M P D N S'", "S' N D P m G R S")
    assert label == "sampurna (seven-note)"
    assert B.heading(8, {}, False, "S R2 G3 P D2 S", "S N3 D2 P M1 G3 R2 S")[0] == \
        "audava-sampurna (five notes up, seven down) bhashanga"

# --- the description gives a reason to click, then the arohanam, inside what Google shows --------
# Sama (Search Console, Nov-Dec 2026): 4 clicks on 136 impressions while its result showed the old
# description, 0 on 205 once it showed both scales. A result that answers the query gets no click.

def test_every_built_description_offers_the_page_and_the_arohanam_before_google_cuts_it():
    root = Path(__file__).resolve().parent.parent / "site" / "raaga"
    seen = 0
    for f in sorted(root.glob("*.html")):
        if f.name == "index.html":
            continue
        desc = re.search(r'<meta name="description" content="([^"]*)"', f.read_text()).group(1)
        assert "avarohanam" not in desc and "avroh" not in desc, f.name
        assert "play the scale" in desc[:80], f.name
        m = re.search(r"(?:Arohanam|Aroh) ([^.]|\.(?! ))*\.", desc)     # notation may carry "N." (lower octave)
        if m:
            seen += 1
            assert m.end() <= 160, (f.name, m.end())
    assert seen >= 60


# --- the homepage answers the searches for what the app does -------------------------------------

def _home():
    return (Path(__file__).resolve().parent.parent / "site" / "index.html").read_text()


def test_homepage_title_and_description_lead_with_raga_identifier():
    h = _home()
    title = re.search(r"<title>(.*?)</title>", h).group(1)
    assert title.startswith("Raga identifier: find the raga of a song")
    assert "twelveswaras" in title
    desc = re.search(r'<meta name="description" content="([^"]*)"', h).group(1)
    assert desc.startswith("Raga identifier for Carnatic and Hindustani music")
    assert re.search(r'<meta property="og:title" content="Raga identifier[^"]*"', h)


def test_homepage_app_schema_names_what_people_search():
    app = next(x for x in ld(_home()) if x["@type"] == "SoftwareApplication")
    for name in ["Raga identifier", "Raag identifier", "Raga finder", "Shazam for raagas"]:
        assert name in app["alternateName"]


def test_homepage_faq_answers_which_raga_is_this_song_visibly_and_in_schema():
    h = _home()
    faq = next(x for x in ld(h) if x["@type"] == "FAQPage")
    qs = [q["name"] for q in faq["mainEntity"]]
    for q in ["Which raga is this song?", "Can I find the raga of a film song?"]:
        assert q in qs, q
        assert f"<summary>{q}</summary>" in h, q   # schema mirrors the visible FAQ
    # every schema question is shown on the page
    for q in qs:
        assert f"<summary>{q}</summary>" in h, q


# --- a scale field that carries research notes: notation where the scale goes, notes kept below ----

NOTED = dict(MOHANAM,
             arohana="S R2 G3 P D2 S (most-cited form). Some sources add a vakra turn: S R2 G3 R2 P D2 S",
             avarohana="Vakra. Wikipedia: S D2 P G3 R2 S (karnatik agrees).")


def test_the_scale_shows_notation_and_keeps_the_research_note_below_it():
    h = page("Mōhanaṁ", NOTED)
    assert '<p class="v">S R2 G3 P D2 S</p>' in h
    assert '<p class="v">S D2 P G3 R2 S</p>' in h
    assert '<p class="note">Variants and sources: S R2 G3 P D2 S (most-cited form). Some sources add' in h
    assert '<p class="note">Variants and sources: Vakra. Wikipedia:' in h


def test_description_and_faq_carry_only_the_notation():
    h = page("Mōhanaṁ", NOTED)
    desc = re.search(r'<meta name="description" content="([^"]*)"', h).group(1)
    assert "Arohanam S R2 G3 P D2 S." in desc
    assert "most-cited" not in desc and "Wikipedia" not in desc
    qa = {q["name"]: q["acceptedAnswer"]["text"] for q in ld(h)[1]["mainEntity"]}
    assert qa["What is the arohanam and avarohanam of Mohanam?"] == "Arohanam: S R2 G3 P D2 S. Avarohanam: S D2 P G3 R2 S."


def test_a_clean_scale_has_no_note():
    assert '<p class="note">' not in page("Mōhanaṁ", MOHANAM)


REVIEW = "checked against published sources; not yet reviewed by a musician"


def test_og_url_is_the_canonical():
    for h in (page("Mōhanaṁ", MOHANAM), page("Yaman", YAMAN, "hindustani"), B.INDEX_TEMPLATE):
        canonical = re.search(r'<link rel="canonical" href="([^"]+)">', h).group(1)
        assert f'<meta property="og:url" content="{canonical}">' in h


def test_pages_say_the_facts_are_checked_but_not_yet_reviewed_by_a_musician():
    for h in (page("Mōhanaṁ", MOHANAM), page("Yaman", YAMAN, "hindustani"), B.INDEX_TEMPLATE):
        assert REVIEW in h
        assert not re.search(r"pending (a musician|review)", h) and "preview, draft" not in h
    assert 'class="draftbar"' in page("Yaman", YAMAN, "hindustani")   # a visible marker stays on the page


# --- links between pages: each raaga page is one click from its relatives -------------------------

RAAGA = Path(__file__).resolve().parent.parent / "site" / "raaga"


def _hrefs(html):
    return re.findall(r'href="([^"]*)"', html)


def test_the_index_and_cousins_link_the_address_google_indexes_not_a_redirect():
    # /raaga/x.html answers 308 to /raaga/x; a link should not cost a redirect
    idx = (RAAGA / "index.html").read_text()
    cards = re.findall(r'<a class="card" href="([^"]*)"', idx)
    assert len(cards) == 70 and not [h for h in cards if h.endswith(".html")]
    assert all((RAAGA / f"{h}.html").exists() for h in cards)
    for f in RAAGA.glob("*.html"):
        assert not [h for h in _hrefs(f.read_text()) if re.fullmatch(r"[a-z-]+\.html", h)], f.name


def test_a_janya_links_its_parent_melakarta_when_it_has_a_page():
    h = page("Mōhanaṁ", MOHANAM, mela_pages={28: "harikambhoji"})
    assert 'janya of melakarta 28, <a href="harikambhoji">Harikambhoji</a>' in h
    assert '<a href="harikambhoji">' not in page("Mōhanaṁ", MOHANAM)    # no page, no link
    built = (RAAGA / "sahana.html").read_text()
    assert '<a href="harikambhoji">Harikambhoji</a>' in built


def test_a_melakarta_does_not_link_itself():
    ref = dict(MOHANAM, parent_mela="28th melakarta, it is itself the melakarta")
    assert '<a href="harikambhoji">' not in page("Harikāmbhōji", ref, mela_pages={28: "harikambhoji"})


def test_easy_to_confuse_links_the_raagas_that_have_pages_and_only_a_single_name():
    ref = dict(MOHANAM, confusing_with="Bhairavi (esp.); Bhairavi, Mukhari (allied); Malavi")
    h = page("Mōhanaṁ", ref, pages={"bhairavi": "bhairavi", "mukhari": "mukhari"})
    assert '<a class="card" href="bhairavi">Bhairavi (esp.)</a>' in h
    assert '<div class="card">Bhairavi, Mukhari (allied)</div>' in h      # a list of names is not one link
    assert '<div class="card">Malavi</div>' in h
    assert '<a class="card" href="mukhari">' in (RAAGA / "bhairavi.html").read_text()


def test_the_homepage_links_popular_raaga_pages():
    home = _home()
    links = re.findall(r'href="raaga/([a-z-]+)"', home)
    assert len(set(links)) >= 8
    assert all((RAAGA / f"{x}.html").exists() for x in links)
    for x in ("sahana", "sama", "saveri", "kalyani"):
        assert x in links


# --- the sitemap says when each page last changed, so Google knows what to re-read ----------------

def test_every_sitemap_url_has_a_lastmod():
    sm = (Path(__file__).resolve().parent.parent / "site" / "sitemap.xml").read_text()
    urls = re.findall(r"<url>(.*?)</url>", sm)
    assert len(urls) >= 75
    assert all(re.search(r"<lastmod>\d{4}-\d{2}-\d{2}</lastmod>", u) for u in urls)


def test_lastmod_moves_only_when_the_page_changes():
    dates = {"raaga/sama.html": {"sha256": "aaa", "date": "2026-11-26"}}
    assert B.lastmod("raaga/sama.html", "aaa", dates, "2026-12-11") == "2026-11-26"
    assert B.lastmod("raaga/sama.html", "bbb", dates, "2026-12-11") == "2026-12-11"
    assert dates["raaga/sama.html"] == {"sha256": "bbb", "date": "2026-12-11"}
    assert B.lastmod("raaga/new.html", "ccc", dates, "2026-12-11", first="2026-10-01") == "2026-10-01"


def test_the_sitemap_dates_match_the_pages_as_committed():
    # a page edited by hand (the home page, about) needs `python -m tools.build_pages` to move its lastmod
    import hashlib
    site = Path(__file__).resolve().parent.parent / "site"
    dates = json.loads((Path(B.ROOT) / "tools" / "sitemap-dates.json").read_text())
    stale = [rel for rel, d in dates.items()
             if hashlib.sha256((site / rel).read_bytes()).hexdigest() != d["sha256"]]
    assert not stale, f"run python -m tools.build_pages to date these sitemap pages: {stale}"
