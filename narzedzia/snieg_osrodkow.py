"""Realny śnieg na trasach z oficjalnych stron ośrodków → snieg.json (strona www old.skii).

Użycie:
  python -P narzedzia/snieg_osrodkow.py                 # pobiera i zapisuje strona/snieg.json (łączy ze starym plikiem)
  python -P narzedzia/snieg_osrodkow.py --wyjscie PLIK  # inny plik wyjściowy (np. w repo strony, dla GitHub Actions)

Zasady:
- Tylko publiczne dane z oficjalnych stron ośrodków, 1 zapytanie na adres, raz na przebieg (w Actions 2 razy dziennie).
  Identyfikujemy się w User-Agent. Nic nie omijamy (bez logowania, bez obchodzenia blokad).
- Każdy ośrodek ma własny parser (strony nie mają wspólnego formatu). Jak parser nie znajdzie liczby, zostaje poprzedni
  wpis ze starą datą pobrania (strona oznacza dane starsze niż ~30 godzin).
- Wartości to cm: "dol" i "gora" to pary [min, max] (liczba pojedyncza = [x, x]), "jedna" gdy ośrodek podaje jedną liczbę.
- Dodanie ośrodka: nowa funkcja pobierz_* i wpis w ZRODLA (klucz = nazwa ośrodka z narzedzia/warunki.py).
- Stdlib tylko (Python 3.9+), żeby działało w Actions bez instalacji.
"""
import argparse
import datetime
import html
import json
import os
import re
import ssl
import sys
import urllib.request

KAT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = "old.skii-snieg/1.0 (+https://oldskiicontact-arch.github.io/; 2 razy dziennie, dane publiczne)"
CTX = ssl.create_default_context()
STARE_H = 30


def pobierz(url):
    r = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pl,en,de,cs,it"}), timeout=25, context=CTX)
    return r.read(3000000).decode("utf-8", "ignore")


def tekst(h):
    h = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", h)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h)))


def liczby(m, i):
    """Para [min, max] z grup i (min) i i+1 (max, opcjonalne)."""
    a = int(m.group(i))
    b = m.group(i + 1)
    return [a, int(b) if b else a]


def szukaj(rx, s):
    m = re.search(rx, s)
    if not m:
        raise ValueError("brak: " + rx[:50])
    return m


def para(rx, s):
    return liczby(szukaj(rx, s), 1)


def data_iso(rx, s, rok=2026):
    """dd.mm.rrrr albo 'd. miesiąca rrrr' z pierwszej grupy dopasowania; None gdy brak."""
    m = re.search(rx, s)
    if not m:
        return None
    d, mi, r = m.group(1), m.group(2), m.group(3) if m.lastindex >= 3 else str(rok)
    try:
        return datetime.date(int(r), int(mi), int(d)).isoformat()
    except ValueError:
        return None


MIES_CS = {"ledna": 1, "února": 2, "března": 3, "dubna": 4, "května": 5, "června": 6, "července": 7, "srpna": 8, "září": 9, "října": 10, "listopadu": 11, "prosince": 12}


# ---------- parsery ----------
def zieleniec():
    h = pobierz("https://zieleniec.pl/zima/aktualne-warunki")
    czesci = h.split('<div class="text-block">Trasa</div>')[1:]
    otw, wszystkie, mn, mx = 0, len(czesci), [], []
    for c in czesci:
        m = re.search(r'div-block-81"><div>(\d+)</div><div>-</div><div>(\d+)</div>', c)
        if re.search(r'class="tag green"', c) and m:
            otw += 1
            mn.append(int(m.group(1)))
            mx.append(int(m.group(2)))
    if not mn:
        raise ValueError("brak otwartych tras z liczbą")
    return {"jedna": [min(mn), max(mx)], "otwarte": f"{otw}/{wszystkie} tras otwartych", "url": "https://zieleniec.pl/zima/aktualne-warunki"}


def wierchomla():
    u = "https://www.wierchomla.com.pl/grubosc-pokrywy-snieznej"
    s = tekst(pobierz(u))
    return {"dol": para(r"śniegu w dolinie \(cm\) (\d+)(?:\s?-\s?(\d+))?", s), "gora": para(r"śniegu na stokach \(cm\) (\d+)(?:\s?-\s?(\d+))?", s),
            "typ": (re.search(r"Rodzaj śniegu (\w+)", s) or [None, None])[1], "data": data_iso(r"Data (\d{1,2})\.(\d{1,2})\.(\d{4})", s), "url": u}


def karlov():
    u = "https://www.skikarlov.cz/snih/"
    s = tekst(pobierz(u))
    typ = re.search(r"Kvalita sněhu: (\S+ \S+)", s)
    return {"jedna": para(r"Celkové množství sněhu: (\d+)()", s), "typ": typ.group(1) if typ else None, "url": u}


def klinovec():
    u = "https://klinovec.cz/aktualne-z-klinovce/"
    s = tekst(pobierz(u))
    m = re.search(r"Aktualizováno: (\d{1,2})\. (\w+) (\d{4})", s)
    d = None
    if m and m.group(2) in MIES_CS:
        d = datetime.date(int(m.group(3)), MIES_CS[m.group(2)], int(m.group(1))).isoformat()
    t = re.search(r"Typ sněhu: (\w+)", s)
    return {"jedna": para(r"Sníh: (\d+)()", s), "typ": t.group(1) if t else None, "data": d, "url": u}


def skiresort(url):
    def f():
        s = tekst(pobierz(url))
        return {"jedna": para(r"Sníh (\d+) cm()", s), "url": url}
    return f


def bila():
    u = "https://www.skibila.cz/zima/aktualni-stav/"
    s = tekst(pobierz(u))
    return {"jedna": para(r"Sníh na sjezdovkách (\d+)(?:-(\d+))? cm", s), "data": data_iso(r"Aktualizováno (\d{1,2})\.(\d{1,2})\.(\d{4})", s), "url": u}


def lech():
    u = "https://www.lechzuers.com/de/live-infos/lifte-und-pisten"
    s = tekst(pobierz(u))
    return {"dol": [0, int(szukaj(r"Höhe im Tal: bis (\d+) cm", s).group(1))], "gora": [0, int(szukaj(r"Höhe im Skigebiet: bis (\d+) cm", s).group(1))],
            "typ": (re.search(r"Schneezustand: ([\wäöü ]+?) Höhe", s) or [None, None])[1], "url": u}


def tal_berg(url, rx_tal, rx_berg, extra=None):
    def f():
        s = tekst(pobierz(url))
        r = {"dol": para(rx_tal, s), "gora": para(rx_berg, s), "url": url}
        if extra:
            r.update(extra(s))
        return r
    return f


def soelden(url, rx):
    def f():
        s = tekst(pobierz(url))
        m = szukaj(rx, s)
        return {"jedna": [int(m.group(1)), int(m.group(2))], "url": url, "uwaga": "zakres z różnych części ośrodka"}
    return f


def kaprun():
    u = "https://www.zellamsee-kaprun.com/de/service/live/schneebericht"
    s = tekst(pobierz(u))
    return {"gora": para(r"Schmittenhöhe auf 2000 m \+?\d+ cm (\d+)()", s), "dol": para(r"Tal auf 750 m \+?\d+ cm (\d+)()", s), "url": u}


def kuehtai():
    u = "https://www.kuehtai.info/winter/skigebiet/schneebericht/"
    s = tekst(pobierz(u))
    return {"dol": para(r"Schneehöhe Tal (\d+) cm()", s), "gora": para(r"Berg (\d+) cm()", s), "data": data_iso(r"Stand: (\d{1,2})\.(\d{1,2})\.(\d{4})", s), "url": u}


def livigno():
    u = "https://www.livigno.eu/dati-neve"
    s = tekst(pobierz(u))
    return {"gora": para(r"Neve in quota (\d+) cm()", s), "dol": para(r"Neve in paese (\d+) cm()", s), "url": u}


def alta_badia():
    u = "https://www.altabadia.org/it/mappa-piste-alta-badia/impianti-alta-badia"
    s = tekst(pobierz(u))
    return {"gora": para(r"Altezza neve a monte (\d+) cm()", s), "dol": para(r"Altezza neve a valle (\d+) cm()", s), "url": u}


def kronplatz():
    u = "https://www.kronplatz.com/pl/kronplatz/pogoda"
    s = tekst(pobierz(u))
    return {"dol": para(r"Stacja dolna Wysokość śniegu (\d+) cm()", s), "gora": para(r"Stacja góra Wysokość śniegu (\d+) cm()", s), "url": u}


def cervinia():
    u = "https://www.cervinia.it/meteo"
    s = tekst(pobierz(u))
    return {"dol": para(r"Breuil (\d+) cm()", s), "gora": para(r"Plateau Rosa (\d+) cm()", s), "url": u, "uwaga": "Breuil 2050 m / Plateau Rosa"}


def _cm_fr(m):
    v = m.group(1)
    return [int(round(float(v) * (100 if m.group(0).rstrip().endswith("m de neige") and "cm" not in m.group(0) else 1)))] * 2


def chamonix():
    u = "https://www.chamonix.com/meteo"
    s = tekst(pobierz(u))
    dol = int(szukaj(r"Chamonix - 1042m .{0,40}?(\d+)cm de neige", s).group(1))
    g = szukaj(r"Le Couvercle - 2758m .{0,40}?(\d+(?:\.\d+)?)(c?)m de neige", s)
    gora = int(round(float(g.group(1)) * (1 if g.group(2) == "c" else 100)))
    return {"dol": [dol, dol], "gora": [gora, gora], "url": u, "uwaga": "stacje pomiarowe Météo-France: 1042 m i 2758 m"}


def val_disere():
    u = "https://www.valdisere.com/live/enneigement/"
    s = tekst(pobierz(u))
    w = re.findall(r"Hauteur totale de neige (\d+) cm", s)
    if len(w) < 2:
        raise ValueError("brak dwóch odczytów")
    return {"dol": [int(w[0])] * 2, "gora": [int(w[1])] * 2, "url": u, "uwaga": "stacje: 1850 m i 3000 m"}


def ischgl():
    u = "https://www.ischgl.com/en/winter/snow-report"
    s = tekst(pobierz(u))
    return {"gora": para(r"Idalp 2\.320 m (\d+) cm()", s), "dol": para(r"Ischgl 1\.400 m (\d+) cm()", s), "url": u, "uwaga": "Idalp 2320 m / Ischgl 1400 m"}


def st_anton():
    u = "https://www.skiarlberg.at/en/live-info"
    s = tekst(pobierz(u))
    return {"gora": para(r"Snow (\d+) cm on the mountain()", s), "url": u, "uwaga": "Ski Arlberg, na górze"}


SS = "https://www.snow-space.com/de/winter"
SNOW_SPACE = tal_berg(SS, r"Flachau Do\., \d+\.\d+\.\d+ Berg: \d+ cm Tal: (\d+) cm()", r"Flachau Do\., \d+\.\d+\.\d+ Berg: (\d+) cm()")
ZRODLA = {
    "Zieleniec": zieleniec,
    "Wierchomla": wierchomla,
    "Ski Arena Karlov": karlov,
    "Klínovec": klinovec,
    "Janské Lázně (Černá hora)": skiresort("https://www.skiresort.cz/skiarealy/cerna-hora/ch-webkamery"),
    "Pec pod Sněžkou": skiresort("https://www.skiresort.cz/skiarealy/pec-pod-snezkou/pec-webkamery"),
    "Bílá (Beskydy)": bila,
    "Lech Zürs": lech,
    "Sölden": soelden("https://www.soelden.com/de", r"Live (\d+)-(\d+) cm Schneebericht"),
    "Obergurgl-Hochgurgl": soelden("https://www.gurgl.com/de", r"Live (\d+)-(\d+) cm Schneebericht"),
    "Zell am See / Kaprun": kaprun,
    "Flachau": SNOW_SPACE,
    "Wagrain (Snow Space)": SNOW_SPACE,
    "Gerlos (Zillertal Arena)": tal_berg("https://www.zillertalarena.com/winter/", r"Schneehöhe Tal (\d+) cm()", r"Schneehöhe Berg (\d+) cm()"),
    "Kühtai": kuehtai,
    "Stubaier Gletscher": tal_berg("https://www.stubaier-gletscher.com/stubai-live/schneebericht/", r"Tal 1700 m (\d+) cm()", r"Berg 3000 m (\d+) cm()"),
    "Bad Kleinkirchheim": tal_berg("https://www.badkleinkirchheim.com", r"Schneehöhe Tal: (\d+) cm()", r"Schneehöhe Berg: (\d+) cm()"),
    "Axamer Lizum": tal_berg("https://www.axamer-lizum.at/winter", r"Schneehöhe Tal (\d+) ?cm()", r"Schneehöhe Berg (\d+) ?cm()"),
    "Val Gardena": tal_berg("https://www.valgardena.it/de/winterurlaub-dolomiten/pisten-lifte-groeden/", r"Schneehöhe Tal: (\d+) cm()", r"Berg: (\d+) cm()"),
    "Alpe di Siusi": tal_berg("https://www.seiseralm.it/de/aktiv/winter/skifahren/skipisten.html", r"Schneehöhe Tal (\d+) cm()", r"Schneehöhe Berg (\d+) cm()"),
    "Livigno": livigno,
    "Kronplatz": kronplatz,
    "Cervinia": cervinia,
    "Chamonix": chamonix,
    "Val d'Isère": val_disere,
    "Ischgl": ischgl,
    "St. Anton am Arlberg": st_anton,
    "Alta Badia (Corvara)": alta_badia,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wyjscie", default=os.path.join(KAT, "strona", "snieg.json"))
    a = ap.parse_args()
    teraz = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
    try:
        stary = json.load(open(a.wyjscie, encoding="utf-8")).get("osrodki", {})
    except Exception:
        stary = {}
    nowy, ok, blad = {}, 0, []
    for nazwa, f in ZRODLA.items():
        try:
            r = f()
            for k in ("dol", "gora", "jedna"):
                if r.get(k) and not all(0 <= x <= 600 for x in r[k]):
                    raise ValueError(f"liczba spoza 0-600: {r[k]}")
            r["pobrano"] = teraz.isoformat()
            nowy[nazwa] = r
            ok += 1
        except Exception as e:
            blad.append(f"{nazwa}: {e}")
            if nazwa in stary:
                nowy[nazwa] = stary[nazwa]  # zostaje poprzedni wpis, strona sama zobaczy po dacie, że stary
    wynik = {"zaktualizowano": teraz.isoformat(), "stare_po_godzinach": STARE_H, "osrodki": nowy}
    os.makedirs(os.path.dirname(os.path.abspath(a.wyjscie)), exist_ok=True)
    with open(a.wyjscie, "w", encoding="utf-8") as fh:
        json.dump(wynik, fh, ensure_ascii=False, separators=(",", ":"))
    print(f"Śnieg z ośrodków: {ok}/{len(ZRODLA)} OK → {a.wyjscie}")
    for b in blad:
        print("  BŁĄD", b)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
