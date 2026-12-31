#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Analiz365 - gunluk bulten guncelleme betigi.

Calistirma:  python scripts/update.py
Cikti:       data/data.js  (site bu dosyayi okur)

Kaynaklar
  * ESPN acik veri akisi: fikstur, sonuc, kadro, oyuncu istatistikleri, NBA.
  * Oranlar: once ESPN akisindaki "Bet 365", yoksa Nesine acik bulteni (iddaa
    programi), yoksa diger saglayici (or. DraftKings), o da yoksa Analiz365 modeli.
  * Wikidata: takim / ulke adlarinin Rusca, Turkce ve Turkmence karsiliklari.
Puan tablolari (genel / ic saha / dis saha), form, aralarindaki maclar ve skor
tahmini bu betikte hesaplanir.
"""
import difflib
import gzip
import itertools
import json
import math
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nesls  # noqa: E402
import extra as XT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, ".cache")
OUT = os.path.join(ROOT, "data", "data.js")
SITE = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
CORE = "https://sports.core.api.espn.com/v2/sports/soccer/leagues/"
BB_SITE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"
BB_CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/"
WD_SPARQL = "https://query.wikidata.org/sparql?format=json&query="
TSDB = "https://www.thesportsdb.com/api/v1/json/123/"
APF_BASE = "https://v3.football.api-sports.io/"
APF_KEY = (os.getenv("API_FOOTBALL_KEY") or "").strip()
APF_LEAGUES = {"tur.1": 203, "eng.1": 39, "esp.1": 140, "ger.1": 78, "ita.1": 135, "fra.1": 61}


# ---- Ligler ----------------------------------------------------------------
def L(id, tr, ru, tk, g, cup=False, nat=False, tier=1, tsdb=None, table=True, b=None):
    return {"id": id, "n": {"tr": tr, "ru": ru, "tk": tk}, "g": g, "cup": cup, "nat": nat, "tier": tier,
            "tsdb": tsdb, "table": table, "b": b}


LEAGUES = [
    L("tur.1", "Süper Lig", "Суперлига Турции", "Türkiýe Superligasy", "tr"),
    # Turkiye alt ligleri: TheSportsDB (ESPN akisinda yok)
    L("tur.2", "TFF 1. Lig", "Первая лига Турции", "Türkiýe 1-nji ligasy", "tr", tier=2, tsdb=4676),
    L("tur.3", "TFF 2. Lig", "Вторая лига Турции", "Türkiýe 2-nji ligasy", "tr", tier=2, tsdb=4679, table=False),
    L("rus.1", "Rusya Premier Ligi", "Российская Премьер-лига", "Russiýa Premýer-ligasy", "ru"),
    L("rus.2", "Rusya 1. Lig (FNL)", "Первая лига России (ФНЛ)", "Russiýa 1-nji ligasy (FNL)", "ru", tier=2, tsdb=4666),
    L("uefa.champions", "UEFA Şampiyonlar Ligi", "Лига чемпионов УЕФА", "UEFA Çempionlar ligasy", "eu", cup=True),
    L("uefa.europa", "UEFA Avrupa Ligi", "Лига Европы УЕФА", "UEFA Ýewropa ligasy", "eu", cup=True),
    L("uefa.europa.conf", "UEFA Konferans Ligi", "Лига конференций УЕФА", "UEFA Konferensiýa ligasy", "eu", cup=True),
    L("uefa.nations", "UEFA Uluslar Ligi", "Лига наций УЕФА", "UEFA Milletler ligasy", "nat", cup=True, nat=True),
    L("fifa.friendly", "Milli Hazırlık Maçları", "Товарищеские матчи сборных", "Ýygyndylaryň ýoldaşlyk oýunlary", "nat", cup=True, nat=True),
    L("fifa.worldq.uefa", "Dünya Kupası Avrupa Elemeleri", "Отбор ЧМ (Европа)", "Dünýä çempionatynyň saýlama tapgyry (Ýewropa)", "nat", cup=True, nat=True),
    L("uefa.euroq", "Avrupa Şampiyonası Elemeleri", "Отбор чемпионата Европы", "Ýewropa çempionatynyň saýlama tapgyry", "nat", cup=True, nat=True),
    L("caf.nations_qual", "Afrika Uluslar Kupası Elemeleri", "Отбор Кубка африканских наций", "Afrika Milletler kubogynyň saýlama tapgyry", "nat", cup=True, nat=True),
    L("eng.1", "Premier League", "Английская Премьер-лига", "Angliýa Premýer-ligasy", "en"),
    L("eng.2", "Championship (2. Lig)", "Чемпионшип (2-я лига)", "Çempionşip (2-nji liga)", "en", tier=2),
    L("eng.3", "League One (3. Lig)", "Лига 1 (3-я лига)", "Liga 1 (3-nji liga)", "en", tier=2),
    L("eng.4", "League Two (4. Lig)", "Лига 2 (4-я лига)", "Liga 2 (4-nji liga)", "en", tier=2),
    L("esp.1", "La Liga", "Ла Лига", "La Liga", "es"),
    L("esp.2", "La Liga 2 (2. Lig)", "Сегунда (2-я лига)", "La Liga 2 (2-nji liga)", "es", tier=2),
    L("ger.1", "Bundesliga", "Бундеслига", "Bundesliga", "de"),
    L("ger.2", "2. Bundesliga", "Вторая Бундеслига", "2-nji Bundesliga", "de", tier=2),
    L("ita.1", "Serie A", "Серия А", "A Seriýa", "it"),
    L("ita.2", "Serie B (2. Lig)", "Серия B (2-я лига)", "B Seriýa (2-nji liga)", "it", tier=2),
    L("fra.1", "Ligue 1", "Лига 1 (Франция)", "Liga 1 (Fransiýa)", "fr"),
    L("fra.2", "Ligue 2 (2. Lig)", "Лига 2 (Франция)", "Liga 2 (Fransiýa)", "fr", tier=2),
    L("ned.1", "Eredivisie", "Эредивизи", "Eredivisie", "nl"),
    L("ned.2", "Eerste Divisie (2. Lig)", "Первый дивизион (2-я лига)", "Eerste Divisie (2-nji liga)", "nl", tier=2),
    L("por.1", "Portekiz Ligi (Primeira Liga)", "Чемпионат Португалии (Примейра)", "Portugaliýa ligasy (Primeýra)", "pt"),
    # Portekiz 2. ligi: TheSportsDB (ESPN akisinda yok)
    L("por.2", "Portekiz 2. Lig (Liga Portugal 2)", "Вторая лига Португалии", "Portugaliýa 2-nji ligasy", "pt", tier=2, tsdb=4662),
    L("bel.1", "Belçika Pro Lig", "Про-лига Бельгии", "Belgiýa Pro-ligasy", "ot", b="BEL"),
    L("sco.1", "İskoçya Premiership", "Премьершип Шотландии", "Şotlandiýa Premýerşipi", "ot", b="SCO"),
    # Diger Avrupa ve dunya ligleri (ESPN; oranlar cogunlukla Nesine'den). Takvim yili ile oynanan liglerde
    # (Brezilya, Arjantin, MLS, Japonya, Sili, Iskandinavya) sezon Temmuz'da kesildigi icin puan tablosu gosterilmez.
    L("eng.5", "İngiltere Ulusal Lig (5. Lig)", "Национальная лига Англии (5-я лига)", "Angliýa Milli ligasy (5-nji liga)", "en", tier=2),
    L("sco.2", "İskoçya Championship", "Чемпионшип Шотландии", "Şotlandiýa Çempionşipi", "ot", tier=2, b="SCO"),
    L("gre.1", "Yunanistan Süper Lig", "Суперлига Греции", "Gresiýa Superligasy", "ot", b="GRE"),
    L("aut.1", "Avusturya Bundesliga", "Бундеслига Австрии", "Awstriýa Bundesligasy", "ot", b="AUT"),
    L("sui.1", "İsviçre Süper Lig", "Суперлига Швейцарии", "Şweýsariýa Superligasy", "ot", b="SUI"),
    L("den.1", "Danimarka Süper Lig", "Суперлига Дании", "Daniýa Superligasy", "ot", b="DEN"),
    L("swe.1", "İsveç Allsvenskan", "Аллсвенскан (Швеция)", "Şwesiýa Allswenskan", "ot", table=False, b="SWE"),
    L("nor.1", "Norveç Eliteserien", "Элитсерия (Норвегия)", "Norwegiýa Eliteserien", "ot", table=False, b="NOR"),
    L("ksa.1", "Suudi Arabistan Pro Lig", "Про-лига Саудовской Аравии", "Saud Arabystanynyň Pro-ligasy", "wd", b="KSA"),
    L("bra.1", "Brezilya Serie A", "Серия A Бразилии", "Braziliýa A Seriýasy", "wd", table=False, b="BRA"),
    L("bra.2", "Brezilya Serie B", "Серия B Бразилии", "Braziliýa B Seriýasy", "wd", tier=2, table=False, b="BRA"),
    L("arg.1", "Arjantin Ligi", "Чемпионат Аргентины", "Argentina ligasy", "wd", table=False, b="ARG"),
    L("usa.1", "ABD MLS", "MLS (США)", "ABŞ MLS", "wd", table=False, b="USA"),
    L("mex.1", "Meksika Liga MX", "Лига MX (Мексика)", "Meksika Liga MX", "wd", b="MEX"),
    L("jpn.1", "Japonya J1 Ligi", "Джей-лига 1 (Япония)", "Ýaponiýa J1 ligasy", "wd", table=False, b="JPN"),
    L("chi.1", "Şili Primera", "Примера Чили", "Çili Primera ligasy", "wd", table=False, b="CHI"),
    L("aus.1", "Avustralya A-League", "A-League (Австралия)", "Awstraliýa A-League", "wd", b="AUS"),
    # ESPN'de olmayan Dogu Avrupa ligleri: TheSportsDB (gol / kart ayrintisi ve ilk yari skoru yok)
    L("pol.1", "Polonya Ekstraklasa", "Экстракласа (Польша)", "Polşa Ekstraklasa", "ot", tsdb=4422, b="POL"),
    L("cze.1", "Çekya 1. Lig", "Первая лига Чехии", "Çehiýa 1-nji ligasy", "ot", tsdb=4631, b="CZE"),
    L("cro.1", "Hırvatistan 1. HNL", "Первая лига Хорватии", "Horwatiýa 1-nji ligasy", "ot", tsdb=4629, b="CRO"),
    L("srb.1", "Sırbistan Süper Lig", "Суперлига Сербии", "Serbiýa Superligasy", "ot", tsdb=4671, b="SRB"),
    L("rou.1", "Romanya Liga 1", "Лига 1 (Румыния)", "Rumyniýa Liga 1", "ot", tsdb=4691, b="ROU"),
    L("ukr.1", "Ukrayna Premier Lig", "Премьер-лига Украины", "Ukraina Premýer-ligasy", "ot", tsdb=4354, b="UKR"),
]
LGMAP = {l["id"]: l for l in LEAGUES}

HISTORY_START = "2025-08-01"   # aralarindaki maclar icin gecmis
DAYS_AHEAD = 7                 # bultende kac gun ilerisi (daha uzak maclarda bahis siteleri henuz oran acmiyor)
BREAK_DAYS = 21                # devre arasindaki ligde ilk tur bu kadar gun icindeyse bultene simdiden girer (oran acilana kadar yuzdelerle)
BREAK_ESPN = ("tur.1", "ger.1", "ger.2", "ita.2", "ned.1", "bel.1", "por.1", "gre.1", "uefa.champions", "uefa.europa")
AHEAD = {}                     # {lig: bultene alinacak son an}; yoksa DAYS_AHEAD
LOST_BEFORE = "2026-12-31T21:00Z"   # yeni yil (Turkiye saati): bundan once kaybeden kuponlar silindi (kullanici istegi); sonrakiler hep gosterilir
DETAIL_DAYS = 8                # kadro + oyuncu istatistigi kac gun ilerisi icin
RESULT_DAYS = 14               # sonuclar sayfasi / kupon sonuclandirma
STATS_FROM = "2026-12-21T16:00Z"   # isabet istatistikleri ve analizci karnesi bu andan itibaren sayilir (kullanici istegiyle sifirlandi)
MARGIN = 1.07                  # site oranlarindaki pay (model oranlari)
THREADS = 12
FINAL = {"STATUS_FULL_TIME", "STATUS_FINAL_AET", "STATUS_FINAL_PEN"}

NOW = datetime.now(timezone.utc)
SEASON_START = datetime(NOW.year if NOW.month >= 7 else NOW.year - 1, 7, 1, tzinfo=timezone.utc)


# ---- Yardimcilar -----------------------------------------------------------
def fx(s):
    """Kaynaktaki cift kodlanmis UTF-8 metinleri duzeltir (Ã‡ -> Ç)."""
    if not isinstance(s, str):
        return s
    if any(c in s for c in "ÃÅÄ"):
        for enc in ("cp1252", "latin1"):
            try:
                return s.encode(enc).decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                pass
    return s


def get(url, tries=3, ua="Mozilla/5.0"):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                return None
            time.sleep(1.5 * (i + 1))
        except Exception:
            time.sleep(1.5 * (i + 1))
    return None


def cache_read(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def cache_write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def pdate(s):
    for fmt in ("%Y-%m-%dT%H:%MZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return NOW


def pmap(fn, items, label="", threads=THREADS):
    out = []
    with ThreadPoolExecutor(threads) as ex:
        for i, r in enumerate(ex.map(fn, items), 1):
            out.append(r)
            if label and i % 500 == 0:
                print(f"   {label}: {i}/{len(items)}", flush=True)
    return out


def amer(v):
    v = float(v)
    if v == 0:
        return None
    return round(1 + v / 100 if v > 0 else 1 + 100 / abs(v), 2)


def frac(v):
    v = str(v).strip().upper()
    if v in ("EVS", "EVENS", "EVEN"):
        return 2.0
    try:
        if "/" in v:
            a, b = v.split("/")
            return round(float(a) / float(b) + 1, 2)
        f = float(v)
        return round(f, 2) if f > 1 else None
    except (ValueError, ZeroDivisionError):
        return None


# ---- Fikstur / sonuc -------------------------------------------------------
def halves(details, hid, aid, hs, as_):
    """Gol dakikalarindan devre skorlari: ([ilk yari], [ikinci yari]). Uzatma golleri (90+ disi 91-120) yarilara
    sayilmaz. Sayim mac skoruyla tutmazsa (eksik veri) None doner; kendi kalesine gol takimi iki yonde de denenir."""
    goals = []
    for d in details:
        if not d.get("scoringPlay") or d.get("shootout"):
            continue
        tid = str((d.get("team") or {}).get("id") or "")
        disp = str((d.get("clock") or {}).get("displayValue") or "")
        num = "".join(ch for ch in disp.split("'")[0] if ch.isdigit())
        if not num or tid not in (hid, aid):
            return None
        goals.append((int(num), tid == hid, bool(d.get("ownGoal"))))
    for flip in (False, True):
        cnt = {"h1": [0, 0], "h2": [0, 0], "all": [0, 0]}
        for mn, home, og in goals:
            side = 0 if home != (og and flip) else 1
            cnt["all"][side] += 1
            if mn <= 45:
                cnt["h1"][side] += 1
            elif mn <= 90:
                cnt["h2"][side] += 1
        if cnt["all"] == [hs, as_]:
            return cnt["h1"], cnt["h2"]
        if not any(g[2] for g in goals):
            break
    return None


def parse_event(e, lg):
    try:
        c = e["competitions"][0]
        st = e["status"]["type"]
        comp = {x["homeAway"]: x for x in c["competitors"]}

        def tm(x):
            t = x["team"]
            n = fx(t.get("displayName") or t.get("name") or "?")
            return {"id": str(t["id"]), "n": n, "s": fx(t.get("shortDisplayName") or n), "l": t.get("logo") or ""}

        def sc(x):
            try:
                return int(x.get("score") or 0)
            except (TypeError, ValueError):
                return 0

        ev = {"id": str(e["id"]), "lg": lg, "d": e["date"], "state": st.get("state"),
              "status": st.get("name"), "slug": (e.get("season") or {}).get("slug", ""),
              "h": tm(comp["home"]), "a": tm(comp["away"]), "hs": sc(comp["home"]), "as": sc(comp["away"]),
              "v": fx((c.get("venue") or {}).get("fullName") or "")}
        if lg != "nba" and st.get("state") == "post":
            hv = halves(c.get("details") or [], ev["h"]["id"], ev["a"]["id"], ev["hs"], ev["as"])
            if hv:
                ev["h1"], ev["h2"] = hv
            ev["ck"] = XT.ck_of(c, ev["h"]["id"], ev["a"]["id"])      # korner ve kartlar (bos liste: veri yok)
        return ev
    except Exception:
        return None


def load_day(job):
    lg, day = job
    key = day.strftime("%Y%m%d")
    path = os.path.join(CACHE, "sb", lg, key + ".json")
    old = day.date() <= (NOW - timedelta(days=3)).date()
    if old:
        c = cache_read(path)
        if c is not None:
            return c
    base = BB_SITE if lg == "nba" else SITE + lg + "/"
    d = get(f"{base}scoreboard?dates={key}&limit=200")
    if d is None:
        return cache_read(path) or []
    evs = [x for x in (parse_event(e, lg) for e in d.get("events", [])) if x]
    if old:
        cache_write(path, evs)
    return evs


def horizon(lid):
    return AHEAD.get(lid) or NOW + timedelta(days=DAYS_AHEAD)


def next_round(events):
    """Onumuzdeki hafta maci olmayan liglerin (devre arasi) ilk turunu bulur: AHEAD'i doldurur, ESPN maclarini ekler."""
    first = {}
    for e in events.values():
        dt = pdate(e["d"])
        if e["state"] == "pre" and dt > NOW:
            first[e["lg"]] = min(dt, first.get(e["lg"], dt))
    week = NOW + timedelta(days=DAYS_AHEAD)

    def scan(lid):
        out, stop = [], None
        for n in range(DAYS_AHEAD + 2, BREAK_DAYS + 4):
            day = NOW + timedelta(days=n)
            if n > BREAK_DAYS and not stop or stop and n > stop:
                break
            path = os.path.join(CACHE, "fut", lid, day.strftime("%Y%m%d") + ".json")
            c = cache_read(path)
            if not c or time.time() - c["ts"] > 12 * 3600:
                c = {"ts": time.time(), "ev": load_day((lid, day))}
                cache_write(path, c)
            out += [e for e in c["ev"] if e["state"] == "pre"]
            if out and not stop:
                stop = n + 3
        return out

    for evs in pmap(scan, [x for x in BREAK_ESPN if first.get(x, week) >= week], "devre arasi", threads=4):
        for e in evs:
            events.setdefault(e["id"], e)
            dt = pdate(e["d"])
            first[e["lg"]] = min(dt, first.get(e["lg"], dt))
    for lid, dt in first.items():
        lg = LGMAP.get(lid)
        if lg and lg["tsdb"] != "nes" and not lg["nat"] and week <= dt <= NOW + timedelta(days=BREAK_DAYS):
            AHEAD[lid] = dt + timedelta(days=3, hours=22)
    if AHEAD:
        print("   Devre arasindan donen ligler: " + ", ".join(f"{k} {first[k]:%d.%m}" for k in sorted(AHEAD, key=first.get)), flush=True)


CK_FILES, CK_SEC = 220, 100            # korner / kart verisi eski gunler icin azar azar tamamlanir (ESPN yorulmasin)


def ck_backfill(events, lgs):
    """Onbellekteki eski gunlerin korner ve kart sayilari: her calismada en yeni CK_FILES gun-lig dosyasi yeniden okunur."""
    todo = {}
    lim = NOW - timedelta(days=170)
    for e in events:
        if e["lg"] in lgs and e.get("state") == "post" and "ck" not in e and e["dt"] >= lim:
            # dosya gunu ESPN'in gunudur (ABD saati): mac saatinden 5 saat geri
            todo.setdefault((e["lg"], (e["dt"] - timedelta(hours=5)).strftime("%Y%m%d")), []).append(e)
    jobs, t0 = sorted(todo, key=lambda x: x[1], reverse=True)[:CK_FILES], time.time()

    def one(j):
        if time.time() - t0 > CK_SEC:
            return 0
        d = get(f"{SITE}{j[0]}/scoreboard?dates={j[1]}&limit=200")
        if d is None:
            return 0
        evs = [x for x in (parse_event(e, j[0]) for e in d.get("events", [])) if x]
        got = {x["id"]: x.get("ck", []) for x in evs}
        path = os.path.join(CACHE, "sb", j[0], j[1] + ".json")
        old = cache_read(path) or []
        for x in old + todo[j]:
            if x["id"] in got or x in todo[j]:
                x["ck"] = got.get(x["id"], [])
        if old:
            cache_write(path, old)
        return 1

    n = sum(pmap(one, jobs, threads=4))
    print(f"   Korner / kart: {n} gun tamamlandi, {len(todo) - n} gun sirada", flush=True)


# ---- TheSportsDB (Turkiye / Rusya alt ligleri) -----------------------------
_ts_lock = threading.Lock()
_ts_last = [0.0]


def ts_get(path):
    """Ucretsiz anahtar dakikada ~30 istek verir: istekler arasi 2.2 sn bekle."""
    for i in range(4):
        with _ts_lock:
            wait = 2.6 - (time.time() - _ts_last[0])
            if wait > 0:
                time.sleep(wait)
            _ts_last[0] = time.time()
        try:
            req = urllib.request.Request(TSDB + path, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            time.sleep(25 * (i + 1))
    return None


def apf_get(path, ttl=3 * 3600):
    """API-Football getter (3 saatlik agresif onbellek)."""
    if not APF_KEY:
        return None
    key = re.sub(r"[^a-z0-9_.-]+", "_", path.lower())
    cpath = os.path.join(CACHE, "apf", key + ".json")
    c = cache_read(cpath)
    if c and time.time() - c.get("ts", 0) < ttl:
        return c.get("d")
    try:
        req = urllib.request.Request(
            APF_BASE + path.lstrip("/"),
            headers={"User-Agent": "Mozilla/5.0", "x-apisports-key": APF_KEY, "Accept-Encoding": "gzip"},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            d = json.loads(raw.decode("utf-8"))
            cache_write(cpath, {"ts": time.time(), "d": d})
            return d
    except Exception:
        return (c or {}).get("d")


# ---- Gercek sakat / cezali listesi (FotMob) ----------------------------------------------------
# FotMob mac ozeti yaklasan maclar icin "unavailable" listesi verir: sakat / cezali, beklenen donus ve
# oyuncunun piyasa degeri. Anahtar gerektirmez. Piyasa degeri, eksigin takim icin agirligini belirler
# (ilk 11 ortalamasina gore 0.3 - 1.5): yedek oyuncunun yoklugu as oyuncununki kadar etkilemez.
FM_BASE = "https://www.fotmob.com/api/data/"
FM_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
FM_HOURS = 60                          # bu kadar saat icindeki maclar
FM_MAX = 300                           # en fazla mac ozeti (yakin ve ust lig maclari once)
FM_STAT = {"n": 0, "err": "", "fx": 0, "pick": 0}
_fm_block = [False]


def fm_get(path, ttl):
    """FotMob istegi (onbellekli). Erisim reddedilirse (403/429) bu calismada bir daha denenmez."""
    key = re.sub(r"[^a-z0-9_.-]+", "_", path.lower())
    cpath = os.path.join(CACHE, "fm", key + ".json")
    c = cache_read(cpath)
    if c and time.time() - c.get("ts", 0) < ttl:
        return c.get("d")
    if _fm_block[0]:
        return (c or {}).get("d")
    try:
        req = urllib.request.Request(FM_BASE + path, headers={"User-Agent": FM_UA, "Accept": "application/json",
                                                               "Accept-Encoding": "gzip", "Referer": "https://www.fotmob.com/"})
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            d = json.loads(raw.decode("utf-8"))
            cache_write(cpath, {"ts": time.time(), "d": d})
            return d
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429):
            _fm_block[0] = True
            FM_STAT["err"] = f"FotMob erisimi reddetti ({e.code})"
        return (c or {}).get("d")
    except Exception as ex:
        FM_STAT["err"] = "FotMob: " + str(ex)[:120]
        return (c or {}).get("d")


def load_fm_absences(upcoming):
    """{mac_id: {"h": [{"n", "w": inj|sus|doubt, "r", "k"}], "a": [...], "s": "fm"}} - verisi alinan maclar."""
    out = {}
    want = [m for m in upcoming if NOW - timedelta(hours=1) <= m["dt"] <= NOW + timedelta(hours=FM_HOURS)]
    rows = []
    days = sorted({(m["dt"] + timedelta(hours=dh)).strftime("%Y%m%d") for m in want for dh in (-3, 0, 3)})
    seen = set()
    for day in days:
        d = fm_get(f"matches?date={day}", ttl=4 * 3600) or {}
        for lg_ in d.get("leagues") or []:
            for x in lg_.get("matches") or []:
                st_ = x.get("status") or {}
                if x.get("id") in seen or st_.get("cancelled"):
                    continue
                seen.add(x.get("id"))
                try:
                    ts_ = datetime.strptime(st_.get("utcTime", "")[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
                except ValueError:
                    continue
                rows.append((ts_, (x.get("home") or {}).get("name") or "", (x.get("away") or {}).get("name") or "", x["id"]))
    pick = {}
    for m in want:
        t0, best = m["dt"].timestamp(), None
        hn = [m["h"]["n"], m["h"].get("s") or m["h"]["n"]]
        an = [m["a"]["n"], m["a"].get("s") or m["a"]["n"]]
        for ts_, h_, a_, fid in rows:
            if abs(ts_ - t0) > 5400:
                continue
            sc = min(max(name_sim(x, h_) for x in hn), max(name_sim(x, a_) for x in an))
            if sc >= 0.6 and (best is None or sc > best[0]):
                best = (sc, fid)
        if best:
            pick[m["id"]] = (best[1], LGMAP.get(m["lg"], {}).get("tier", 2), m["dt"])
    FM_STAT["fx"], FM_STAT["pick"] = len(rows), len(pick)
    order = sorted(pick, key=lambda i: (pick[i][1], pick[i][2]))[:FM_MAX]

    def one(mid):
        # mac yaklastikca daha sik yenilenir: 24 saatten yakin maclar 2, digerleri 4 saatte bir
        near = pick[mid][2] - NOW < timedelta(hours=24)
        return mid, fm_get(f"matchDetails?matchId={pick[mid][0]}", ttl=(2 if near else 4) * 3600 - 300)

    for mid, d in pmap(one, order, "eksik", threads=4):
        lu = ((d or {}).get("content") or {}).get("lineup") or {}
        if not lu.get("homeTeam") or not lu.get("awayTeam"):
            continue
        side = {"h": None, "a": None, "s": "fm"}
        for k_, tk in (("h", "homeTeam"), ("a", "awayTeam")):
            t_ = lu[tk]
            if "unavailable" not in t_:              # FotMob bu takimin eksiklerini izlemiyor: bilinmiyor (kadro tahmini kalir)
                continue
            side[k_] = []
            starters = t_.get("starters") or []
            avg = (t_.get("totalStarterMarketValue") or 0) / max(len(starters), 1) or None
            for x in t_.get("unavailable") or []:
                un = x.get("unavailability") or {}
                typ, ret = (un.get("type") or "").lower(), un.get("expectedReturn") or ""
                nm = fx(x.get("name") or "")
                if not nm:
                    continue
                w = "sus" if "suspen" in typ else "doubt" if re.search(r"doubt|back in training|questionable", ret + " " + typ, re.I) else "inj"
                mv = x.get("marketValue") or 0
                kw = round(min(1.5, max(0.3, mv / avg)), 2) if avg and mv else 1.0
                side[k_].append({"n": nm, "w": w, "r": ret[:40], "k": kw})
        if side["h"] is not None or side["a"] is not None:
            out[mid] = side
    FM_STAT["n"] = len(out)
    return out


# ---- Gercek sakat / cezali listesi (Nesine istatistik) --------------------------------------
# Nesine'nin mac istatistik servisi (istatistik.nesine.com, Sakat & Cezali sekmesi) bultendeki her mac icin
# eksik listesini verir: oyuncu, sebep (sakatlik / ceza / supheli), sezondaki mac ve ilk 11 sayisi, gol, asist.
# Oyuncunun agirligi (k, 0.3 - 1.5) ilk 11'e cikma oranindan ve gol katkisindan hesaplanir.
NS_STATS = "https://apistats.nesine.com/api/v3/HeadToHead/{}/MissingPlayers"
NS_HOURS = 72
NS_STAT = {"n": 0, "try": 0, "err": ""}


def ns_get(code, ttl):
    cpath = os.path.join(CACHE, "nsmp", f"{code}.json")
    c = cache_read(cpath)
    if c and time.time() - c.get("ts", 0) < ttl:
        return c.get("d")
    try:
        req = urllib.request.Request(NS_STATS.format(code), headers={
            "User-Agent": FM_UA, "Accept": "application/json", "Accept-Encoding": "gzip",
            "Referer": "https://istatistik.nesine.com/", "Origin": "https://istatistik.nesine.com"})
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
        d = (json.loads(raw.decode("utf-8")) or {}).get("d")
        cache_write(cpath, {"ts": time.time(), "d": d})
        return d
    except Exception as ex:
        NS_STAT["err"] = "Nesine istatistik: " + str(ex)[:100]
        return (c or {}).get("d")


def load_nes_absences(upcoming, codes):
    """{mac_id: {"h": [...], "a": [...], "s": "nes"}} - Nesine'de eslesen yakin maclar."""
    want = [m for m in upcoming if m["id"] in codes and NOW - timedelta(hours=1) <= m["dt"] <= NOW + timedelta(hours=NS_HOURS)]
    NS_STAT["try"] = len(want)

    def one(m):
        near = m["dt"] - NOW < timedelta(hours=24)
        return m["id"], ns_get(codes[m["id"]], (2 if near else 4) * 3600 - 300)

    out = {}
    for mid, d in pmap(one, want, "eksik-nesine", threads=6):
        if not isinstance(d, dict) or not (d.get("HT") or d.get("AT")):
            continue
        side = {"h": [], "a": [], "s": "nes"}
        lists = [((d.get(tk) or {}).get("MSP") or []) for tk in ("HT", "AT")]
        top = max([x.get("LNP") or 0 for L in lists for x in L] + [8])
        for k_, L in zip(("h", "a"), lists):
            for x in L:
                nm = fx(x.get("NM") or "")
                if not nm:
                    continue
                dsc, rsn = x.get("DSC") or "", x.get("RSN") or ""
                w = "sus" if re.search(r"ceza|kart|suspen", dsc + " " + rsn, re.I) else \
                    "doubt" if re.search(r"şüph|suph|belirsiz|doubt", dsc + " " + rsn, re.I) else "inj"
                ln, ga = x.get("LNP") or 0, (x.get("GL") or 0) + (x.get("ASS") or 0)
                kw = round(min(1.5, max(0.3, 0.3 + 1.1 * ln / top + 0.05 * min(ga, 6))), 2)
                side[k_].append({"n": nm, "w": w, "r": (rsn or dsc)[:40], "k": kw})
        out[mid] = side
    NS_STAT["n"] = len(out)
    return out


# ---- Gercek sakat / cezali listesi (API-Football) ------------------------------------------
# ESPN futbolda sakatlik vermez; anahtar (API_FOOTBALL_KEY) varsa yaklasan maclarin resmi eksik listesi
# alinir: sakat, cezali (kirmizi kart / kart cezasi) ve suphe. Ucretsiz plan gunde 100 istek verir:
# gun basina tek fikstur istegi (6 saat onbellek) + 20'serli mac paketleriyle eksik istegi (2.5 saat onbellek).
# Anahtar yoksa ya da veri gelmezse site son kadrolardan cikarilan eksik tahminiyle devam eder.
APF_INJ_HOURS = 60                     # bu kadar saat icindeki maclar
APF_INJ_MAX = 120                      # en fazla mac (6 paket); yakin ve ust lig maclari once
APF_STAT = {"n": 0, "err": "", "fx": 0, "pick": 0, "ok": 0}


def load_apf_absences(upcoming):
    """{mac_id: {"h": [{"n", "w": inj|sus|doubt, "r"}], "a": [...]}} - yalnizca verisi alinabilen maclar."""
    out = {}
    if not APF_KEY:
        APF_STAT["err"] = "API_FOOTBALL_KEY tanimli degil"
        return out
    # ucretsiz plan yalnizca dun / bugun / yarin tarihlerine izin verir: daha ilerisi sonraki gunlerin
    # guncellemelerinde alinir (analiz zaten 2 saatte bir yenilenir)
    last_day = (NOW + timedelta(days=1)).strftime("%Y-%m-%d")
    want = [m for m in upcoming if NOW - timedelta(hours=1) <= m["dt"] <= NOW + timedelta(hours=APF_INJ_HOURS)
            and m["dt"].strftime("%Y-%m-%d") <= last_day]
    rows = []
    for day in sorted({m["dt"].strftime("%Y-%m-%d") for m in want}):
        r = apf_get(f"fixtures?date={day}", ttl=6 * 3600) or {}
        if r.get("errors"):
            APF_STAT["err"] = "fixtures " + day + ": " + str(r["errors"])[:200]
        for it in r.get("response") or []:
            f_, tm = it.get("fixture") or {}, it.get("teams") or {}
            h_, a_ = tm.get("home") or {}, tm.get("away") or {}
            if f_.get("id") and h_.get("id") and a_.get("id"):
                rows.append((f_.get("timestamp") or 0, h_.get("name") or "", a_.get("name") or "", f_["id"], h_["id"], a_["id"]))
    pick = {}
    for m in want:
        t0, best = m["dt"].timestamp(), None
        hn = [m["h"]["n"], m["h"].get("s") or m["h"]["n"]]
        an = [m["a"]["n"], m["a"].get("s") or m["a"]["n"]]
        for ts_, h_, a_, fid, hid, aid in rows:
            if abs(ts_ - t0) > 3600:
                continue
            sc = min(max(name_sim(x, h_) for x in hn), max(name_sim(x, a_) for x in an))
            if sc >= 0.6 and (best is None or sc > best[0]):
                best = (sc, fid, hid, aid)
        if best:
            pick[m["id"]] = (best[1], best[2], best[3], LGMAP.get(m["lg"], {}).get("tier", 2), m["dt"])
    APF_STAT["fx"], APF_STAT["pick"] = len(rows), len(pick)
    order = sorted(pick, key=lambda i: (pick[i][3], pick[i][4]))[:APF_INJ_MAX]
    fids = [pick[i][0] for i in order]
    got, inj = set(), defaultdict(list)
    for i in range(0, len(fids), 20):
        part = fids[i:i + 20]
        r = apf_get("injuries?ids=" + "-".join(str(x) for x in part), ttl=2.5 * 3600)
        if not r or r.get("errors"):
            APF_STAT["err"] = "injuries: " + (str(r["errors"])[:200] if r and r.get("errors") else "yanit yok")
            continue
        got |= set(part)
        for x in r.get("response") or []:
            inj[(x.get("fixture") or {}).get("id")].append(x)
    for mid in order:
        fid, hid, aid = pick[mid][:3]
        if fid not in got:
            continue
        side = {"h": [], "a": []}
        for x in inj.get(fid, []):
            pl, tid = x.get("player") or {}, (x.get("team") or {}).get("id")
            s_ = "h" if tid == hid else "a" if tid == aid else None
            nm = fx(pl.get("name") or "")
            if not s_ or not nm or any(y["n"] == nm for y in side[s_]):
                continue
            typ, rs = (pl.get("type") or "").lower(), pl.get("reason") or ""
            w = "doubt" if "question" in typ else "sus" if re.search(r"suspen|red card|yellow card|card", rs, re.I) else "inj"
            side[s_].append({"n": nm, "w": w, "r": rs[:40]})
        out[mid] = side
    APF_STAT["n"], APF_STAT["ok"] = len(out), len(got)
    return out


def load_apf_preds(upcoming):
    """Onumuzdeki 3 gunde, sadece 1. lig maclari icin API-Football tahminlerini yukler."""
    out = {}
    if not APF_KEY:
        return out

    def pct(v):
        try:
            if v is None:
                return None
            if isinstance(v, str):
                v = v.strip().replace("%", "")
            x = float(v)
            if x > 1:
                x /= 100.0
            return min(max(x, 0.0), 1.0)
        except Exception:
            return None

    horizon = NOW + timedelta(days=3)
    targets = defaultdict(set)  # (YYYY-MM-DD, apf_league) -> {(home_norm, away_norm)}
    for m in upcoming:
        try:
            if m["lg"] not in APF_LEAGUES or not (NOW - timedelta(hours=1) <= m["dt"] <= horizon):
                continue
            day = m["dt"].strftime("%Y-%m-%d")
            targets[(day, APF_LEAGUES[m["lg"]])].add((norm(m["h"]["n"]), norm(m["a"]["n"])))
        except Exception:
            continue

    pred_calls, pred_cap = 0, 72
    for (day, league_id), pairs in sorted(targets.items()):
        try:
            fx = apf_get(f"fixtures?date={day}&league={league_id}") or {}
            for item in fx.get("response") or []:
                try:
                    teams = item.get("teams") or {}
                    hn = (teams.get("home") or {}).get("name") or ""
                    an = (teams.get("away") or {}).get("name") or ""
                    nk = (norm(hn), norm(an))
                    rk = (nk[1], nk[0])
                    if nk not in pairs and rk not in pairs:
                        continue
                    if pred_calls >= pred_cap:
                        return out
                    fid = ((item.get("fixture") or {}).get("id"))
                    if not fid:
                        continue
                    pred_calls += 1
                    pd = apf_get(f"predictions?fixture={fid}") or {}
                    pr = ((pd.get("response") or [{}])[0].get("predictions") or {})
                    per = pr.get("percent") or {}

                    w = pct(per.get("home"))
                    d = pct(per.get("draw"))
                    l = pct(per.get("away"))
                    if None in (w, d, l):
                        continue
                    sm = w + d + l
                    if sm <= 0:
                        continue
                    w, d, l = w / sm, d / sm, l / sm

                    o25 = pct(per.get("over_2.5")) or pct(per.get("over25")) or 0.5
                    u25 = pct(per.get("under_2.5")) or pct(per.get("under25"))
                    if u25 is None:
                        u25 = max(0.0, min(1.0, 1 - o25))
                    by = pct(per.get("btts_yes")) or pct(per.get("btts")) or 0.5
                    bn = pct(per.get("btts_no"))
                    if bn is None:
                        bn = max(0.0, min(1.0, 1 - by))

                    out[nk] = {
                        "w": w,
                        "d": d,
                        "l": l,
                        "u25": u25,
                        "o25": o25,
                        "btts_yes": by,
                        "btts_no": bn,
                    }
                except Exception:
                    continue
        except Exception:
            continue
    return out


def ts_parse(e, lg):
    """TheSportsDB mac kaydini sitenin mac kaydina cevirir (ertelenen / bozuk kayit: None)."""
    try:
        stt = (e.get("strStatus") or "NS").upper()
        if e.get("strPostponed") == "yes" or stt in ("PST", "POSTPONED", "CANC", "ABD"):
            return None
        done_ = stt in ("FT", "AET", "PEN", "MATCH FINISHED") and e.get("intHomeScore") is not None
        tsv = (e.get("strTimestamp") or (e["dateEvent"] + "T" + (e.get("strTime") or "12:00:00")))[:16]
        return {"id": "T" + str(e["idEvent"]), "lg": lg["id"], "d": tsv + "Z",
                "state": "post" if done_ else "pre",
                "status": "STATUS_FULL_TIME" if done_ else "STATUS_SCHEDULED", "slug": "",
                "h": {"id": "T" + str(e["idHomeTeam"]), "n": e["strHomeTeam"], "s": e["strHomeTeam"],
                      "l": e.get("strHomeTeamBadge") or ""},
                "a": {"id": "T" + str(e["idAwayTeam"]), "n": e["strAwayTeam"], "s": e["strAwayTeam"],
                      "l": e.get("strAwayTeamBadge") or ""},
                "hs": int(e.get("intHomeScore") or 0), "as": int(e.get("intAwayScore") or 0),
                "v": e.get("strVenue") or ""}
    except Exception:
        return None


TS_HIST = [45]                       # bir calismada gecen sezondan indirilen en fazla tur (hafiza birkac calismada dolar)


def tsdb_history(lg):
    """Alt ligin GECEN sezonki maclari (ajanlarin uzun sureli takim hafizasi icin). Bir kez indirilir, onbellekte kalir."""
    lid, season, out, empties = lg["tsdb"], f"{SEASON_START.year - 1}-{SEASON_START.year}", [], 0
    for rnd in range(1, 47):
        path = os.path.join(CACHE, "tsdb", f"{lid}_{season}_{rnd}.json")
        c = cache_read(path)
        if c is None:
            if TS_HIST[0] <= 0:
                break
            TS_HIST[0] -= 1
            d = ts_get(f"eventsround.php?id={lid}&r={rnd}&s={season}")
            if d is None:
                continue
            c = {"ts": time.time(), "ev": [x for x in (ts_parse(e, lg) for e in d.get("events") or []) if x]}
            cache_write(path, c)
        empties = 0 if c["ev"] else empties + 1
        if empties >= 2:
            break
        out += [e for e in c["ev"] if e["status"] in FINAL]
    return out


def tsdb_events(lg):
    """Bir ligin sezon fiksturunu tur tur okur; bitmis turlar onbellekten gelir."""
    lid, season = lg["tsdb"], f"{SEASON_START.year}-{SEASON_START.year + 1}"
    out, fails, empties = [], 0, 0
    for rnd in range(1, 51):
        path = os.path.join(CACHE, "tsdb", f"{lid}_{season}_{rnd}.json")
        c = cache_read(path)
        fresh = False
        if c is not None:
            evs = c["ev"]
            dts = [pdate(e["d"]) for e in evs]
            final = bool(evs) and all(e["status"] in FINAL for e in evs)
            near = any(NOW - timedelta(days=5) <= d <= NOW + timedelta(days=DAYS_AHEAD + 2) for d in dts)
            age = time.time() - c.get("ts", 0)
            fresh = (final and (not near or age < 20 * 3600)) or (not final and not near and age < 6 * 86400) \
                or (near and age < 3 * 3600)
            # bitmis olmasi gereken ama sonucu olmayan mac varsa 3 saat beklenmez (sonuclar 5 saate kadar gecikiyordu)
            if age > 15 * 60 and any(e["status"] not in FINAL and NOW - timedelta(days=2) < d < NOW - timedelta(minutes=105)
                                     for e, d in zip(evs, dts)):
                fresh = False
        if not fresh:
            d = ts_get(f"eventsround.php?id={lid}&r={rnd}&s={season}")
            if d is None:
                # gecici hata: onbellekte ne varsa onu kullan, sonraki tura gec
                fails += 1
                for e in (c or {}).get("ev", []):
                    e["tr"] = [lid, rnd, season]
                out.extend((c or {}).get("ev", []))
                if fails >= 3:
                    break
                continue
            else:
                fails = 0
                evs = [x for x in (ts_parse(e, lg) for e in d.get("events") or []) if x]
                cache_write(path, {"ts": time.time(), "ev": evs})
        if not evs:
            empties += 1
            if empties >= 2:                  # iki bos tur ust uste: sezon fiksturu bitti
                break
            continue
        empties = 0
        for e in evs:
            e["tr"] = [lid, rnd, season]      # canli skor: tarayici tum turu tek istekle okur
        out.extend(evs)
    return out


# ---- Kadro (oynanmis mac) --------------------------------------------------
def load_lineup(job):
    lg, eid = job
    path = os.path.join(CACHE, "lu", eid + ".json")
    c = cache_read(path)
    if c is not None:
        return eid, c
    d = get(f"{SITE}{lg}/summary?event={eid}")
    if d is None:
        return eid, {}
    res = {}
    for r in d.get("rosters") or []:
        tid = str((r.get("team") or {}).get("id"))
        xi, bench = [], []
        for p in r.get("roster") or []:
            a = p.get("athlete") or {}
            name = fx(a.get("displayName") or a.get("fullName") or "")
            if not name:
                continue
            if p.get("starter"):
                try:
                    place = int(p.get("formationPlace") or 0)
                except (TypeError, ValueError):
                    place = 0
                xi.append({"n": name, "j": p.get("jersey") or "",
                           "p": (p.get("position") or {}).get("abbreviation") or "", "o": place})
            else:
                bench.append(name)
        if xi:
            res[tid] = {"f": r.get("formation") or "", "xi": xi, "bench": bench, "red": []}
    for k in d.get("keyEvents") or []:
        if "red" in ((k.get("type") or {}).get("type") or "").lower():
            tid = str((k.get("team") or {}).get("id"))
            for pt in k.get("participants") or []:
                nm = fx((pt.get("athlete") or {}).get("displayName") or "")
                if nm and tid in res:
                    res[tid]["red"].append(nm)
    # kadrosu olmayan maclari da onbellekle (tekrar tekrar indirilmesin)
    cache_write(path, res)
    return eid, res


# ---- Oyuncu istatistikleri -------------------------------------------------
def load_roster(job):
    lg, tid = job
    path = os.path.join(CACHE, "ro", f"{lg}_{tid}.json")
    c = cache_read(path)
    if c and time.time() - c.get("ts", 0) < 20 * 3600:
        return (lg, tid), c["p"]
    d = get(f"{SITE}{lg}/teams/{tid}/roster")
    if d is None:
        return (lg, tid), (c or {}).get("p", [])
    out = []
    for a in d.get("athletes") or []:
        st = {}
        for cat in ((a.get("statistics") or {}).get("splits") or {}).get("categories") or []:
            for s in cat.get("stats") or []:
                st[s.get("name")] = s.get("value") or 0
        ap = int(st.get("appearances", 0))
        if ap <= 0:
            continue
        iv = lambda k: int(st.get(k, 0) or 0)
        out.append({"n": fx(a.get("displayName") or ""), "p": (a.get("position") or {}).get("abbreviation") or "",
                    "j": a.get("jersey") or "", "ap": ap, "g": iv("totalGoals"), "a": iv("goalAssists"),
                    "sh": iv("totalShots"), "sot": iv("shotsOnTarget"), "yc": iv("yellowCards"),
                    "rc": iv("redCards"), "sv": iv("saves")})
    out.sort(key=lambda p: (-p["g"], -p["a"], -p["ap"]))
    out = out[:14]
    cache_write(path, {"ts": time.time(), "p": out})
    return (lg, tid), out


# ---- Oranlar ---------------------------------------------------------------
B365 = {"preMatchFullTimeResultHome": "1", "preMatchFullTimeResultDraw": "X",
        "preMatchFullTimeResultAway": "2", "preMatchDoubleChanceHomeOrDraw": "1X",
        "preMatchDoubleChanceHomeOrAway": "12", "preMatchDoubleChanceDrawOrAway": "X2"}


def load_odds(m):
    """Doner: {'b365': {...}} ve/veya {'alt': {'name', '1','X','2', 'line','O','U'}}"""
    if m["id"][:1] in "TN":          # TheSportsDB / Nesine ligi maclarinda oran akisi yok
        return m["id"], {}
    bb = m["lg"] == "nba"
    base = BB_CORE if bb else CORE + m["lg"] + "/"
    d = get(f"{base}events/{m['id']}/competitions/{m['id']}/odds")
    res = {}
    for it in (d or {}).get("items") or []:
        prov = it.get("provider") or {}
        if str(prov.get("id")) == "2000" and not bb:
            out = {}
            to = (it.get("bettingOdds") or {}).get("teamOdds") or {}
            for k, key in B365.items():
                val = frac((to.get(k) or {}).get("value", ""))
                if val:
                    out[key] = val
            for k, key in (("homeTeamOdds", "1"), ("awayTeamOdds", "2")):
                if key not in out:
                    val = ((it.get(k) or {}).get("odds") or {}).get("value")
                    if val and val > 1:
                        out[key] = round(float(val), 2)
            if "X" not in out:
                val = (it.get("drawOdds") or {}).get("value")
                if val and val > 1:
                    out["X"] = round(float(val), 2)
            try:
                hc = float((to.get("preMatchOverUnderHandicap") or {}).get("value"))
                ov = frac((to.get("preMatchGoalLineOver") or {}).get("value", ""))
                un = frac((to.get("preMatchGoalLineUnder") or {}).get("value", ""))
                if hc == 2.5 and ov and un:
                    out["O2.5"], out["U2.5"] = ov, un
            except (TypeError, ValueError):
                pass
            if all(k in out for k in ("1", "X", "2")):
                res["b365"] = out
        elif "alt" not in res:
            try:
                alt = {"name": prov.get("name") or "Piyasa",
                       "1": amer((it.get("homeTeamOdds") or {}).get("moneyLine")),
                       "2": amer((it.get("awayTeamOdds") or {}).get("moneyLine"))}
                if not bb:
                    alt["X"] = amer((it.get("drawOdds") or {}).get("moneyLine"))
                if it.get("overUnder") and it.get("overOdds") and it.get("underOdds"):
                    alt["line"] = float(it["overUnder"])
                    alt["O"] = amer(it["overOdds"])
                    alt["U"] = amer(it["underOdds"])
            except (TypeError, ValueError):
                continue
            if alt.get("1") and alt.get("2") and (bb or alt.get("X")):
                res["alt"] = alt
    return m["id"], res


# ---- Tahmin modeli (Poisson) -----------------------------------------------
MAXG = 8


def pois(lam):
    return [math.exp(-lam) * lam ** k / math.factorial(k) for k in range(MAXG + 1)]


def outcome(lh, la):
    ph, pa = pois(lh), pois(la)
    p1 = px = p2 = 0.0
    for i in range(MAXG + 1):
        for j in range(MAXG + 1):
            p = ph[i] * pa[j]
            if i > j:
                p1 += p
            elif i == j:
                px += p
            else:
                p2 += p
    s = p1 + px + p2
    return p1 / s, px / s, p2 / s


GRID = [round(0.15 + 0.05 * i, 2) for i in range(72)]
_TABLE = None


def market_lambdas(q1, qx, q2):
    """Piyasa olasiliklarina en iyi uyan gol beklentilerini bulur."""
    global _TABLE
    if _TABLE is None:
        _TABLE = [(a, b) + outcome(a, b) for a in GRID for b in GRID]
    best, be = None, 9
    for a, b, p1, px, p2 in _TABLE:
        e = (p1 - q1) ** 2 + (px - qx) ** 2 + (p2 - q2) ** 2
        if e < be:
            be, best = e, (a, b)
    return best


def devig(os_):
    """Oranlardan site payini ayiklar (us yontemi): favorilerin sansini oransal yontemden daha dogru verir.
    4921 macta Brier 0.58612 -> 0.58556; %70 denen favoriler gercekte de %70'in biraz ustunde geliyor."""
    a, b = 0.4, 3.0
    for _ in range(40):
        k = (a + b) / 2
        if sum((1 / x) ** k for x in os_) > 1:
            a = k
        else:
            b = k
    v = [(1 / x) ** k for x in os_]
    t = sum(v)
    return [x / t for x in v]


def _p_le(t, n):
    return sum(math.exp(-t) * t ** i / math.factorial(i) for i in range(n + 1))


def sharp_market(b365, alt, nes):
    """Payi dusuk sitelerin (DraftKings, bet365; yoksa Nesine) oranlarindan mac sonucu olasiliklari ve gol beklentisi.
    Doner: [p1, px, p2, ev xG, dep xG] ya da None. Toplam gol, alt/ust cizgisinden cozulur."""
    src = [x for x in (alt, b365) if x and all(x.get(k) for k in ("1", "X", "2"))] or \
          [x for x in (nes,) if x and all(x.get(k) for k in ("1", "X", "2"))]
    if not src:
        return None
    qs = [devig([x["1"], x["X"], x["2"]]) for x in src]
    q = [sum(v[i] for v in qs) / len(qs) for i in range(3)]
    lh, la = market_lambdas(*q)
    tot = []
    if alt and alt.get("line") and alt["line"] % 1 == 0.5 and alt.get("O") and alt.get("U"):
        tot.append((int(alt["line"]), devig([alt["O"], alt["U"]])[0]))
    if b365 and b365.get("O2.5") and b365.get("U2.5"):
        tot.append((2, devig([b365["O2.5"], b365["U2.5"]])[0]))
    if not tot and nes and nes.get("O2.5") and nes.get("U2.5"):
        tot.append((2, devig([nes["O2.5"], nes["U2.5"]])[0]))
    if tot:
        ts = []
        for n, po in tot:
            lo, hi = 0.5, 7.0
            for _ in range(24):
                t = (lo + hi) / 2
                if 1 - _p_le(t, n) < po:
                    lo = t
                else:
                    hi = t
            ts.append(t)
        f = sum(ts) / len(ts) / (lh + la)
        lh, la = _clampl(lh * f, 0.1, 5.0), _clampl(la * f, 0.1, 5.0)
    return [round(x, 4) for x in q] + [round(lh, 3), round(la, 3)]


def team_stats(games):
    st = defaultdict(lambda: {k: {"p": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0,
                                  "cs": 0, "btts": 0, "o25": 0} for k in ("home", "away")})
    hg = ag = 0
    for g in games:
        hg += g["hs"]
        ag += g["as"]
        for side, tid, gf, ga in (("home", g["h"]["id"], g["hs"], g["as"]),
                                  ("away", g["a"]["id"], g["as"], g["hs"])):
            s = st[tid][side]
            s["p"] += 1
            s["gf"] += gf
            s["ga"] += ga
            s["w" if gf > ga else "d" if gf == ga else "l"] += 1
            s["cs"] += ga == 0
            s["btts"] += gf > 0 and ga > 0
            s["o25"] += gf + ga > 2
    n = max(len(games), 1)
    avg_h = hg / n if games else 1.5
    avg_a = ag / n if games else 1.2
    return st, max(avg_h, 0.6), max(avg_a, 0.5)


def model_lambdas(st, avg_h, avg_a, hid, aid, form_h, form_a):
    K = 4.0
    h, a = st[hid], st[aid]

    def rate(gf, n, avg):
        return (gf + K * avg) / (n + K) / avg

    att_h = rate(h["home"]["gf"], h["home"]["p"], avg_h)
    def_h = rate(h["home"]["ga"], h["home"]["p"], avg_a)
    att_a = rate(a["away"]["gf"], a["away"]["p"], avg_a)
    def_a = rate(a["away"]["ga"], a["away"]["p"], avg_h)
    avg_all = (avg_h + avg_a) / 2
    att_h_all = rate(h["home"]["gf"] + h["away"]["gf"], h["home"]["p"] + h["away"]["p"], avg_all)
    def_h_all = rate(h["home"]["ga"] + h["away"]["ga"], h["home"]["p"] + h["away"]["p"], avg_all)
    att_a_all = rate(a["home"]["gf"] + a["away"]["gf"], a["home"]["p"] + a["away"]["p"], avg_all)
    def_a_all = rate(a["home"]["ga"] + a["away"]["ga"], a["home"]["p"] + a["away"]["p"], avg_all)
    lh = avg_h * (0.6 * att_h + 0.4 * att_h_all) * (0.6 * def_a + 0.4 * def_a_all)
    la = avg_a * (0.6 * att_a + 0.4 * att_a_all) * (0.6 * def_h + 0.4 * def_h_all)
    lh *= 1 + 0.12 * (form_h - 0.5) - 0.06 * (form_a - 0.5)
    la *= 1 + 0.12 * (form_a - 0.5) - 0.06 * (form_h - 0.5)
    return min(max(lh, 0.25), 3.6), min(max(la, 0.2), 3.4)


def predict(lh, la):
    ph, pa = pois(lh), pois(la)
    mat = [[ph[i] * pa[j] for j in range(MAXG + 1)] for i in range(MAXG + 1)]
    for i in range(2):
        for j in range(2):
            mat[i][j] *= _dc_tau(i, j, lh, la)
    tot = sum(map(sum, mat))
    mat = [[v / tot for v in r] for r in mat]
    p1 = sum(mat[i][j] for i in range(MAXG + 1) for j in range(MAXG + 1) if i > j)
    px = sum(mat[i][i] for i in range(MAXG + 1))
    p2 = 1 - p1 - px

    def over(n):
        return sum(mat[i][j] for i in range(MAXG + 1) for j in range(MAXG + 1) if i + j > n)

    btts = sum(mat[i][j] for i in range(1, MAXG + 1) for j in range(1, MAXG + 1))
    scores = sorted(((mat[i][j], i, j) for i in range(6) for j in range(6)), reverse=True)
    top = [[i, j, round(p, 4)] for p, i, j in scores[:6]]
    best = max((p1, "1"), (px, "X"), (p2, "2"))
    if best[0] >= 0.45:
        ok = {"1": lambda i, j: i > j, "X": lambda i, j: i == j, "2": lambda i, j: i < j}[best[1]]
        sc = next([i, j] for p, i, j in scores if ok(i, j))
    else:
        sc = [scores[0][1], scores[0][2]]
    h1, a1 = pois(lh * 0.44), pois(la * 0.44)
    ht = max(((h1[i] * a1[j], i, j) for i in range(4) for j in range(4)))
    r = lambda v: round(v, 4)
    return {"lh": round(lh, 2), "la": round(la, 2), "p1": r(p1), "px": r(px), "p2": r(p2),
            "o15": r(over(1)), "o25": r(over(2)), "o35": r(over(3)), "btts": r(btts),
            "score": sc, "ht": [ht[1], ht[2]], "top": top}


def odd(p):
    p = min(max(p, 0.012), 0.97)
    return round(max(1.01, 1 / (p * MARGIN)), 2)


# ---- Puan tablosu ----------------------------------------------------------
def build_tables(games, team_ids):
    rows = {k: {t: {"t": t, "p": 0, "w": 0, "d": 0, "l": 0, "gf": 0, "ga": 0, "pts": 0, "f": []}
                for t in team_ids} for k in ("all", "home", "away")}
    for g in sorted(games, key=lambda x: x["d"]):
        for side, tid, gf, ga in (("home", g["h"]["id"], g["hs"], g["as"]),
                                  ("away", g["a"]["id"], g["as"], g["hs"])):
            res = "W" if gf > ga else "D" if gf == ga else "L"
            for k in ("all", side):
                r = rows[k].get(tid)
                if r is None:
                    continue
                r["p"] += 1
                r["gf"] += gf
                r["ga"] += ga
                r[res.lower()] += 1
                r["pts"] += 3 if res == "W" else 1 if res == "D" else 0
                r["f"].append(res)
    out = {}
    for k, d in rows.items():
        lst = sorted(d.values(), key=lambda r: (-r["pts"], -(r["gf"] - r["ga"]), -r["gf"]))
        for r in lst:
            r["f"] = r["f"][-5:]
        out[k] = lst
    return out


# ---- Takim adlarinin cevirisi (Wikidata, toplu sorgu) ----------------------
WD_UA = "bulletin-updater/1.0 (python-urllib)"
LG_COUNTRY = {"tur.1": "Q43", "tur.2": "Q43", "tur.3": "Q43", "rus.1": "Q159", "rus.2": "Q159",
              "eng.1": "Q145", "eng.2": "Q145", "eng.3": "Q145", "eng.4": "Q145", "sco.1": "Q145",
              "esp.1": "Q29", "esp.2": "Q29", "ger.1": "Q183", "ger.2": "Q183", "ita.1": "Q38", "ita.2": "Q38",
              "fra.1": "Q142", "fra.2": "Q142", "ned.1": "Q55", "ned.2": "Q55", "por.1": "Q45", "por.2": "Q45", "bel.1": "Q31",
              "eng.5": "Q145", "sco.2": "Q145", "gre.1": "Q41", "aut.1": "Q40", "sui.1": "Q39", "den.1": "Q35",
              "swe.1": "Q34", "nor.1": "Q20", "ksa.1": "Q851", "bra.1": "Q155", "bra.2": "Q155", "arg.1": "Q414",
              "usa.1": "Q30", "mex.1": "Q96", "jpn.1": "Q17", "chi.1": "Q298", "aus.1": "Q408",
              "pol.1": "Q36", "cze.1": "Q213", "cro.1": "Q224", "srb.1": "Q403", "rou.1": "Q218", "ukr.1": "Q212"}
# Avrupa kupalarina katilan diger ulkeler
EURO_Q = ["Q41", "Q40", "Q39", "Q213", "Q36", "Q212", "Q35", "Q34", "Q20", "Q224", "Q403", "Q218", "Q219",
          "Q28", "Q229", "Q801", "Q227", "Q232", "Q214", "Q215", "Q33", "Q27", "Q225", "Q217", "Q399", "Q230",
          "Q184", "Q189", "Q211", "Q37", "Q191", "Q222", "Q221", "Q236", "Q1246", "Q32", "Q233"]
EXTRA_NAT = ["Q21", "Q22", "Q25", "Q26", "Q1246", "Q4628", "Q1410", "Q8646", "Q14773", "Q219060", "Q865",
             "Q25279", "Q23635", "Q25228", "Q5785", "Q11703", "Q16641", "Q30971", "Q17012", "Q3769"]
NAT_ALIAS = {"Türkiye": "Turkey", "Czechia": "Czech Republic", "Bosnia-Herzegovina": "Bosnia and Herzegovina",
             "Congo DR": "Democratic Republic of the Congo", "Kyrgyz Republic": "Kyrgyzstan",
             "Chinese Taipei": "Taiwan", "Korea Republic": "South Korea", "Korea DPR": "North Korea",
             "USA": "United States of America", "United States": "United States of America",
             "Cape Verde Islands": "Cape Verde", "Congo": "Republic of the Congo", "China": "People's Republic of China",
             "St. Kitts and Nevis": "Saint Kitts and Nevis", "St. Lucia": "Saint Lucia", "Gambia": "The Gambia",
             "St. Vincent and the Grenadines": "Saint Vincent and the Grenadines", "Ireland": "Republic of Ireland"}
DROP = {"fc", "afc", "cf", "sc", "fk", "sk", "jk", "ac", "as", "cd", "ud", "sd", "rc", "rcd", "club", "de", "the",
        "pfc", "ssc", "us", "sv", "vfl", "vfb", "tsg", "bsc", "calcio", "futbol", "football", "kulubu", "1", "f", "c"}
STRIP_RE = re.compile(r"^(FC|FK|PFC|SK|JK|CF|AFC|SC|ФК|ПФК|АФК|СК)\s+|\s+(FC|FK|SK|JK|CF|AFC|SC|F\.C\.|S\.K\.|A\.Ş\.|ФК)$")


def clean_label(s):
    s = re.sub(r"\s*\(.*?\)\s*$", "", s or "").strip()
    s = s.strip("«»\"“”„'").strip()               # Wikidata'daki tirnakli etiketler («Ла-Лувьер»)
    for _ in range(2):
        s = STRIP_RE.sub("", s).strip()
    if s[:1].islower():                             # "brommapojkarna" -> "Brommapojkarna"
        s = s[:1].upper() + s[1:]
    return s if len(s) <= 34 else ""


# Wikidata etiketi alt takima / akademiye aitse (or. Chelsea -> "Резервисты и Академия ФК «Челси»") kullanilmaz
RESERVE_LAB_RE = re.compile(r"(Резерв|Академ|Молод|дубл|\bU-?\d{2}\b|Reserv|Akademi|Altyap|Gençlik|Kadın|\s(B|II)$)", re.I)
# Turkcede karsiligi olmayan takim adlarinda sehir adlari Turkce yazilir (Spartak Moskova ile Rodina Moscow yan yana durmasin)
TR_CITY = (("Moscow", "Moskova"), ("Warsaw", "Varşova"), ("Belgrade", "Belgrad"), ("Bucharest", "Bükreş"),
           ("Prague", "Prag"), ("Athens", "Atina"), ("Kyiv", "Kiev"), ("Lisbon", "Lizbon"), ("Vienna", "Viyana"),
           ("Copenhagen", "Kopenhag"), ("Munich", "Münih"), ("Cologne", "Köln"), ("Seville", "Sevilla"))


def norm(s, drop=True):
    for a_, b_ in (("ı", "i"), ("İ", "i"), ("ø", "o"), ("ß", "ss"), ("æ", "ae"), ("ł", "l"), ("đ", "d")):
        s = s.replace(a_, b_)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    toks = [t for t in re.split(r"[^a-z0-9]+", s) if t and not (drop and t in DROP)]
    return " ".join(toks)


def wd_query(key, where):
    path = os.path.join(CACHE, "wd", key + ".json")
    c = cache_read(path)
    if c and time.time() - c.get("ts", 0) < 30 * 86400:
        return c["rows"]
    q = ('SELECT ?c ?en ?ru ?tr ?tk (GROUP_CONCAT(DISTINCT ?alt;separator="|") AS ?alts) WHERE { ' + where +
         ' ?c rdfs:label ?en. FILTER(lang(?en)="en")'
         ' OPTIONAL{?c rdfs:label ?ru. FILTER(lang(?ru)="ru")} OPTIONAL{?c rdfs:label ?tr. FILTER(lang(?tr)="tr")}'
         ' OPTIONAL{?c rdfs:label ?tk. FILTER(lang(?tk)="tk")} OPTIONAL{?c skos:altLabel ?alt. FILTER(lang(?alt)="en")}'
         ' FILTER(BOUND(?ru)||BOUND(?tr)||BOUND(?tk)) } GROUP BY ?c ?en ?ru ?tr ?tk')
    time.sleep(1.5)
    d = get(WD_SPARQL + urllib.parse.quote(q), tries=2, ua=WD_UA)
    if d is None:
        return (c or {}).get("rows", [])
    rows = []
    for b_ in d["results"]["bindings"]:
        v = lambda k: (b_.get(k) or {}).get("value", "")
        rows.append({"q": v("c").rsplit("/", 1)[-1], "en": v("en"), "ru": v("ru"), "tr": v("tr"), "tk": v("tk"),
                     "alts": [x for x in v("alts").split("|") if x]})
    cache_write(path, {"ts": time.time(), "rows": rows})
    return rows


def make_index(rows, drop=True):
    idx = {}
    for r in rows:
        score = bool(r["ru"]) + bool(r["tr"]) + bool(r["tk"])
        for nm in [r["en"]] + r["alts"]:
            k = norm(nm, drop)
            if k and (k not in idx or score > idx[k][0]):
                idx[k] = (score, r)
    return idx


# ---- Nesine acik bulteni (iddaa programi: mac sonucu, cifte sans, alt/ust, KG) ----
NES_URLS = ["https://bulten.nesine.com/api/bulten/getprebultenfull",
            "https://cdnbulten.nesine.com/api/bulten/getprebultenfull"]
NES_DC = {1: "1X", 2: "12", 3: "X2"}
# iddaa'nin kendi sitesi: Nesine'ye ulasilamazsa yedek (ayni mac kodlari, ayni oranlar) ve resmi oynanma yuzdeleri
IDD_URL = "https://sportsbookv2.iddaa.com/sportsbook/"
# iddaa takim adi Turkce olan kulupler
NES_ALIAS = {"Red Star Belgrade": "Kızıl Yıldız"}
_YN, _VY, _AU, _TC, _3W = ["Evet", "Hayır"], ["Var", "Yok"], ["Alt", "Üst"], ["Tek", "Çift"], ["1", "X", "2"]
_HLF, _RAU = ["1. Yarı", "Eşit", "2. Yarı"], ["1 ve Alt", "X ve Alt", "2 ve Alt", "1 ve Üst", "X ve Üst", "2 ve Üst"]
_RKG = ["1 ve Var", "1 ve Yok", "X ve Var", "X ve Yok", "2 ve Var", "2 ve Yok"]
# mac sayfasinda gosterilen diger gercek iddaa pazarlari: pazar turu -> secenek adlari (None: ad bultenden gelir)
NES_EXTRA = {86: None, 717: None, 718: None, 36: _3W, 77: ["1X", "12", "X2"], 100: _3W, 4: ["0-1", "2-3", "4-5", "6+"],
             101: _AU, 60: _AU, 603: _AU, 604: _AU, 722: _AU, 723: _AU, 91: _TC, 719: _TC, 7: _RAU, 724: _RAU,
             698: _RKG, 699: _RKG, 700: ["Alt ve Var", "Üst ve Var", "Alt ve Yok", "Üst ve Yok"], 821: _VY,
             866: ["Hayır / Hayır", "Evet / Hayır", "Evet / Evet", "Hayır / Evet"], 6: _HLF, 84: _HLF, 85: _HLF,
             87: ["1", "Gol olmaz", "2"], 11: ["1 (3+)", "1 (2)", "1 (1)", "2 (1)", "2 (2)", "2 (3+)", "X"],
             727: _YN, 728: _YN, 69: _YN, 72: _YN, 861: _YN, 862: _YN, 729: _YN, 730: _YN, 17: _YN, 802: _YN,
             48: _AU, 49: _AU, 822: _AU, 823: _AU, 52: _3W, 53: _3W, 56: ["1", "Olmaz", "2"], 67: ["0-8", "9-11", "12+"],
             68: ["0-4", "5-6", "7+"], 737: _TC, 863: ["1", "2"], 864: ["1", "2"], 658: _AU, 865: _AU, 824: _3W,
             12: None, 3: None, 942: None, 859: None, 797: None, 794: None, 799: None, 890: None, 912: None, 913: None,
             914: None, 915: None, 917: None, 918: None, 830: None, 937: None}
NES_XMAX = 24                          # secenegi cok olan pazarlarda (oyuncu, skor) en dusuk oranli bu kadar secenek


def iddaa_get(path):
    req = urllib.request.Request(IDD_URL + path, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                                                          "Accept": "application/json", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=40) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    return (json.loads(raw.decode("utf-8")) or {}).get("data")


def iddaa_events():
    """iddaa.com futbol programi, Nesine kaydiyla ayni bicimde (oran: internet orani wodd)."""
    out = []
    for e in (iddaa_get("events?st=1&type=0&version=0") or {}).get("events") or []:
        ma = []
        for m in e.get("m") or []:
            if (m.get("st") == 1) != (m.get("t") == 1):      # 2_1 baska bir handikap pazari: mac sonucuyla karismasin
                continue
            ma.append({"ID": m.get("i"), "MST": m.get("st"), "SOV": m.get("sov") or 0, "MS": m.get("s"),
                       "OCA": [{"N": x.get("no"), "ON": x.get("n"), "O": x.get("wodd") or x.get("odd")} for x in m.get("o") or []]})
        out.append({"C": e.get("i"), "HN": e.get("hn"), "AN": e.get("an"), "ESD": (e.get("d") or 0) * 1000, "TYPE": 1, "MA": ma})
    return out


def iddaa_played():
    """Resmi oynanma yuzdeleri: ({mac kodu: kuponlarin yuzde kacinda}, {mac: {pazar no: {secenek: %}}})."""
    try:
        return iddaa_get("played-event-percentage?sportType=1") or {}, iddaa_get("outcome-play-percentages?sportType=1") or {}
    except Exception as ex:
        print("   iddaa oynanma yuzdeleri okunamadi:", ex, flush=True)
        return {}, {}


def out_key(mst, sov, n):
    """Pazar turu + cizgi + secenek no -> sitenin secenek kodu (sonuclandirilabilen pazarlar; digerleri None)."""
    i = n - 1
    if mst == 1:
        return ("1", "X", "2")[i]
    if mst == 92:
        return NES_DC.get(n)
    if mst == 101 and sov in (1.5, 2.5, 3.5):
        return ("U", "O")[i] + str(sov)
    if mst == 89:
        return ("KGV", "KGY")[i]
    if mst == 88:
        return ("IY1", "IYX", "IY2")[i]
    if mst == 60 and sov in (0.5, 1.5):
        return ("IYU", "IYO")[i] + str(sov)
    if mst == 720:
        return ("IYKGV", "IYKGY")[i]
    if mst == 90:
        return "HF" + ("1/1", "1/X", "1/2", "X/1", "X/X", "X/2", "2/1", "2/X", "2/2")[i]
    return None


BIL_URL = "https://www.bilyoner.com/api/v3/mobile/aggregator/gamelist/all/v1?tabType=1&bulletinType=2"


def bilyoner_played():
    """Bilyoner'de secenek bazinda oynanma yuzdeleri: {mac kodu: {secenek: %}} (mac kodlari iddaa ile ortak)."""
    out = {}
    try:
        req = urllib.request.Request(BIL_URL, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                                                       "Accept": "application/json", "Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req, timeout=40) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
        for code, e in ((json.loads(raw.decode("utf-8")) or {}).get("events") or {}).items():
            for g in e.get("marketGroups") or []:
                for x in g.get("odds") or []:
                    if (x.get("mrst") == 1) != (x.get("mrt") == 1) or not x.get("ocn") or not x.get("pr"):
                        continue
                    k = out_key(x.get("mrst"), float(x.get("sov") or 0), x["ocn"])
                    if k:
                        out.setdefault(str(code), {})[k] = x["pr"]
    except Exception as ex:
        print("   Bilyoner oynanma yuzdeleri okunamadi:", ex, flush=True)
    return out


def played_keys(ma, pl, bil):
    """Secenek basina oynanma %: iddaa.com ve Bilyoner ortalamasi (biri yoksa digeri)."""
    idd = {}
    for m in ma or []:
        for n, v in (pl.get(str(m.get("ID"))) or {}).items():
            k = out_key(m.get("MST"), float(m.get("SOV") or 0), int(n)) if v else None
            if k:
                idd[k] = v
    srcs = [x for x in (idd, bil) if x]
    return {k: round(sum(x.get(k, 0) for x in srcs) / len(srcs), 2) for k in {k for x in srcs for k in x}}


def nes_extra(ma, pl):
    """Ana pazarlar disindaki acik pazarlar: [[pazar turu, cizgi, [[secenek, oran, oynanma %], ...]], ...]."""
    out = []
    for m in ma or []:
        mst, sov = m.get("MST"), float(m.get("SOV") or 0)
        if mst not in NES_EXTRA or m.get("MS") != 1:
            continue
        if (mst == 101 and sov in (1.5, 2.5, 3.5)) or (mst == 60 and sov in (0.5, 1.5)):     # ana bolumde var
            continue
        lab, per, rows = NES_EXTRA[mst], pl.get(str(m.get("ID"))) or {}, []
        for x in m.get("OCA") or []:
            o, n = x.get("O"), x.get("N")
            if not isinstance(o, (int, float)) or o <= 1.01 or not n:
                continue
            nm = lab[n - 1] if lab and n <= len(lab) else (x.get("ON") or "").strip()
            if not nm or nm == "-":
                continue
            rows.append([nm, o] + ([per[str(n)]] if (per.get(str(n)) or 0) >= 2 else []))
        if mst in (12, 3, 942, 859):                 # golcu pazarlari: en olasi oyuncu basta
            rows.sort(key=lambda x: x[1])
        if len(rows) > NES_XMAX:
            keep = set(id(x) for x in sorted(rows, key=lambda x: x[1])[:NES_XMAX])
            rows = [x for x in rows if id(x) in keep]
        if rows:
            out.append([mst, sov, rows])
    order = {k: i for i, k in enumerate(NES_EXTRA)}
    return sorted(out, key=lambda x: (order[x[0]], x[1]))



NES_TTL = [20 * 60, 30 * 60]           # onbellek suresi (sn): bulten oranlari, populer kuponlar (hot.py kisaltir)


def nesine_load():
    """Doner: {'fb': [...], 'bb': [...]}; her kayit {'t': epoch sn, 'h', 'a', 'o': {...}}."""
    path = os.path.join(CACHE, "nesine5.json")    # v5: secenek bazinda oynanma yuzdesi (pk); v4: mac skoru oranlari (sk), diger tum pazarlar (x), oynanma yuzdesi (pc)
    c = cache_read(path)
    if c and time.time() - c.get("ts", 0) < NES_TTL[0]:
        return c["v"]
    sg = None
    for url in NES_URLS:
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/126.0 Safari/537.36",
                "Accept": "application/json, text/plain, */*", "Accept-Encoding": "gzip",
                "Referer": "https://www.nesine.com/", "Origin": "https://www.nesine.com"})
            with urllib.request.urlopen(req, timeout=40) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
            sg = json.loads(raw.decode("utf-8")).get("sg") or {}
            if sg.get("EA"):
                break
        except Exception as ex:
            print(f"   Nesine okunamadi ({url.split('/')[2]}): {ex}", flush=True)
    out = {"fb": [], "bb": []}
    if not sg or not sg.get("EA"):
        sg = {"EA": []}
    try:                                             # iddaa.com: Nesine'de olmayan maclar (ya da Nesine kapaliysa hepsi)
        have = {e.get("C") for e in sg["EA"]}
        more = [e for e in iddaa_events() if e["C"] not in have and e["ESD"]]
        if more:
            print(f"   iddaa.com: Nesine'de olmayan {len(more)} futbol maci eklendi", flush=True)
        sg["EA"] = sg["EA"] + more
    except Exception as ex:
        print("   iddaa.com programi okunamadi:", ex, flush=True)
    if not sg["EA"]:
        return out
    pe, po = iddaa_played()
    bl = bilyoner_played()
    ok = lambda v: isinstance(v, (int, float)) and v > 1.01
    for e in sg["EA"]:
        if not e.get("HN") or not e.get("AN") or not e.get("ESD") or e.get("TYPE") not in (1, 2):
            continue
        o, lines = {}, []
        for m in e.get("MA") or []:
            if m.get("MS") != 1:                     # kapali / askida pazar
                continue
            oc = {x.get("N"): x.get("O") for x in m.get("OCA") or []}
            mst, sov = m.get("MST"), float(m.get("SOV") or 0)
            if e["TYPE"] == 1:
                if mst == 1 and all(ok(oc.get(i)) for i in (1, 2, 3)):
                    o["1"], o["X"], o["2"] = oc[1], oc[2], oc[3]
                elif mst == 92:
                    for i, k in NES_DC.items():
                        if ok(oc.get(i)):
                            o[k] = oc[i]
                elif mst == 101 and sov in (1.5, 2.5, 3.5) and ok(oc.get(1)) and ok(oc.get(2)):
                    o[f"U{sov}"], o[f"O{sov}"] = oc[1], oc[2]
                elif mst == 89 and ok(oc.get(1)) and ok(oc.get(2)):
                    o["KGV"], o["KGY"] = oc[1], oc[2]
                elif mst == 88 and all(ok(oc.get(i)) for i in (1, 2, 3)):
                    o["iy"] = [oc[1], oc[2], oc[3]]              # ilk yari sonucu: 1 / X / 2
                elif mst == 60 and sov in (0.5, 1.5) and ok(oc.get(1)) and ok(oc.get(2)):   # ilk yari alt/ust
                    o.setdefault("iyk", {}).update({f"IYU{sov}": oc[1], f"IYO{sov}": oc[2]})
                elif mst == 720 and ok(oc.get(1)) and ok(oc.get(2)):                        # ilk yari KG
                    o.setdefault("iyk", {}).update({"IYKGV": oc[1], "IYKGY": oc[2]})
                elif mst == 90 and all(ok(oc.get(i)) for i in range(1, 10)):
                    o["hf"] = [oc[i] for i in range(1, 10)]      # IY/MS: 1/1 1/X 1/2 X/1 X/X X/2 2/1 2/X 2/2
                elif mst == 86:                                  # mac skoru: "2:1" -> "2-1"
                    o["sk"] = {x["ON"].replace(":", "-"): x["O"] for x in m.get("OCA") or []
                               if re.fullmatch(r"\d:\d", x.get("ON") or "") and ok(x.get("O"))}
            else:
                if mst == 2 and ok(oc.get(1)) and ok(oc.get(2)):
                    o["1"], o["2"] = oc[1], oc[2]
                elif mst == 114 and ok(oc.get(1)) and ok(oc.get(2)):
                    lines.append((0 if m.get("BM") else 1, abs(oc[1] - oc[2]), sov, oc[1], oc[2]))
        if lines:                                    # ana cizgi; yoksa en dengeli cizgi
            _, _, ln_, un, ov = min(lines)
            o["line"], o["U"], o["O"] = ln_, un, ov
        if o:
            out["fb" if e["TYPE"] == 1 else "bb"].append(
                dict({"t": int(e["ESD"] / 1000), "h": fx(e["HN"]), "a": fx(e["AN"]), "o": o, "c": e.get("C")},
                     **({"x": nes_extra(e.get("MA"), po.get(str(e.get("C"))) or {}), "pc": pe.get(str(e.get("C"))),
                         "pk": played_keys(e.get("MA"), po.get(str(e.get("C"))) or {}, bl.get(str(e.get("C"))) or {})}
                        if e["TYPE"] == 1 else {})))
    cache_write(path, {"ts": time.time(), "v": out})
    return out


def name_sim(a, b):
    a, b = norm(a), norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ta, tb = set(a.split()), set(b.split())
    r = difflib.SequenceMatcher(None, a, b).ratio()
    if ta <= tb or tb <= ta:                         # "Phoenix" ~ "Phoenix Suns"
        r = max(r, 0.9 if min(len(a), len(b)) >= 4 else 0.7)
    elif ta & tb and max(len(x) for x in ta & tb) >= 5:
        r = max(r, 0.75)
    return r


def nes_find(evs, dt, hn, an, tol=1800, full=False):
    """Baslama saati ve takim adlari uyan Nesine macinin oranlari (full: tum kayit; yoksa None)."""
    t0 = dt.timestamp()
    best, second = (0, None), 0
    for e in evs:
        gap = abs(e["t"] - t0)
        if gap > tol:
            continue
        sh = max(name_sim(n, e["h"]) for n in hn)
        sa = max(name_sim(n, e["a"]) for n in an)
        sc = min(sh, sa) + 0.25 * max(sh, sa) - (0.1 if gap > 300 else 0)
        if min(sh, sa) < 0.55 and not (max(sh, sa) >= 0.9 and min(sh, sa) >= 0.4):
            continue
        if sc > best[0]:
            second, best = best[0], (sc, e)
        elif sc > second:
            second = sc
    if best[1] is None or best[0] - second < 0.08:
        return None
    return best[1] if full else best[1]["o"]


# ---- ESPN / TheSportsDB'de olmayan ligler (Nesine) ----------------------------------------------
# Nesine bulteninde orani acilan ve sitedeki liglerde bulunmayan her mac, kendi ligiyle bultene eklenir (nesls.py).
# Takimlarin gecmisi istatistik sayfasindan (ajanlar bunu kullanir), sonuc "Canli Sonuclar" listesinden gelir.
# Kayit data/nesx.json'da tutulur: mac bultenden kalktiktan sonra da sonucu yazilabilsin.
NESX = os.path.join(ROOT, "data", "nesx.json")
NESX_MAX = 380                         # bir calismada en fazla bu kadar mac (yakin olanlar once)
NESX_CC = {"Fransa": ("Франция", "Fransiýa"), "İngiltere": ("Англия", "Angliýa"), "Endonezya": ("Индонезия", "Indoneziýa"), "Kenya": ("Кения", "Keniýa"),
           "Uganda": ("Уганда", "Uganda"), "Tayland": ("Таиланд", "Taýland"), "İspanya": ("Испания", "Ispaniýa"), "Ruanda": ("Руанда", "Ruanda"),
           "İtalya": ("Италия", "Italiýa"), "Mısır": ("Египет", "Müsür"), "Almanya": ("Германия", "Germaniýa"), "Türkiye": ("Турция", "Türkiýe"),
           "Vietnam": ("Вьетнам", "Wýetnam"), "Portekiz": ("Португалия", "Portugaliýa"), "Suudi Arabistan": ("Саудовская Аравия", "Saud Arabystany"),
           "Japonya": ("Япония", "Ýaponiýa"), "Fas": ("Марокко", "Marokko"), "Arnavutluk": ("Албания", "Albaniýa"), "Güney Afrika": ("ЮАР", "Günorta Afrika"),
           "Etiyopya": ("Эфиопия", "Efiopiýa"), "Bae": ("ОАЭ", "BAE"), "Cezayir": ("Алжир", "Alžir"), "Gana": ("Гана", "Gana"), "Güney Kıbrıs": ("Кипр", "Kipr"),
           "Hindistan": ("Индия", "Hindistan"), "İskoçya": ("Шотландия", "Şotlandiýa"), "Kuzey İrlanda": ("Северная Ирландия", "Demirgazyk Irlandiýa"),
           "İran": ("Иран", "Eýran"), "Macaristan": ("Венгрия", "Wengriýa"), "Malezya": ("Малайзия", "Malaýziýa"), "Senegal": ("Сенегал", "Senegal"),
           "Azerbaycan": ("Азербайджан", "Azerbaýjan"), "Nijerya": ("Нигерия", "Nigeriýa"), "Tunus": ("Тунис", "Tunis"), "Romanya": ("Румыния", "Rumyniýa"),
           "Umman": ("Оман", "Oman"), "Galler": ("Уэльс", "Uels"), "Zambiya": ("Замбия", "Zambiýa"), "Tanzanya": ("Танзания", "Tanzaniýa"),
           "Kuveyt": ("Кувейт", "Kuweýt"), "Jamaika": ("Ямайка", "Ýamaýka"), "Bahreyn": ("Бахрейн", "Bahreýn"), "Bolivya": ("Боливия", "Boliwiýa"),
           "Kosova": ("Косово", "Kosowo"), "İsviçre": ("Швейцария", "Şweýsariýa"), "Norveç": ("Норвегия", "Norwegiýa"), "Bulgaristan": ("Болгария", "Bolgariýa"),
           "Irak": ("Ирак", "Yrak"), "Polonya": ("Польша", "Polşa"), "Belçika": ("Бельгия", "Belgiýa"), "Lübnan": ("Ливан", "Liwan"), "Katar": ("Катар", "Katar"),
           "Ürdün": ("Иордания", "Iordaniýa"), "Slovakya": ("Словакия", "Slowakiýa"), "Slovenya": ("Словения", "Sloweniýa"), "Bosna Hersek": ("Босния и Герцеговина", "Bosniýa we Gersegowina"),
           "Avusturya": ("Австрия", "Awstriýa"), "Danimarka": ("Дания", "Daniýa"), "Hollanda": ("Нидерланды", "Niderlandlar"), "Malta": ("Мальта", "Malta"),
           "Kuzey Makedonya": ("Северная Македония", "Demirgazyk Makedoniýa"), "Güney Kore": ("Южная Корея", "Günorta Koreýa"), "Özbekistan": ("Узбекистан", "Özbegistan"),
           "Kazakistan": ("Казахстан", "Gazagystan"), "Türkmenistan": ("Туркменистан", "Türkmenistan"), "Gürcistan": ("Грузия", "Gruziýa"), "İrlanda": ("Ирландия", "Irlandiýa"),
           "Kolombiya": ("Колумбия", "Kolumbiýa"), "Ekvador": ("Эквадор", "Ekwador"), "Paraguay": ("Парагвай", "Paragwaý"), "Uruguay": ("Уругвай", "Urugwaý"),
           "Peru": ("Перу", "Peru"), "Venezuela": ("Венесуэла", "Wenesuela"), "Brezilya": ("Бразилия", "Braziliýa"), "Arjantin": ("Аргентина", "Argentina"),
           "Şili": ("Чили", "Çili"), "Meksika": ("Мексика", "Meksika"), "Çin": ("Китай", "Hytaý"), "Avustralya": ("Австралия", "Awstraliýa"), "İsrail": ("Израиль", "Ysraýyl"),
           "İzlanda": ("Исландия", "Islandiýa"), "Finlandiya": ("Финляндия", "Finlýandiýa"), "İsveç": ("Швеция", "Şwesiýa"), "Çekya": ("Чехия", "Çehiýa"),
           "Hırvatistan": ("Хорватия", "Horwatiýa"), "Sırbistan": ("Сербия", "Serbiýa"), "Ukrayna": ("Украина", "Ukraina"), "Yunanistan": ("Греция", "Gresiýa")}
NESX_REST = [(r"Süper Kupa", "Суперкубок", "Superkubok"), (r"Premier Lig", "Премьер-лига", "Premýer-liga"), (r"Süper Lig", "Суперлига", "Superliga"),
             (r"Pro Lig", "Про-лига", "Pro-liga"), (r"(\d)\. ?Lig", r"\1-я лига", r"\1-nji liga"), (r"Ulusal Lig", "Национальная лига", "Milli liga"),
             (r"Lig Kupası", "Кубок лиги", "Liga kubogy"), (r"Kral Kupası", "Королевский кубок", "Korol kubogy"), (r"Kupası", "Кубок", "Kubogy"),
             (r"Arap Körfez Lig", "Лига Арабского залива", "Arap aýlagy ligasy"), (r"Azadegan Lig", "Лига Азадеган", "Azadegan ligasy"),
             (r"V-Lig", "V-лига", "V-liga"), (r"Lig", "Чемпионат", "Çempionat")]
# sitede zaten baska kaynaktan gelen ligler (ESPN cevap vermezse Nesine'den ikinci kez eklenmesin)
NESX_OURS = set("""Türkiye Süper Ligi|Türkiye 1. Lig|Türkiye Nesine 2. Lig, Beyaz Grup|Türkiye Nesine 2. Lig, Kırmızı Grup|Rusya Premier Lig|Rusya 1. Lig|İngiltere Premier Lig
|İngiltere Championship|İngiltere 1. Lig|İngiltere 2. Lig|İngiltere Ulusal Lig|İspanya La Liga|İspanya 2. Lig|Almanya Bundesliga|Almanya Bundesliga 2|İtalya Serie A|İtalya Serie B
|Fransa Ligue 1|Fransa Ligue 2|Hollanda Eredivisie|Hollanda 1. Lig|Hollanda 2. Etap|Portekiz Premier Lig|Portekiz 2. Lig|Belçika Pro Lig|İskoçya Premiership|İskoçya Championship
|Yunanistan Süper Lig|Avusturya Bundesliga|İsviçre Süper Lig|Danimarka Süper Lig|İsveç Allsvenskan|Norveç Eliteserien|Suudi Arabistan Pro Lig|Avustralya A-Ligi|Japonya J Ligi
|Polonya Ekstraklasa|Çekya 1. Lig|Hırvatistan 1. Hnl|Romanya 1. Lig|Ukrayna Premier Ligi|Sırbistan Süper Lig|Uefa Şampiyonlar Ligi|Uefa Avrupa Ligi|Uefa Konferans Ligi""".replace("\n", "").split("|"))
NESX_EU = set("ENG SCO WAL NRE IE FR ES IT DE PT NL BE CH AT DK NO SE FI IS PL CZ SK SI HR RS BA ME MK AL GR BG RO HU UA BY MD TR AZ GE AM IL MT LU EE LV LT AD ECL".split())


def nesx_name(tr):
    """Lig adini uc dilde verir: "Cezayir 1. Lig" -> "Алжир: 1-я лига" / "Alžir: 1-nji liga"."""
    tr = re.sub(r"\s+", " ", tr).strip()
    tr = re.sub(r"(\d)\.(?=\S)", r"\1. ", tr)
    for c in sorted(NESX_CC, key=len, reverse=True):
        if tr.startswith(c + " "):
            rest = tr[len(c):].strip(" -")
            for pat, ru, tk in NESX_REST:
                if re.fullmatch(pat + r"i?", rest):
                    return {"tr": tr, "ru": f"{NESX_CC[c][0]}: {re.sub(pat + 'i?', ru, rest)}", "tk": f"{NESX_CC[c][1]}: {re.sub(pat + 'i?', tk, rest)}"}
            return {"tr": tr, "ru": f"{NESX_CC[c][0]}: {rest}", "tk": f"{NESX_CC[c][1]}: {rest}"}
    return {"tr": tr, "ru": tr, "tk": tr}


def nesx_league(lid, name, cc=""):
    if lid not in LGMAP:
        n = nesx_name(name)
        LGMAP[lid] = dict(L(lid, n["tr"], n["ru"], n["tk"], "tr" if name.startswith("Türkiye ") else "ot" if cc in NESX_EU else "wd", cup=bool(re.search(r"Kupa|Playoff|Şamp|Trophy", name)),
                            tier=2, tsdb="nes", table=False, b=(cc if 1 < len(cc) < 4 else "INT")), x=1)
        LEAGUES.append(LGMAP[lid])
    return lid


def nesx_events(allev, nes_fb):
    """Doner: (bulten + biten maclar, gecmis maclar)."""
    st = cache_read(NESX) or {}
    ev, cov = st.get("ev") or {}, set(st.get("cov") or []) | NESX_OURS
    days, day_err = {}, []

    def day(d):
        if d not in days:
            path = os.path.join(CACHE, "nesday", d + ".json")
            c = cache_read(path)
            if c and time.time() - c["ts"] < (10 * 60 if d >= nesls.tr_day(NOW - timedelta(days=1)) else 6 * 3600):
                days[d] = c["v"]
            else:
                try:
                    days[d] = nesls.day(d)
                    cache_write(path, {"ts": time.time(), "v": days[d]})
                except Exception as ex:
                    day_err.append(str(ex)[:80])
                    days[d] = (c or {}).get("v") or []
        return days[d]

    # 0) kuponda olup kaydi kaybolmus maclar geri eklenir (sonucu aransin)
    mo_ = cache_read(MOLLA) or {}
    for c in list((mo_.get("coupons") or {}).values()) + [e for es in (mo_.get("arch") or {}).values() for e in es]:
        for x in coupon_picks(c):
            if x["id"][:1] == "N" and x["id"] not in ev and x.get("ok") is None and x.get("h") and NOW - timedelta(days=9) < pdate(x["d"]) < NOW:
                r = next((r for r in day(nesls.tr_day(pdate(x["d"]))) if r["c"] == x["id"][1:]), None)
                if r:
                    ev[x["id"]] = {"id": x["id"], "c": x["id"][1:], "lg": x["lg"], "ln": r["lg"], "cc": r["cc"], "d": x["d"], "state": "pre",
                                   "status": "STATUS_SCHEDULED", "slug": "", "h": {"id": x["h"], "n": x["hn"], "s": x["hn"], "l": ""},
                                   "a": {"id": x["a"], "n": x["an"], "s": x["an"], "l": ""}, "hs": 0, "as": 0, "v": ""}
    # 1) sonuclar: baslayan ve sonucu olmayan kayitlar
    n_res = 0
    for e in ev.values():
        dt = pdate(e["d"])
        if e["status"] in FINAL or not NOW - timedelta(days=9) < dt < NOW - timedelta(minutes=95):
            continue
        r = next((x for x in day(nesls.tr_day(dt)) if x["c"] == e["c"]), None)
        if r and r["s"] == 15:
            e["state"], e["status"] = "post", "STATUS_POSTPONED"
        elif r and r["s"] in nesls.DONE and r["ft"] and isinstance(r["ft"][0], int):
            e["hs"], e["as"], e["state"], e["status"] = r["ft"][0], r["ft"][1], "post", nesls.DONE[r["s"]]
            h = r["ht"]
            if h and h[0] is not None and h[0] <= e["hs"] and h[1] <= e["as"]:
                e["h1"], e["h2"] = h, [e["hs"] - h[0], e["as"] - h[1]]
            n_res += 1
    # 2) sitedeki liglerin Nesine adlari: bu liglerdeki eslesmeyen maclar yeniden eklenmesin
    t1 = NOW + timedelta(days=DAYS_AHEAD)
    near = [e for e in nes_fb if NOW + timedelta(minutes=5) < datetime.fromtimestamp(e["t"], timezone.utc) < t1 and e.get("c")]
    ours = defaultdict(list)
    for e in allev:
        if NOW - timedelta(hours=1) < e["dt"] < t1 + timedelta(days=1):
            ours[int(e["dt"].timestamp()) // 86400].append(e)
    new, cnt = [], defaultdict(lambda: [0, 0])       # cnt: {lig: [sitede olan, olmayan]}
    for e in near:
        dt = datetime.fromtimestamp(e["t"], timezone.utc)
        inf = next((x for x in day(nesls.tr_day(dt)) if x["c"] == str(e["c"])), None)
        if not inf or not inf["lg"] or not inf["h"] or not inf["a"]:
            continue
        cand = [x for k in (-1, 0, 1) for x in ours.get(e["t"] // 86400 + k, []) if abs(x["dt"].timestamp() - e["t"]) < 5400]
        sims = [(max(name_sim(x["h"]["n"], e["h"]), name_sim(x["h"]["s"], e["h"])), max(name_sim(x["a"]["n"], e["a"]), name_sim(x["a"]["s"], e["a"]))) for x in cand]
        ln_ = re.sub(r"\s+", " ", inf["lg"])
        if any(min(s) >= 0.55 for s in sims):
            cnt[ln_][0] += 1
            continue
        if any(max(s) >= 0.8 for s in sims) or nesls.SKIP.search(" ".join((inf["lg"], inf["h"], inf["a"], e["h"], e["a"]))):
            continue
        cnt[ln_][1] += 1
        if not all(k in e["o"] for k in ("1", "X", "2")) or "O2.5" not in e["o"] and sum(k in e["o"] for k in AG_KEYS) < 8:    # sig pazar: olasilik guvenilmez
            continue
        new.append((e, dt, inf))
    for ln_, (a_, b_) in cnt.items():                # tek bir rastlantisal ad benzerligi butun ligi gizlemesin
        if ln_ not in NESX_OURS:
            (cov.add if a_ > b_ else cov.discard)(ln_)
    new = sorted((x for x in new if re.sub(r"\s+", " ", x[2]["lg"]) not in cov), key=lambda x: x[1])[:NESX_MAX]

    def info(code):
        path = os.path.join(CACHE, "nesh", f"{code}.json")
        c = cache_read(path)
        if c and time.time() - c["ts"] < 20 * 3600:
            return code, c
        try:
            tm, hist = nesls.history(code)
            c = {"ts": time.time(), "lt": (c or {}).get("lt") or nesls.header(code), "tm": tm, "hist": hist}
            cache_write(path, c)
        except Exception as ex:
            day_err.append(str(ex)[:80])
        return code, c

    got = dict(pmap(info, [str(e["c"]) for e, _, _ in new], "nesine-lig", threads=4))
    keep, hist, bad = set(), {}, 0
    own = {e["c"] for e in ev.values()}
    for e, dt, inf in new:
        c = got.get(str(e["c"]))
        if not c or not c.get("tm") or not c.get("lt"):
            bad += 1
            continue
        lid = nesx_league("n" + c["lt"], inf["lg"], inf["cc"])
        mid = "N" + str(e["c"])
        ev[mid] = {"id": mid, "c": str(e["c"]), "lg": lid, "ln": inf["lg"], "cc": inf["cc"], "d": dt.strftime("%Y-%m-%dT%H:%MZ"), "state": "pre",
                   "status": "STATUS_SCHEDULED", "slug": "", "h": dict(c["tm"]["h"], n=fx(c["tm"]["h"]["n"])), "a": dict(c["tm"]["a"], n=fx(c["tm"]["a"]["n"])),
                   "hs": 0, "as": 0, "v": ""}
        keep.add(mid)
        for g in c["hist"]:
            if g["d"] >= HISTORY_START and g["c"] not in own and not (g["d"][:10] >= nesls.tr_day(NOW)):
                hist[g["mid"]] = g
    out = []
    for k in list(ev):
        e = ev[k]
        dt = pdate(e["d"])
        if dt < NOW - timedelta(days=20):
            del ev[k]
            continue
        nesx_league(e["lg"], e.get("ln") or "?", e.get("cc") or "")
        if dt > NOW and k not in keep and near:      # su an bultende yok (orani kapandi / basliyor / ertelendi): gosterilmez,
            continue                                 # ama kaydi durur; silinirse sonucu hic aranmiyordu
        out.append(dict(e))
    past = []
    for g in hist.values():
        lid = nesx_league("n" + g["lt"], g["ln"])
        x = {"id": "H" + g["mid"], "lg": lid, "d": g["d"], "state": "post", "status": "STATUS_FULL_TIME", "slug": "",
             "h": g["h"], "a": g["a"], "hs": g["ft"][0], "as": g["ft"][1], "v": ""}
        if g["ht"]:
            x["h1"], x["h2"] = g["ht"], [g["ft"][0] - g["ht"][0], g["ft"][1] - g["ht"][1]]
        past.append(x)
    cache_write(NESX, {"cov": sorted(cov), "ev": ev})
    print(f"   Nesine ligleri: {len(keep)} yeni bulten maci, {len({ev[k]['lg'] for k in keep if k in ev})} lig, {len(past)} gecmis mac, "
          f"{n_res} yeni sonuc" + (f", {bad} macin gecmisi yok" if bad else "") + (f" [{day_err[0]}]" if day_err else ""), flush=True)
    return out, past


# ---- Alt liglerin baslama saatleri ----
TIMES = os.path.join(CACHE, "times.json")     # {mac: [kaynaktaki saat, dogru saat]}


def fix_times(allev):
    """TheSportsDB ertelenen / kaydirilan maclarin saatini bazen guncellemez; saat Nesine bulteninden duzeltilir.
    Nesine baslayan maci bultenden cikardigi icin bulunan saat saklanir (kaynak saati degismedikce gecerli)."""
    sv = {k: v for k, v in (cache_read(TIMES) or {}).items() if pdate(v[1]) > NOW - timedelta(days=30)}
    fb = nesine_load()["fb"]
    nm = lambda t: [x for x in (t["n"], t["s"], NES_ALIAS.get(t["n"])) if x]
    for e in allev:
        if e["id"][:1] != "T":
            continue
        if e["status"] not in FINAL and NOW - timedelta(hours=6) <= e["dt"] <= NOW + timedelta(days=DAYS_AHEAD):
            h, a = nm(e["h"]), nm(e["a"])
            if nes_find(fb, e["dt"], h, a, full=True):
                sv.pop(e["id"], None)
            else:
                x = nes_find(fb, e["dt"], h, a, tol=12 * 3600, full=True)
                if x and min(max(name_sim(n, x["h"]) for n in h), max(name_sim(n, x["a"]) for n in a)) >= 0.7:
                    sv[e["id"]] = [e["d"], datetime.fromtimestamp(x["t"], timezone.utc).strftime("%Y-%m-%dT%H:%MZ")]
        v = sv.get(e["id"])
        if v and v[0] == e["d"]:
            print(f"   Saat duzeltildi: {e['h']['n']} - {e['a']['n']} {v[0]} -> {v[1]}", flush=True)
            e["d"], e["dt"] = v[1], pdate(v[1])
    cache_write(TIMES, sv)


# ---- Alt liglerin ilk yari skorlari ----
# TheSportsDB ilk yari skoru vermez (bazen mac sonu durumunu da islemez); bu yuzden o liglerin ilk yari ve IY/MS
# secimleri sonuclanamiyordu. Eksikler iki acik kaynaktan tamamlanir: iddaa.com sonuc servisi (Super Lig, TFF 1. Lig)
# ve Nesine istatistigindeki "son maclar" (bultende sonraki maci acilan takimlar). Bulunan skorlar onbellekte saklanir.
IDD_RES = "https://statisticsv2.iddaa.com/broadage/getEventListCache?SportId=1&SearchDate="
NS_LAST = "https://apistats.nesine.com/api/v3/HeadToHead/{}/LastMatches"
HALF_OK = {"tur.2"}                    # TheSportsDB ligi ama ilk yari skoru ertesi gun kesin gelir
HALVES = os.path.join(CACHE, "halves.json")
# Kaynakta takilip kalan maclar, elle dogrulandi: [ev, dep, ilk yari ev, ilk yari dep]
FIX_RES = {"T2504035": [0, 1, 0, 0]}   # Livyi Bereh - Dinamo Kiev: TheSportsDB "2H 0-1"de kaldi (Dinamo 1-0 kazandi)
TR_MON = {"Ocak": 1, "Şubat": 2, "Mart": 3, "Nisan": 4, "Mayıs": 5, "Haziran": 6, "Temmuz": 7, "Ağustos": 8,
          "Eylül": 9, "Ekim": 10, "Kasım": 11, "Aralık": 12}


def no_half(lid):
    """Bu ligde ilk yari skoru guvenilir bicimde gelmez: ilk yari / IY-MS secimi kupona girmez."""
    return bool((LGMAP.get(lid) or {}).get("tsdb")) and lid not in HALF_OK and lid[:1] != "n"


def half_json(url, ref):
    req = urllib.request.Request(url, headers={"User-Agent": FM_UA, "Accept": "application/json",
                                               "Accept-Encoding": "gzip", "Referer": ref})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    return (json.loads(raw.decode("utf-8")) or {}).get("d" if "nesine" in url else "data") or {}


def half_apply(e, v):
    """v: [ev, dep, ilk yari ev, ilk yari dep]. Mac sonu skoru bilinen macta yalnizca tutuyorsa yazilir."""
    if e["status"] in FINAL and [e["hs"], e["as"]] != v[:2]:
        return False
    e["hs"], e["as"], e["h1"], e["h2"] = v[0], v[1], v[2:], [v[0] - v[2], v[1] - v[3]]
    e["state"], e["status"] = "post", "STATUS_FULL_TIME"
    return True


def fill_halves(allev, codes, names):
    """Son 10 gunun ilk yari skoru (ya da mac sonucu) eksik alt lig maclarini tamamlar. Doner: yeni biten maclar."""
    miss = [e for e in allev if e["id"][:1] == "T" and not e.get("h1")
            and NOW - timedelta(days=10) <= e["dt"] <= NOW - timedelta(hours=2, minutes=30)]
    if not miss:
        return []
    ist = lambda t: (t + timedelta(hours=3)).strftime("%Y-%m-%d")
    pool = []                                        # (Turkiye gunu, ev, dep, [hs, as, h1h, h1a])
    for day in sorted({ist(e["dt"]) for e in miss}):
        try:
            for r in nesls.day(day):
                v = (r["ft"] or []) + (r["ht"] or [])
                if r["s"] == 5 and len(v) == 4 and all(isinstance(x, int) for x in v):
                    pool.append((day, fx(r["h"]), fx(r["a"]), v))
        except Exception as ex:
            print(f"   Nesine sonuclari ({day}) okunamadi: {ex}", flush=True)
    tids = {e[s_]["id"] for e in miss if e["lg"] not in HALF_OK for s_ in ("h", "a")}
    nxt = [codes[e["id"]] for e in allev if e["id"] in codes and (e["h"]["id"] in tids or e["a"]["id"] in tids)][:40]

    def last(code):
        out = []
        try:
            d = half_json(NS_LAST.format(code), "https://istatistik.nesine.com/")
        except Exception:
            return out
        for g in d.get("ML") or []:
            for tt in g.get("TT") or []:
                for tm in tt.get("TMS") or []:
                    for m in tm.get("ML") or []:
                        sc = {x.get("TY"): x for x in m.get("SC") or []}
                        x = re.match(r"(\d+) (\w+) (\d{4})", m.get("POFMD") or "")
                        if not x or x.group(2) not in TR_MON or 1 not in sc or 2 not in sc:
                            continue
                        v = [sc[2].get("HTS"), sc[2].get("ATS"), sc[1].get("HTS"), sc[1].get("ATS")]
                        if all(isinstance(i, int) for i in v):
                            out.append((f"{x.group(3)}-{TR_MON[x.group(2)]:02d}-{int(x.group(1)):02d}",
                                        fx(m["HT"]["N"]), fx(m["AT"]["N"]), v))
        return out

    for rows in pmap(last, nxt, "ilk yari skorlari", threads=4):
        pool += rows
    found, fresh = cache_read(HALVES) or {}, []
    n = 0
    for e in miss:
        best = None
        for day, h, a, v in pool:
            if day != ist(e["dt"]) or v[2] > v[0] or v[3] > v[1]:
                continue
            q = min(max(name_sim(x, h) for x in names(e["h"])), max(name_sim(x, a) for x in names(e["a"])))
            if q >= 0.55 and (best is None or q > best[0]):
                best = (q, v)
        was = e["status"] in FINAL
        if best and half_apply(e, best[1]):
            found[e["id"]] = best[1]
            n += 1
            if not was:
                fresh.append(e)
    cache_write(HALVES, found)
    print(f"   Ilk yari skoru eksik {len(miss)} alt lig macindan {n} tanesi tamamlandi", flush=True)
    return fresh


def country_rows():
    return wd_query(
        "countries", "{ ?c wdt:P31 wd:Q3624078 } UNION { ?c wdt:P31 wd:Q6256 } UNION { VALUES ?c { "
        + " ".join("wd:" + q for q in EXTRA_NAT) + " } }")


# Wikidata'da "cok sporlu kulup" gibi farkli kayitli ya da hic bulunamayan kulupler
NAME_FIX = {
    "Celtic": {"tr": "Celtic", "ru": "Селтик", "tk": "Celtic"},          # Wikidata "Stalybridge Celtic" ile karistiriyordu
    "Barcelona": {"tr": "Barcelona", "ru": "Барселона", "tk": "Barselona"},
    "Gaziantep FK": {"tr": "Gaziantep FK", "ru": "Газиантеп", "tk": "Gaziantep"},
    "Amed SFK": {"tr": "Amedspor", "ru": "Амедспор", "tk": "Amedspor"},
    "Erzurum BB": {"tr": "Erzurumspor FK", "ru": "Эрзурумспор", "tk": "Erzurumspor"},
    "AEK Athens": {"tr": "AEK", "ru": "АЕК Афины", "tk": "AEK Afiny"},
    "OFI Crete": {"tr": "OFI", "ru": "ОФИ", "tk": "OFI"},
    "Torreense": {"tr": "Torreense", "ru": "Торреенсе", "tk": "Torreense"},
    "Hapoel Be'er": {"tr": "Hapoel Beer Şeva", "ru": "Хапоэль Беэр-Шева", "tk": "Hapoel Beer-Şewa"},
    "Olympiacos": {"tr": "Olympiakos", "ru": "Олимпиакос", "tk": "Olimpiakos"},
    "RB Salzburg": {"tr": "Red Bull Salzburg", "ru": "Ред Булл Зальцбург", "tk": "Red Bull Zalsburg"},
    "Ferencvaros": {"tr": "Ferencváros", "ru": "Ференцварош", "tk": "Ferenswaroş"},
    "Osasuna": {"tr": "Osasuna", "ru": "Осасуна", "tk": "Osasuna"},
    # Wikidata'da baska bir kulupla (ya da alt takimla) eslesen veya okunmasi zor etiketi olanlar
    "Paris FC": {"tr": "Paris FC", "ru": "Пари Франс", "tk": "Pari FK"},
    "Lyon": {"tr": "Lyon", "ru": "Лион", "tk": "Lion"},
    "Dynamo Makhachkala": {"tr": "Dinamo Mahaçkale", "ru": "Динамо Махачкала", "tk": "Dinamo Mahaçkala"},
    "IF Brommapojkarna": {"tr": "Brommapojkarna", "ru": "Броммапойкарна", "tk": "Brommapoýkarna"},
    "Al Taawoun": {"tr": "Al Taawoun", "ru": "Аль-Таавун", "tk": "Al-Taawun"},
    "Neom SC": {"tr": "Neom", "ru": "Неом", "tk": "Neom"},
    "Ural Yekaterinburg": {"tr": "Ural Yekaterinburg", "ru": "Урал", "tk": "Ural Ýekaterinburg"},
    "Iberia 1999": {"tr": "Iberia 1999", "ru": "Иберия 1999", "tk": "Iberiýa 1999"},
    "Grêmio": {"tr": "Grêmio", "ru": "Гремио", "tk": "Gremio"},
    "Pisa": {"tr": "Pisa", "ru": "Пиза", "tk": "Piza"},
    "Chelsea": {"tr": "Chelsea", "ru": "Челси", "tk": "Çelsi"},
    "Albacete": {"tr": "Albacete", "ru": "Альбасете", "tk": "Albasete"},
    "IMT Novi Beograd": {"tr": "IMT Novi Beograd", "ru": "ИМТ Нови Београд", "tk": "IMT Nowi Beograd"},
    "Red Star Belgrade": {"tr": "Kızılyıldız", "ru": "Црвена звезда", "tk": "Crwena Zwezda"},
    "LAFC": {"tr": "Los Angeles FC", "ru": "Лос-Анджелес", "tk": "Los-Anjeles FK"},
    "Rodina Moscow": {"tr": "Rodina Moskova", "ru": "Родина", "tk": "Rodina Moskwa"},
    "Veles Moscow": {"tr": "Veles Moskova", "ru": "Велес", "tk": "Weles Moskwa"},
    "Legia Warsaw": {"tr": "Legia Varşova", "ru": "Легия", "tk": "Legiýa Warşawa"},
    "AS Monaco": {"tr": "Monaco", "ru": "Монако", "tk": "Monako"},
}
RESERVE_RE = re.compile(r"(\s(B|C|II|III)$|U-?\d{2}\b|Reserve|Juvenil|Youth|Women|Atlètic|Fortuna)", re.I)


def localize(teams, nat_ids, team_country):
    need = sorted({q for q in team_country.values()} | set(EURO_Q))
    by_c, glob = {}, {}
    for q in need:
        rows = wd_query("clubs_" + q, f"?c wdt:P31 wd:Q476028; wdt:P17 wd:{q}.")
        by_c[q] = make_index(rows)
        for k, v in by_c[q].items():
            if k not in glob or v[0] > glob[k][0]:
                glob[k] = v
    cidx = make_index(country_rows(), drop=False)
    hit = 0
    for tid, t in teams.items():
        rec = None
        if tid in nat_ids:
            rec = cidx.get(norm(NAT_ALIAS.get(t["n"], t["n"]), False))
        else:
            k = norm(t["n"])
            q = team_country.get(tid)
            rec = (by_c.get(q, {}).get(k) if q else None) or glob.get(k)
            if rec is None and q and len(k) >= 4:
                ks = set(k.split())
                cands = {v[1]["q"]: v for kk, v in by_c[q].items()
                         if ks <= set(kk.split()) or (len(kk) >= 5 and set(kk.split()) <= ks)}
                if len(cands) == 1:
                    rec = next(iter(cands.values()))
        if rec and not tid in nat_ids and RESERVE_RE.search(rec[1]["en"]) and not RESERVE_RE.search(t["n"]):
            rec = None                      # alt takim (B, C, U19...) ana takimla eslesmesin
        fix = NAME_FIX.get(t["n"])
        if fix:
            t.update(fix)
            hit += 1
            continue
        if rec:
            hit += 1
            for lg in ("ru", "tr", "tk"):
                lab = clean_label(rec[1][lg])
                if lab and RESERVE_LAB_RE.search(lab) and not RESERVE_RE.search(t["n"]):
                    lab = ""                # alt takim / akademi etiketi ana takima yazilmaz
                if lab:
                    t[lg] = lab
        if not t.get("tr") and tid not in nat_ids:
            tr_ = t["n"]
            for a_, b_ in TR_CITY:
                tr_ = re.sub(r"\b" + a_ + r"\b", b_, tr_)
            if tr_ != t["n"]:
                t["tr"] = tr_
    print(f"   {hit}/{len(teams)} takim adi eslesti", flush=True)


# ---- MollaMyrat'in kuponu (gunluk kupon + haftalik takip) ------------------
MOLLA = os.path.join(ROOT, "data", "molla.json")
MOLLA_DAYS = 2                 # kupon kac gunu kapsar / kac gunde bir yenilenir
TIP_KEYS = ["1", "X", "2", "1X", "X2", "O2.5", "U2.5", "KGV", "KGY"]
MOLLA_HI = 20.0                # surpriz kuponun en dusuk toplam orani
MOLLA_BIG = 35.0               # yuksek oran kuponunun en dusuk toplam orani
IDEAL_DIAG = {}                # son denemede 5/5 onayli secim sayisi (kurulamazsa molla.json'a yazilir)
MOLLA_IDEAL = 20.0             # ideal kuponun en dusuk toplam orani (yalnizca 5/5 onayli secimler)
IDEAL_MAX = 12                 # ideal kupondaki en fazla mac
IDEAL_FAM = 8                  # ideal kuponda ayni pazardan (alt/ust, MS, KG) en fazla mac
IDEAL_HOURS = 72               # ideal kupon icin bakilan sure (5/5 onayli secim az oldugundan biraz genis)
MOLLA_CV = 7                   # kupon kurallari surumu (degisince yeni donem hemen acilir); 4: alti baslikli duzen
MOLLA_SYS = (3, 5)             # sistem kuponu: 5 macin en az 3'u (3'lu kolonlar)


def wins(k, hs, as_):
    tot = hs + as_
    if k == "1":
        return hs > as_
    if k == "X":
        return hs == as_
    if k == "2":
        return hs < as_
    if k == "1X":
        return hs >= as_
    if k == "12":
        return hs != as_
    if k == "X2":
        return hs <= as_
    if k == "KGV":
        return hs > 0 and as_ > 0
    if k == "KGY":
        return not (hs > 0 and as_ > 0)
    n = float(k[1:])
    return tot > n if k[0] == "O" else tot < n


# ---- Tutarli karar zinciri ----------------------------------------------------
# Bir mac icin gosterilen her sey (sonuc olasiliklari, tahmini skor, ilk yari skoru, Analiz365 tahmini,
# kupon secimleri) AYNI olasilik dagilimindan ve su sirayla turetilir:
#   1) en olasi sonuc (1 / X / 2)     2) o sonuc icindeki en olasi skor
#   3) bu skora ulasilabilen en olasi ilk yari skoru     4) bu skorla celismeyen secimler
OUTC = ("1", "X", "2")


def _oc(i, j):
    return 0 if i > j else 1 if i == j else 2


def full_matrix(lh, la, n=8):
    ph, pa = pois(lh), pois(la)
    mat = [[ph[i] * pa[j] * (_dc_tau(i, j, lh, la) if i < 2 and j < 2 else 1) for j in range(n + 1)] for i in range(n + 1)]
    t_ = sum(map(sum, mat))
    return [[v / t_ for v in r] for r in mat]


# Yayinlanmis kupon secimleri taahhuttur: kupon surdukce o macin tahmini skoru bu secimlerle celismez.
# PINS[mac] = skorun saglamasi gereken kosullar; PIN_HT[mac] = IY/MS kuponundaki ilk yari sonucu;
# PINS_AG[(mac, analizci)] = analizcinin kendi kuponundaki secimler.
PINS, PIN_HT, PINS_AG = defaultdict(list), {}, defaultdict(list)


def pin_fns(items):
    out = []
    for kind, v in items:
        if kind == "k" and v[:2] in ("IY", "2Y", "HF"):      # devre secimi mac sonu skorunu baglamaz (IY/MS'nin sonu haric)
            if v[:2] == "HF":
                out.append(lambda i, j, v=v: OUTC[_oc(i, j)] == v[4])
        elif kind == "k":
            out.append(lambda i, j, v=v: wins(v, i, j))
        elif kind == "s":
            out.append(lambda i, j, v=v: [i, j] == list(v))
        elif kind == "ft":
            out.append(lambda i, j, v=v: OUTC[_oc(i, j)] == v)
    return out


def load_pins():
    """Guncel donemin ortak kuponlari, skor ve IY/MS kuponu, yedek kupon ve analizci kuponlarindaki secimler."""
    PINS.clear()
    PIN_HT.clear()
    PINS_AG.clear()
    st_ = cache_read(MOLLA) or {}
    cks = sorted(st_.get("coupons") or {})
    later = NOW - timedelta(minutes=5)
    alive = lambda x: pdate(x["d"]) > later
    if cks:
        c = st_["coupons"][cks[-1]]
        for x in list(c.get("picks") or []) + (c.get("hi") or {}).get("picks", []) + ((c.get("sys") or {}).get("picks", []) + \
                (c.get("big") or {}).get("picks", []) if c.get("cv", 0) < 5 else []):   # %30'luk secim skoru degistirmesin
            if alive(x):
                PINS[x["id"]].append(("k", x["k"]))
                if x["k"] in ("IY1", "IYX", "IY2"):
                    PIN_HT[x["id"]] = x["k"][2]
        for t_ in ("ideal", "t10", "g", "ou", "iyk", "bo1", "bo2", "bo3", "bo4"):       # tahmini skor, yayinlanmis kupon secimiyle celismesin
            for x in (c.get(t_) or {}).get("picks", []):
                if alive(x) and x["k"] in AG_KEYS:
                    PINS[x["id"]].append(("k", x["k"]))
                elif alive(x) and x["k"] in ("IY1", "IYX", "IY2"):
                    PIN_HT[x["id"]] = x["k"][2]
        for x in (c.get("sk") or {}).get("picks", []):
            if alive(x) and x.get("sc"):
                PINS[x["id"]].append(("s", x["sc"]))
        for x in (c.get("hf") or {}).get("picks", []) + (c.get("hfs") or {}).get("picks", []):
            if alive(x) and x["k"].startswith("HF"):
                PINS[x["id"]].append(("ft", x["k"][4]))
                PIN_HT[x["id"]] = x["k"][2]
        for a_, own in (c.get("ac") or {}).items():
            for x in own.get("main", []) + own.get("hi", []) + (own.get("sys") or {}).get("picks", []) + own.get("big", []):
                if alive(x):
                    PINS_AG[(x["id"], a_)].append(x["k"])
    for x in (st_.get("next") or {}).get("picks", []):
        if alive(x):
            PINS[x["id"]].append(("k", x["k"]))
    print(f"   Taahhut: {len(PINS)} macta kupon secimi, {len(PINS_AG)} analizci secimi", flush=True)


def consistent_score(mat, lim=6, pr=None, fns=()):
    """En olasi sonuc icindeki en olasi skor. Doner: ([ev, dep], skor olasiligi, [p1, px, p2]).
    pr verilirse sonuc o olasiliklara gore secilir (heyetin ortak olasiliklari).
    fns: skorun saglamasi gereken kosullar (yayinlanmis kupon secimleri). Once 'en olasi sonuc + kosullar',
    olmazsa 'kosullar', o da olmazsa yalnizca en olasi sonuc."""
    n = min(len(mat), lim)
    if pr is None:
        pr = [0.0, 0.0, 0.0]
        for i in range(len(mat)):
            for j in range(len(mat)):
                pr[_oc(i, j)] += mat[i][j]
    o = max(range(3), key=lambda x: pr[x])
    allc = [(i, j) for i in range(n) for j in range(n)]
    ok = lambda t_: all(f(*t_) for f in fns)
    for cand in ([t_ for t_ in allc if _oc(*t_) == o and ok(t_)], [t_ for t_ in allc if ok(t_)],
                 [t_ for t_ in allc if _oc(*t_) == o]):
        if cand:
            i, j = max(cand, key=lambda t_: mat[t_[0]][t_[1]])
            return [i, j], mat[i][j], pr


def consistent_ht(lh, la, sc, f=0.44, ht_out=None):
    """Mac sonu skoruna (sc) ulasilabilen en olasi ilk yari skoru: P(IY i-j) * P(ikinci yari sc-i, sc-j).
    ht_out: IY/MS kuponunda yayinlanmis ilk yari sonucu (varsa ona uyan skorlar arasindan)."""
    h1, a1 = pois(lh * f), pois(la * f)
    h2, a2 = pois(lh * (1 - f)), pois(la * (1 - f))
    cand = [(i, j) for i in range(sc[0] + 1) for j in range(sc[1] + 1)]
    if ht_out:
        cand = [t_ for t_ in cand if OUTC[_oc(*t_)] == ht_out] or cand
    return list(max(cand, key=lambda t_: h1[t_[0]] * a1[t_[1]] * h2[sc[0] - t_[0]] * a2[sc[1] - t_[1]]))


def committee_p(lam_, pv, n=8, mid=None):
    """Analiz365 = analizci heyeti: her analizcinin skor matrisi AG_W agirligiyla ortalanir. Bu tek dagilimdan
    sonuc olasiliklari, alt/ust, karsilikli gol, tahmini skor ve ilk yari skoru turetilir."""
    W = {a: AG_W.get(a, 1.0) for a in lam_}
    tw = sum(W.values())
    mats = {a: full_matrix(*l_, n=n) for a, l_ in lam_.items()}
    M = [[sum(W[a] * mats[a][i][j] for a in mats) / tw for j in range(n + 1)] for i in range(n + 1)]
    lh = sum(W[a] * l_[0] for a, l_ in lam_.items()) / tw
    la = sum(W[a] * l_[1] for a, l_ in lam_.items()) / tw
    # olasiliklar analizcilerin kendi olasiliklarinin agirlikli ortalamasi (piyasa ajani gercek oranlari kullanir);
    # skor, bu olasiliklara gore en olasi sonucun icinde heyet matrisinin en olasi skoru
    c = lambda k: wmean(pv, k)
    pr = [c("1"), c("X"), c("2")]
    sc, sp, _ = consistent_score(M, pr=pr, fns=pin_fns(PINS.get(mid, [])))
    r4 = lambda v: round(v, 4)
    top = sorted(((M[i][j], i, j) for i in range(6) for j in range(6)), reverse=True)[:6]
    return {"lh": round(lh, 2), "la": round(la, 2), "p1": r4(pr[0]), "px": r4(pr[1]), "p2": r4(1 - pr[0] - pr[1]),
            "o15": r4(c("O1.5")), "o25": r4(c("O2.5")), "o35": r4(c("O3.5")), "btts": r4(c("KGV")),
            "score": sc, "sp": r4(sp), "ht": consistent_ht(lh, la, sc, ht_out=PIN_HT.get(mid)),
            "top": [[i, j, r4(v)] for v, i, j in top]}


def agent_score(lam_a, mid=None, a=None):
    fns = pin_fns([("k", k) for k in PINS_AG.get((mid, a), [])]) if mid else ()
    return consistent_score(full_matrix(*lam_a), fns=fns)[0]


TIP_O = 1.40                           # onerilen secimin en dusuk orani (kullanici istegi)
TIP_P = 0.55                           # ve en dusuk olasiligi


def analiz_tip(m):
    """Analiz365 tahmini. Once: oran >= TIP_O, olasilik >= TIP_P, cifte sans disi ve tahmini skorla tutarli secenekler
    icinde olasiligi en yuksek olan. Boyle bir secenek yoksa macin en olasi sonucu yazilir ama ONERILMEZ:
    "w": "lo" (favorinin orani TIP_O altinda) ya da "no" (hicbir secenek yeterince olasi degil).
    Onay: kendi olasiligi %50'yi gecen analizciler + (orani degerli bulursa) Rifki."""
    p, o, sc = m["p"], m["o"], m["p"]["score"]
    pr = _pvec(p)
    fit = [k for k in AG_KEYS if o.get(k) and wins(k, *sc)]
    if not fit:
        return None
    solo = [k for k in fit if k not in DC_KEYS] or fit
    good, w = [k for k in solo if o[k] >= TIP_O and pr[k] >= TIP_P], None
    if good:
        k = max(good, key=lambda x: pr[x])
    else:
        ms = [k for k in solo if k in ("1", "2")]
        k = max(ms, key=lambda x: pr[x]) if ms and max(pr[x] for x in ms) >= 0.60 else max(solo, key=lambda x: pr[x])
        w = "lo" if pr[k] >= TIP_P else "no"
    pv = agent_probs(m)
    v = sum(1 for a in VOTE_AGENTS if a in pv and pv[a][k] >= 0.5)
    if len(pv) >= 3 and m.get("src") != "model" and m["lg"] != "fifa.friendly" and wmean(pv, k) * o[k] - 1 >= -0.05:
        v += 1
    return dict({"k": k, "p": round(pr[k], 4), "o": o[k], "v": v}, **({"w": w} if w else {}))


# ---- Gunun secimleri (data/daily.json) ----
# Her gun (Turkiye saati) bultendeki tum maclardan, gercek orani TIP_O ve ustu olanlar icinde gelme olasiligi en yuksek
# en fazla DP_MAX secim. DP_MIN'e ulasilamazsa eksigi dusuk oranli ama cok olasi secimle tamamlanir ("lo").
# Bugunun yayinlanan secimi degismez, sonucu ne olursa olsun listede kalir (karne durust olsun).
# 147 gunluk denemede gunde ortalama 7-8 secim, %65 isabet, ortalama oran 1.51.
DAILY = os.path.join(ROOT, "data", "daily.json")
DP_MIN, DP_MAX, DP_KEEP = 5, 10, 30


def daily_picks(matches, done_by_id, src_team):
    st = cache_read(DAILY) or {}
    day_of = lambda d: (pdate(d) + timedelta(hours=3)).strftime("%Y-%m-%d")
    today = (NOW + timedelta(hours=3)).strftime("%Y-%m-%d")
    for rows in st.values():
        for x in rows:
            e = done_by_id.get(x["id"])
            if e and x.get("ok") is None:
                x["res"], x["ok"] = [e["hs"], e["as"]], wins_x(x["k"], e)
    byd = defaultdict(list)
    for m in matches:
        if m.get("src") == "model" or m["lg"] == "fifa.friendly" or not NOW + timedelta(minutes=5) < pdate(m["d"]) < NOW + timedelta(hours=80):
            continue
        mk = v4_markets(m)
        if "mk" not in mk["P"] or len(mk["P"]) < 3:
            continue
        hi, lo = None, None
        for k, (_, p_) in v4_probs(mk).items():
            o = mk["O"][k]
            if k not in G_KEYS or p_ * o < 0.80 or not v4_ok_score(k, m["p"]["score"], m["p"].get("ht")):
                continue
            rk = p_ + 0.25 * min(0.0, p_ * o - 1)
            if o >= TIP_O and p_ >= TIP_P and (hi is None or rk > hi[0]):
                hi = (rk, p_, k, o)
            elif 1.15 <= o < TIP_O and p_ >= 0.68 and (lo is None or rk > lo[0]):
                lo = (rk, p_, k, o)
        if hi or lo:
            byd[day_of(m["d"])].append((hi, lo, m, mk["S"]))

    def rec(x, m, S, low):
        _, p_, k, o = x
        r = {"id": m["id"], "lg": m["lg"], "d": m["d"], "h": m["h"], "a": m["a"], "hn": src_team[m["h"]]["n"],
             "an": src_team[m["a"]]["n"], "k": k, "o": round(o, 2), "p": round(p_, 3), "sc": m["p"]["score"], "os": S.get(k)}
        if low:
            r["lo"] = 1
        return r

    for day, c in byd.items():
        keep = list(st.get(day) or []) if day <= today else []
        ids, fc = {x["id"] for x in keep}, Counter(v4_family(x["k"]) for x in keep)
        for hi, lo, m, S in sorted((x for x in c if x[0]), key=lambda x: -x[0][0]):
            if len(keep) >= DP_MAX:
                break
            if m["id"] in ids or fc[v4_family(hi[2])] >= 6:
                continue
            keep.append(rec(hi, m, S, False))
            ids.add(m["id"])
            fc[v4_family(hi[2])] += 1
        for hi, lo, m, S in sorted((x for x in c if x[1]), key=lambda x: -x[1][0]):
            if len(keep) >= DP_MIN:
                break
            if m["id"] not in ids:
                keep.append(rec(lo, m, S, True))
                ids.add(m["id"])
        st[day] = sorted(keep, key=lambda x: (x["d"], -x["p"]))
    old = (NOW - timedelta(days=DP_KEEP)).strftime("%Y-%m-%d")
    st = {d: v for d, v in sorted(st.items()) if d >= old and v}
    cache_write(DAILY, st)
    return st


def tip_of(m):
    if m.get("cons"):                               # tahmin arsivi de Analiz365 tahminini kaydeder
        return m["cons"]["p"], m["cons"]["k"], m["cons"]["o"]
    p = m["p"]
    pr = {"1": p["p1"], "X": p["px"], "2": p["p2"], "1X": p["p1"] + p["px"], "X2": p["px"] + p["p2"],
          "O2.5": p["o25"], "U2.5": 1 - p["o25"], "KGV": p["btts"], "KGY": 1 - p["btts"]}
    c = [(pr[k], k, m["o"][k]) for k in TIP_KEYS if m["o"].get(k)]
    fit = [x for x in c if wins(x[1], *p["score"])]
    c = fit or c
    good = [x for x in c if x[2] >= 1.3]
    c = good or c
    return max(c)


# ---- Analiz ajanlari (MollaMyrat kuponlarini bes bagimsiz ajan birlikte kurar) ----
# Her ajan ayni maca kendi verisiyle bakar ve her secenek icin kendi olasiligini uretir:
#   st  Istatistik : sitenin Poisson/xG modeli (sezon gucu + piyasa harmani)
#   mk  Piyasa     : bahis sitelerinin oranlarindan paydan arindirilmis olasilik (site orani yoksa cekimser)
#   fm  Form       : yalnizca son 6 macin attigi/yedigi gol ortalamasi
#   sh  Saha       : ev sahibinin ic saha, konugun deplasman sezon karnesi
#   vr  Deger/Risk : diger ajanlarin ortak olasiligini oranla karsilastirir (beklenen getiri) + risk suzgeci
# Dixon-Coles duzeltmesi (dusuk skor kombinasyonlari icin)
DC_RHO = -0.05
def _dc_tau(i, j, lh, la, rho=DC_RHO):
    if i == 0 and j == 0:
        return 1 - lh * la * rho
    if i == 1 and j == 0:
        return 1 + la * rho
    if i == 0 and j == 1:
        return 1 + lh * rho
    if i == 1 and j == 1:
        return 1 - rho
    return 1.0


# Lig bazli ev sahibi / deplasman gol ortalamalari (Bayesian prior)
LG_GOALS = {
    "tur.1": (1.55, 1.08), "tur.2": (1.50, 1.05),
    "eng.1": (1.42, 1.18), "eng.2": (1.45, 1.20),
    "esp.1": (1.50, 1.20), "ger.1": (1.60, 1.30),
    "ita.1": (1.42, 1.08), "fra.1": (1.48, 1.12),
    "rus.1": (1.50, 1.05), "ned.1": (1.58, 1.25),
    "por.1": (1.45, 1.10), "bel.1": (1.52, 1.18),
}
_LG_DEFAULT = (1.45, 1.15)


# Bes analizci. Ilk dordu kendi gol beklentisini (xG) ve her secenek icin kendi olasiligini uretir:
#   fn  Fenasi     : lig gol ortalamasi + ev sahibi avantaji, rakip gucune gore duzeltilmis ic saha / deplasman
#                    hucum-savunma katsayilari (az macta lig ortalamasina cekilir), eksik oyuncu, dinlenme suresi
#   st  Istatistik : sitenin Poisson/xG modeli (sezon gucu + piyasa harmani)
#   mk  Piyasa     : bahis sitelerinin oranlarindan paydan arindirilmis olasilik (site orani yoksa cekimser)
#   fm  Form       : yalnizca son 6 mac (yeni maclar daha agir)
#   vr  Deger/Risk : diger dordunun ortak olasiligini oranla karsilastirir (beklenen getiri) + risk suzgeci
AGENTS = ["fn", "st", "mk", "fm", "el", "vr"]
VOTE_AGENTS = AGENTS[:5]
apf_preds = {}
AG_KEYS = ["1", "X", "2", "1X", "12", "X2", "O1.5", "U1.5", "O2.5", "U2.5", "O3.5", "U3.5", "KGV", "KGY"]
# kupon turleri: oran araligi, olasilik ajanlarinin onay esigi, deger ajaninin en dusuk beklenen getirisi
DC_KEYS = ("1X", "12", "X2")
AG_TYPES = {
    # banko: cifte sans yok (surekli cifte sans gercekci degil); MS 1/0/2, karsilikli gol ve alt/ust karisik
    "main": {"lo": 1.15, "hi": 1.62, "need": lambda o: 0.62, "ev": -0.08, "keys": [k for k in AG_KEYS if k not in DC_KEYS]},
    "hi": {"lo": 1.80, "hi": 4.50, "need": lambda o: max(0.30, 0.90 / o), "ev": -0.02},
    "sys": {"lo": 1.45, "hi": 2.40, "need": lambda o: 0.50, "ev": -0.05},
    "big": {"lo": 1.60, "hi": 4.00, "need": lambda o: max(0.30, 0.85 / o), "ev": -0.03},
    # ideal kupon: bes ajanin da onayladigi en guvenilir secimler: dort analizcinin her biri en az %55 olasilik veriyor
    # (piyasa ajaninin olasiligi zaten orandan geldigi icin orana gore esik onu hic gecirmez), Rifki getiriyi kabul ediyor;
    # cifte sans yok
    "ideal": {"lo": 1.25, "hi": 2.30, "need": lambda o: 0.55, "ev": -0.05, "keys": [k for k in AG_KEYS if k not in DC_KEYS]},
}


def mk_family(k):
    """Pazar ailesi: banko kuponda ayni aileden en fazla yarisi olabilir (karisik kupon)."""
    return "ms" if k in ("1", "X", "2") else "dc" if k in DC_KEYS else "kg" if k[:2] == "KG" else "ou"


def mix_pick(rows, n, key_of):
    """rows (en guclu basta) icinden en fazla n tane; her pazar ailesinden en fazla ceil(n/2).
    Yeterli cesitlilik yoksa kalan yerler siradaki en guclu secimlerle doldurulur."""
    cap, out, cnt, rest = (n + 1) // 2, [], defaultdict(int), []
    for r in rows:
        if len(out) >= n:
            break
        f = mk_family(key_of(r))
        if cnt[f] < cap:
            out.append(r)
            cnt[f] += 1
        else:
            rest.append(r)
    return out + rest[:max(0, n - len(out))]


def _pvec(p):
    return {"1": p["p1"], "X": p["px"], "2": p["p2"], "1X": p["p1"] + p["px"], "12": p["p1"] + p["p2"],
            "X2": p["px"] + p["p2"], "O1.5": p["o15"], "U1.5": 1 - p["o15"], "O2.5": p["o25"], "U2.5": 1 - p["o25"],
            "O3.5": p["o35"], "U3.5": 1 - p["o35"], "KGV": p["btts"], "KGY": 1 - p["btts"]}


def _clampl(v, lo=0.2, hi=3.6):
    return min(max(v, lo), hi)


FN_K, FN_HALF = 6.0, 365.0     # Fenasi: lig ortalamasina cekme gucu (mac), mac agirliginin yari omru (gun)


def fenasi_strengths(season, avg_h, avg_a):
    """Fenasi 1-2. adim: lig ortalamasina gore ic saha / deplasman hucum ve savunma katsayilari.
    Katsayilar rakiplerin gucune gore duzeltilir ve az macta 1.0'a (lig ortalamasina) cekilir."""
    K = FN_K
    raw = defaultdict(lambda: {"hgf": 0.0, "hga": 0.0, "hp": 0.0, "agf": 0.0, "aga": 0.0, "ap": 0.0, "hn": 0, "an": 0})
    ref = max((g["dt"] for g in season), default=NOW)
    wt = {}
    for g in season:                                 # yeni maclar daha agir: 150 gunde agirlik yariya iner
        w = wt[g["id"]] = 0.5 ** ((ref - g["dt"]).total_seconds() / 86400 / FN_HALF)
        h, a = raw[g["h"]["id"]], raw[g["a"]["id"]]
        h["hgf"] += w * g["hs"]
        h["hga"] += w * g["as"]
        h["hp"] += w
        h["hn"] += 1
        a["agf"] += w * g["as"]
        a["aga"] += w * g["hs"]
        a["ap"] += w
        a["an"] += 1
    shr = lambda v, n, avg: (v + K * avg) / (n + K) / avg
    base = {t: {"ha": shr(r["hgf"], r["hp"], avg_h), "hd": shr(r["hga"], r["hp"], avg_a),
                "aa": shr(r["agf"], r["ap"], avg_a), "ad": shr(r["aga"], r["ap"], avg_h)} for t, r in raw.items()}
    exp = defaultdict(lambda: {"ha": 0.0, "hd": 0.0, "aa": 0.0, "ad": 0.0})
    for g in season:                                 # ortalama bir takim ayni rakiplere karsi ne atar / yerdi
        H, A = g["h"]["id"], g["a"]["id"]
        w = wt[g["id"]]
        exp[H]["ha"] += w * avg_h * base[A]["ad"]
        exp[H]["hd"] += w * avg_a * base[A]["aa"]
        exp[A]["aa"] += w * avg_a * base[H]["hd"]
        exp[A]["ad"] += w * avg_h * base[H]["ha"]
    out = {}
    for t, r in raw.items():
        e = exp[t]
        out[t] = {"ha": (r["hgf"] + K * avg_h) / (e["ha"] + K * avg_h), "hd": (r["hga"] + K * avg_a) / (e["hd"] + K * avg_a),
                  "aa": (r["agf"] + K * avg_a) / (e["aa"] + K * avg_a), "ad": (r["aga"] + K * avg_h) / (e["ad"] + K * avg_h),
                  "n": [r["hn"], r["an"]]}
    return out


def fenasi_lambdas(S, avg_h, avg_a, hid, aid, by_team, lg, dt, sqh, sqa):
    """Fenasi 2-4. adim: iki takimin beklenen golu. Doner: (ev xG, deplasman xG, dinlenme gunleri, eksik sayilari)
    ya da veri yetersizse None."""
    K = 4.0
    h, a = S.get(hid), S.get(aid)

    def overall(tid):                                # lig karnesi yetersizse: tum kulvarlardaki son 10 mac
        g = by_team[tid][-10:]
        if len(g) < 3:
            return None
        gf = sum(x["hs"] if x["h"]["id"] == tid else x["as"] for x in g)
        ga = sum(x["as"] if x["h"]["id"] == tid else x["hs"] for x in g)
        avg = (avg_h + avg_a) / 2
        return (gf + K * avg) / (len(g) + K) / avg, (ga + K * avg) / (len(g) + K) / avg

    if h and a and h["n"][0] >= 3 and a["n"][1] >= 3:
        lh, la = avg_h * h["ha"] * a["ad"], avg_a * a["aa"] * h["hd"]
    else:
        if lg["nat"]:                                # milli takimlarda ortak lig yok: rakip gucu olculemez, cekimser
            return None
        oh, oa = overall(hid), overall(aid)
        if not oh or not oa:
            return None
        lh, la = avg_h * oh[0] * oa[1], avg_a * oa[0] * oh[1]
    if lg["id"] == "fifa.friendly":                  # hazirlik maci: ev sahibi avantaji zayif
        lh, la = lh * 0.95, la * 1.05
    rest = []
    for tid in (hid, aid):
        prev = [g["dt"] for g in by_team[tid] if g["dt"] < dt]
        rest.append(int((dt - prev[-1]).total_seconds() // 86400) if prev else None)
    if rest[0] is not None and rest[0] < 4:          # 4 gunden az dinlenme: kendi hucumu duser, rakibinki artar
        lh, la = lh * 0.97, la * 1.02
    if rest[1] is not None and rest[1] < 4:
        la, lh = la * 0.97, lh * 1.02
    # eksik sayisi: resmi listede oyuncunun takimdaki agirligi (k, piyasa degerine gore) kullanilir
    wn = [sum(x.get("k", 1) for x in (sq_ or {}).get("out") or []) for sq_ in (sqh, sqa)]
    out_n = [len((sq_ or {}).get("out") or []) for sq_ in (sqh, sqa)]       # sayfada gosterilen eksik sayisi
    lh *= max(0.85, 1 - 0.04 * wn[0]) * min(1.08, 1 + 0.015 * wn[1])   # eksik oyuncu: kendi golu azalir,
    la *= max(0.85, 1 - 0.04 * wn[1]) * min(1.08, 1 + 0.015 * wn[0])   # rakibin beklentisi biraz artar
    return _clampl(lh), _clampl(la), rest, out_n


def half_probs(lh, la, f=0.44):
    """Ilk yari sonucu ve IY/MS olasiliklari. Gollerin %45'i ilk yarida atilir varsayimi; yarilar bagimsiz.
    Doner: ([1, X, 2], [1/1, 1/X, 1/2, X/1, X/X, X/2, 2/1, 2/X, 2/2])."""
    G = 6
    h1, a1 = pois(lh * f)[:G + 1], pois(la * f)[:G + 1]
    h2, a2 = pois(lh * (1 - f))[:G + 1], pois(la * (1 - f))[:G + 1]
    d2 = defaultdict(float)
    for k in range(G + 1):
        for l in range(G + 1):
            d2[k - l] += h2[k] * a2[l]
    iy, hf = [0.0] * 3, [0.0] * 9
    for i in range(G + 1):
        for j in range(G + 1):
            pr = h1[i] * a1[j]
            a_ = 0 if i > j else 1 if i == j else 2
            iy[a_] += pr
            for dd, q in d2.items():
                fd = i - j + dd
                hf[a_ * 3 + (0 if fd > 0 else 1 if fd == 0 else 2)] += pr * q
    s1, s2 = sum(iy), sum(hf)
    return [x / s1 for x in iy], [x / s2 for x in hf]


# analizcilerin ortak olasiliktaki agirligi; geriye donuk testte olculen Brier puanindan hesaplanir
AG_W = {"fn": 1.0, "st": 1.0, "mk": 1.0, "fm": 1.0, "el": 1.0}
# Piyasa (Osman) ortak kararin %90'ini tasir, kalan %10 diger analizcilerin. 4482 macta olculdu: dort modele verilen
# her ek agirlik ortak tahmini bozuyor (Brier: %0 -> .5875, %10 -> .5883, %43 -> .5932, %60 -> .5972).
MK_SHARE = 0.90
# Analizciler kendi gol beklentisini piyasaninkiyle birlestirir: kendi payi bu kadar (gercek oran yoksa tamami kendi)
OWN_SHARE = 0.35


def wmean(pv, k):
    """Analizcilerin k secenegine verdigi olasiligin agirlikli ortalamasi."""
    tw = sum(AG_W.get(a, 1.0) for a in pv)
    return sum(AG_W.get(a, 1.0) * v[k] for a, v in pv.items()) / tw


def backtest_agents(done, days=45, log=None):
    """Geriye donuk test: son `days` gunun lig maclari, her biri yalnizca kendisinden ONCEKI maclarin verisiyle
    tahmin edilip gercek sonucla karsilastirilir. Piyasa ajani, sitenin yayinladigi oran arsivi (data/odds.json)
    olan maclarda test edilir; arsiv 45 gunluk oldugu icin orneklem zamanla buyur.
    Doner: {ajan: {"n", "hit" (mac sonucu isabeti), "ou" (2.5 alt/ust isabeti), "br" (Brier, dusuk iyi)}}."""
    res = {a: {"n": 0, "hit": 0, "ou": 0, "br": 0.0} for a in ("fn", "st", "fm", "mk") + tuple(f"el{i}" for i in range(len(ELO_GS_TRY)))}
    eR, eN = {}, defaultdict(int)
    arc = cache_read(os.path.join(ROOT, "data", "odds.json")) or {}
    start = NOW - timedelta(days=days)
    seen, th, mxc, allg = defaultdict(list), defaultdict(list), {}, defaultdict(list)
    for e in sorted(done, key=lambda x: x["dt"]):
        lid, hid, aid = e["lg"], e["h"]["id"], e["a"]["id"]
        lg = LGMAP[lid]
        if e["dt"] < SEASON_START:                   # gecen sezon: yalnizca hafiza (guc puani ve takim gucleri)
            allg[lid].append(e)
            elo_add(eR, eN, e)
            continue
        if e["dt"] >= start and not lg["nat"] and len(seen[lid]) >= 20:
            st_, avg_h, avg_a = team_stats(seen[lid])
            lam = {}
            fl = fenasi_lambdas(fenasi_strengths(allg[lid], avg_h, avg_a), avg_h, avg_a, hid, aid, th, lg, e["dt"], None, None)
            if fl:
                lam["fn"] = fl[:2]

            def fr(tid):
                g5 = th[tid][-5:]
                if not g5:
                    return 0.5
                pts = 0
                for g in g5:
                    gf, ga = (g["hs"], g["as"]) if g["h"]["id"] == tid else (g["as"], g["hs"])
                    pts += 3 if gf > ga else 1 if gf == ga else 0
                return pts / (3 * len(g5))

            fk = (lid, e["dt"].date())
            if fk not in mxc:
                mxc[fk] = maher_fit([g for g in allg[lid] if g["dt"] < e["dt"] - timedelta(hours=3)] or allg[lid], e["dt"])
            mxl = maher_lambdas(mxc[fk], hid, aid)
            if mxl:
                lam["st"] = mxl
            gh, ga_ = th[hid][-6:][::-1], th[aid][-6:][::-1]
            if len(gh) >= 3 and len(ga_) >= 3:
                def wavg(games, tid, scored):
                    ws = [0.80 ** i for i in range(len(games))]
                    vals = [(g["hs"] if (g["h"]["id"] == tid) == scored else g["as"]) for g in games]
                    return sum(w * v for w, v in zip(ws, vals)) / sum(ws)
                lam["fm"] = (_clampl(0.5 * (wavg(gh, hid, True) + wavg(ga_, aid, False)) * 1.10),
                             _clampl(0.5 * (wavg(ga_, aid, True) + wavg(gh, hid, False)) * 0.92))
            if eN[hid] >= ELO_MIN and eN[aid] >= ELO_MIN:
                for i_, gs_ in enumerate(ELO_GS_TRY):
                    lam[f"el{i_}"] = elo_lambdas(eR[hid], eR[aid], avg_h, avg_a, gs_)
            ar_ = arc.get(e["id"]) or {}
            oa = ar_.get("o") or {}
            if ar_.get("q"):
                lam["mk"] = tuple(ar_["q"][3:])
            elif all(oa.get(k_) for k_ in ("1", "X", "2")) and sum(1 / oa[k_] for k_ in ("1", "X", "2")) >= 1.02:
                lam["mk"] = market_lambdas(*devig([oa["1"], oa["X"], oa["2"]]))
            out = 0 if e["hs"] > e["as"] else 1 if e["hs"] == e["as"] else 2
            if log is not None:
                log.append((e, {a: v for a, v in lam.items() if a[:2] != "el"}))
            for a, (lh, la) in lam.items():
                pr = predict(lh, la)
                ps = [pr["p1"], pr["px"], pr["p2"]]
                r = res[a]
                r["n"] += 1
                r["hit"] += int(max(range(3), key=lambda i: ps[i]) == out)
                r["ou"] += int((pr["o25"] >= 0.5) == (e["hs"] + e["as"] > 2))
                r["br"] += sum((ps[i] - (1 if i == out else 0)) ** 2 for i in range(3))
        seen[lid].append(e)
        allg[lid].append(e)
        th[hid].append(e)
        th[aid].append(e)
        elo_add(eR, eN, e)
    for r in res.values():
        r["br"] = round(r["br"] / r["n"], 4) if r["n"] else None
    # Elo: en iyi gol cevrim katsayisi secilir, canli tahminler onu kullanir
    tries = [(res[f"el{i}"]["br"], i) for i in range(len(ELO_GS_TRY)) if res[f"el{i}"]["n"] >= 100]
    if tries:
        bi = min(tries)[1]
        ELO_GS[0] = ELO_GS_TRY[bi]
        rs = {"n": 0, "hit": 0, "ou": 0, "br": 0.0}

        def on_(e, l_):                              # Kemal: secilen katsayi + takim hafizasi ile
            if e["dt"] < start:
                return
            if log is not None:
                log.append((e, {"el": l_}))
            pr = predict(*l_)
            ps, o_ = [pr["p1"], pr["px"], pr["p2"]], 0 if e["hs"] > e["as"] else 1 if e["hs"] == e["as"] else 2
            rs["n"] += 1
            rs["hit"] += int(max(range(3), key=lambda i: ps[i]) == o_)
            rs["ou"] += int((pr["o25"] >= 0.5) == (e["hs"] + e["as"] > 2))
            rs["br"] += sum((ps[i] - (1 if i == o_ else 0)) ** 2 for i in range(3))

        elo_walk(done, ELO_GS[0], on_)
        rs["br"] = round(rs["br"] / rs["n"], 4) if rs["n"] else None
        res["el"] = rs
    for i in range(len(ELO_GS_TRY)):
        res.pop(f"el{i}", None)
    return res


# Behcet (Istatistik): zaman agirlikli Maher / Dixon-Coles modeli. Ligdeki tum maclardan her takimin hucum (a)
# ve savunma (b) gucu, ev sahibi avantaji (g) ve lig gol seviyesi (mu) en cok olabilirlikle (Poisson) bulunur:
#   ev beklenen gol = mu * g * a_ev * b_dep      deplasman beklenen gol = mu * a_dep * b_ev
# Yeni maclar daha agir (180 gunde yari agirlik); her takima MX_K sanal ortalama mac eklenir (kucuk orneklem).
# Geriye donuk testte (1394 lig maci) mac sonucu isabeti %49.6 -> %51.9 (eski istatistik modeline gore).
# Gecen sezonun maclari da (zamanla azalan agirlikla) hatirlanir: 2318 macta Brier 0.6045 -> 0.5987, isabet %51.4 -> %52.2.
MX_HALF, MX_K = 180.0, 10.0


def maher_fit(games, ref, half=MX_HALF, K=MX_K, iters=25):
    if len(games) < 10:
        return None
    w = [0.5 ** (max(0.0, (ref - g["dt"]).total_seconds()) / 86400 / half) for g in games]
    teams = {x for g in games for x in (g["h"]["id"], g["a"]["id"])}
    a = {t: 1.0 for t in teams}
    b = {t: 1.0 for t in teams}
    sw = sum(w)
    hg = sum(wi * g["hs"] for wi, g in zip(w, games)) / sw
    ag = sum(wi * g["as"] for wi, g in zip(w, games)) / sw
    gam, mu = max(hg, 0.3) / max(ag, 0.3), max(ag, 0.3)
    for _ in range(iters):
        na, da = {t: K for t in teams}, {t: K for t in teams}
        for wi, g in zip(w, games):
            h, A = g["h"]["id"], g["a"]["id"]
            na[h] += wi * g["hs"]
            da[h] += wi * mu * gam * b[A]
            na[A] += wi * g["as"]
            da[A] += wi * mu * b[h]
        a = {t: na[t] / da[t] for t in teams}
        nb, db = {t: K for t in teams}, {t: K for t in teams}
        for wi, g in zip(w, games):
            h, A = g["h"]["id"], g["a"]["id"]
            nb[A] += wi * g["hs"]
            db[A] += wi * mu * gam * a[h]
            nb[h] += wi * g["as"]
            db[h] += wi * mu * a[A]
        b = {t: nb[t] / db[t] for t in teams}
        ma, mb = sum(a.values()) / len(a), sum(b.values()) / len(b)
        a = {t: v / ma for t, v in a.items()}
        b = {t: v / mb for t, v in b.items()}
        eh = sum(wi * a[g["h"]["id"]] * b[g["a"]["id"]] for wi, g in zip(w, games))
        ea = sum(wi * a[g["a"]["id"]] * b[g["h"]["id"]] for wi, g in zip(w, games))
        mu = sum(wi * g["as"] for wi, g in zip(w, games)) / ea
        gam = (sum(wi * g["hs"] for wi, g in zip(w, games)) / eh) / mu
    return {"a": a, "b": b, "mu": mu, "g": gam}


def maher_lambdas(fit, hid, aid):
    if not fit or hid not in fit["a"] or aid not in fit["a"]:
        return None
    return (_clampl(fit["mu"] * fit["g"] * fit["a"][hid] * fit["b"][aid]),
            _clampl(fit["mu"] * fit["a"][aid] * fit["b"][hid]))


def form_lambdas(fh, fa, decay=0.80):
    """Coskun (Form): son 6 macin atilan / yenen gol ortalamasi (yeni maclar daha agir)."""
    if len(fh) < 3 or len(fa) < 3:
        return None

    def wavg(lst, key):
        ws = [decay ** i for i in range(len(lst))]
        return sum(w * x[key] for w, x in zip(ws, lst)) / sum(ws)

    return (_clampl(0.5 * (wavg(fh, "gf") + wavg(fa, "ga")) * 1.10),
            _clampl(0.5 * (wavg(fa, "gf") + wavg(fh, "ga")) * 0.92))


# Analiz365 tahmininin model kismi: Behcet x2 + eski istatistik modeli + Form (geriye donuk testte en iyi Brier)
BLEND_W = {"mx": 2.0, "old": 1.0, "fm": 1.0}


def blend_lambdas(parts):
    ks = [k for k in BLEND_W if parts.get(k)]
    tw = sum(BLEND_W[k] for k in ks)
    return (sum(BLEND_W[k] * parts[k][0] for k in ks) / tw, sum(BLEND_W[k] * parts[k][1] for k in ks) / tw)


# Kemal (Guc puani / Elo): her takimin TUM maclarindan (lig, kupa, Avrupa, hazirlik) surekli guncellenen guc puani.
# Lig ici modeller farkli liglerden takimlari karsilastiramaz; Elo tek bir olcekte tutar. Baslangic puani ligin
# seviyesine gore (1. lig 1600, 2. lig 1500, alt lig 1420). Mac sonrasi: K * gol farki carpani * (sonuc - beklenti).
# Gol beklentisi: lig gol ortalamasi ikiye bolunur, puan farki (ev avantaji dahil) ELO_GS ile gol ustunlugune cevrilir.
# ELO_GS her calismada geriye donuk testte en iyi Brier skorunu veren degerle secilir.
ELO_K, ELO_HFA, ELO_MIN = 22.0, 65.0, 5
ELO_GS_TRY = (0.0042, 0.0052, 0.0062)
ELO_GS = [0.0052]
ELO_R, ELO_N = {}, defaultdict(int)


def elo_init(lid):
    return {1: 1600.0, 2: 1500.0}.get(LGMAP.get(lid, {}).get("tier", 2), 1420.0)


def elo_add(R, N, e):
    """Bir mac sonucunu puanlara isler (R: puanlar, N: mac sayilari)."""
    hid, aid = e["h"]["id"], e["a"]["id"]
    for t_ in (hid, aid):
        if t_ not in R:
            R[t_] = elo_init(e["lg"])
    dr = R[hid] + ELO_HFA - R[aid]
    we = 1 / (1 + 10 ** (-dr / 400))
    gd = abs(e["hs"] - e["as"])
    mult = 1.0 if gd <= 1 else 1.5 if gd == 2 else (11 + gd) / 8
    sc = 1.0 if e["hs"] > e["as"] else 0.5 if e["hs"] == e["as"] else 0.0
    d = ELO_K * mult * (sc - we)
    R[hid] += d
    R[aid] -= d
    N[hid] += 1
    N[aid] += 1


def elo_lambdas(rh, ra, avg_h, avg_a, gs=None):
    gs = ELO_GS[0] if gs is None else gs
    tot = max(1.6, min(3.8, avg_h + avg_a))
    sup = max(-2.6, min(2.6, gs * (rh + ELO_HFA - ra)))
    return _clampl(tot / 2 + sup / 2), _clampl(tot / 2 - sup / 2)


# Kemal'in takim hafizasi: her takimin, Kemal'in bekledigine gore ne kadar fazla / az gol attigini ve yedigini hatirlar
# (90 gunde yarilanir) ve sonraki tahminini buna gore duzeltir: Brier 0.6046 -> 0.6020. Ayni duzeltme diger ajanlarda
# denendi, tahmini bozdugu icin onlarda kullanilmaz.
EM_K, EM_HALF = 40.0, 90.0
ELO_M = {}


def elo_mem(M, hid, aid, dt):
    """Doner: (ev, deplasman) gol beklentisi carpanlari."""
    def st(t):
        m = M.get(t)
        if not m:
            return (0.0,) * 4
        w = 0.5 ** (max(0.0, (dt - m[4]).total_seconds()) / 86400 / EM_HALF)
        return tuple(x * w for x in m[:4])
    h, a = st(hid), st(aid)
    f = lambda m, j: (EM_K + m[j]) / (EM_K + m[j + 1])
    return f(h, 0) * f(a, 2), f(a, 0) * f(h, 2)


def elo_walk(done, gs, on=None):
    """Tum maclari sirayla gecer: guc puanlari + takim hafizasi. on(mac, (ev xG, dep xG)): mac oncesi tahmin."""
    R, N, M, S = {}, defaultdict(int), {}, defaultdict(lambda: [0, 0, 0])
    for e in sorted(done, key=lambda x: x["dt"]):
        hid, aid, g = e["h"]["id"], e["a"]["id"], S[e["lg"]]
        if e["dt"] >= SEASON_START:
            if g[0] >= 20 and not LGMAP[e["lg"]]["nat"] and N[hid] >= ELO_MIN and N[aid] >= ELO_MIN:
                x, y = elo_lambdas(R[hid], R[aid], g[1] / g[0], g[2] / g[0], gs)
                fh, fa = elo_mem(M, hid, aid, e["dt"])
                if on:
                    on(e, (_clampl(x * fh), _clampl(y * fa)))
                for t_, v in ((hid, (e["hs"], x, e["as"], y)), (aid, (e["as"], y, e["hs"], x))):
                    m = M.get(t_) or [0.0] * 4 + [e["dt"]]
                    w = 0.5 ** (max(0.0, (e["dt"] - m[4]).total_seconds()) / 86400 / EM_HALF)
                    M[t_] = [m[i] * w + v[i] for i in range(4)] + [e["dt"]]
            g[0] += 1
            g[1] += e["hs"]
            g[2] += e["as"]
        elo_add(R, N, e)
    return R, N, M


# ---- Ajanlarin takim defteri (data/memory.json) ----
# Her ajanin her takim icin: kac macini tahmin etti, kacini bildi, takim bekledigine gore kac gol fazla/az atti ve yedi;
# ayrica kuponlarindaki secimler (tutan / tutmayan). Yeni biten her mac bir kez islenir, defter sezonlar boyu buyur.
MEMORY = os.path.join(ROOT, "data", "memory.json")


def mem_load():
    m = cache_read(MEMORY) or {}
    return m if m.get("v") == 1 else {"v": 1, "since": None, "seen": {}, "t": {}, "c": {}}


def mem_learn(mem, log):
    """log: [(mac, {ajan: (ev xG, dep xG)})] - ajanin mac ONCESI bilgisiyle yaptigi tahminler."""
    n = 0
    for e, lams in log:
        for a, (lh, la) in lams.items():
            key = f"{a}|{e['id']}"
            if key in mem["seen"]:
                continue
            mem["seen"][key] = e["d"][:10]
            n += 1
            mem["since"] = min(mem["since"] or e["d"][:10], e["d"][:10])
            pr = predict(lh, la)
            ps = [pr["p1"], pr["px"], pr["p2"]]
            hit = int(max(range(3), key=lambda i: ps[i]) == (0 if e["hs"] > e["as"] else 1 if e["hs"] == e["as"] else 2))
            for t_, gf, xf, ga, xa in ((e["h"]["id"], e["hs"], lh, e["as"], la), (e["a"]["id"], e["as"], la, e["hs"], lh)):
                r = mem["t"].setdefault(t_, {}).setdefault(a, [0, 0, 0.0, 0.0])
                r[0] += 1
                r[1] += hit
                r[2] = round(r[2] + gf - xf, 2)
                r[3] = round(r[3] + ga - xa, 2)
    return n


def mem_coupons(mem, state):
    """Kuponlarda oynanan takimlar: {takim: {ajan ya da "all" (ortak kupon): [tutan, tutmayan]}}."""
    old = (NOW - timedelta(days=55)).strftime("%Y-%m-%d")
    for c in list(state.get("coupons", {}).values()) + [x for xs in state.get("arch", {}).values() for x in xs]:
        own = [("all", (c.get(t_) or {}).get("picks") or []) for t_ in V4_JOINT]
        own += [(a, v if isinstance(v, list) else (v or {}).get("picks") or []) for a, o in (c.get("ac") or {}).items() for v in o.values()]
        for a, pk in own:
            for x in pk:
                key = f"c|{a}|{x['id']}|{x['k']}"
                if x.get("ok") is None or x["d"][:10] < old or key in mem["seen"] or not x.get("h"):
                    continue
                mem["seen"][key] = x["d"][:10]
                for t_ in (x["h"], x["a"]):
                    r = mem["c"].setdefault(t_, {}).setdefault(a, [0, 0])
                    r[0 if x["ok"] else 1] += 1


def mem_save(mem):
    keep = (NOW - timedelta(days=60)).strftime("%Y-%m-%d")      # defter kalir; yalnizca "islendi" isaretleri temizlenir
    mem["seen"] = {k: d for k, d in mem["seen"].items() if d >= keep}
    cache_write(MEMORY, mem)


def mem_view(mem, hid, aid):
    """Mac sayfasi icin: iki takimin ajan basina ozeti [tahmin, isabet, mac basi gol farki, mac basi yenen gol farki]."""
    out = {}
    for s_, t_ in (("h", hid), ("a", aid)):
        out[s_] = {a: [r[0], r[1], round(r[2] / r[0], 2), round(r[3] / r[0], 2)] for a, r in (mem["t"].get(t_) or {}).items() if r[0]}
        out["c" + s_] = mem["c"].get(t_) or {}
    return out if any(out.values()) else None


def agent_probs(m, lam=None):
    """Doner: {ajan: {secenek: olasilik}}; verisi yetmeyen ajan sozlukte yer almaz (cekimser).
    lam verilirse her ajanin gol beklentisi (ev, deplasman) oraya yazilir."""
    out = {}
    stl = tuple(m["mx"]) if m.get("mx") else (m["p"]["lh"], m["p"]["la"])
    out["st"] = _pvec(predict(*stl))
    if lam is not None:
        lam["st"] = stl
    if m.get("fn"):
        out["fn"] = _pvec(predict(m["fn"][0], m["fn"][1]))
        if lam is not None:
            lam["fn"] = (m["fn"][0], m["fn"][1])
    o, ss = m["o"], m.get("ss") or {}
    # Piyasa: yalnizca gercek site orani varsa
    if m.get("src") and m["src"] != "model" and all(o.get(k) for k in ("1", "X", "2")):
        sh = m.get("mq") or sharp_market(None, None, o if ss.get("ou25", "model") != "model" else {k: o[k] for k in ("1", "X", "2")})
        q, (mh, ma) = sh[:3], sh[3:]
        v = _pvec(predict(mh, ma))                     # oranlarin ima ettigi gol dagilimi (1X2 + toplam gol)
        if lam is not None:
            lam["mk"] = (mh, ma)
        v.update({"1": q[0], "X": q[1], "2": q[2], "1X": q[0] + q[1], "12": q[0] + q[2], "X2": q[1] + q[2]})
        for grp, a, b in (("ou15", "O1.5", "U1.5"), ("ou25", "O2.5", "U2.5"), ("ou35", "O3.5", "U3.5"), ("kg", "KGV", "KGY")):
            if ss.get(grp, "model") != "model" and o.get(a) and o.get(b):
                da = devig([o[a], o[b]])[0]            # o pazarin kendi orani ile gol dagilimi yari yariya
                v[a] = (v[a] + da) / 2
                v[b] = 1 - v[a]
        out["mk"] = v
    # Form: son 6 mac
    fl_ = form_lambdas((m.get("f") or {}).get("h") or [], (m.get("f") or {}).get("a") or [])
    if fl_:
        out["fm"] = _pvec(predict(*fl_))
        if lam is not None:
            lam["fm"] = fl_
    # Guc puani (Elo)
    if m.get("el"):
        out["el"] = _pvec(predict(m["el"][0], m["el"][1]))
        if lam is not None:
            lam["el"] = (m["el"][0], m["el"][1])
    if "mk" in out:                                  # kendi gorusu + piyasa bilgisi
        w = OWN_SHARE
        for a in list(out):
            if a == "mk":
                continue
            out[a] = {k: w * x + (1 - w) * out["mk"][k] for k, x in out[a].items()}
            if lam is not None and a in lam:
                lam[a] = tuple(w * x + (1 - w) * y for x, y in zip(lam[a], lam["mk"]))
    return out


def agent_eval(m, k, typ, pv=None):
    """Bir secenegi ajanlara sorar. Doner: (onay sayisi, ortak olasilik, [[deger, onay] ya da None] xN)."""
    pv = pv or agent_probs(m)
    cfg, o = AG_TYPES[typ], m["o"][k]
    need, row, ps = cfg["need"](o), [], []
    for a in VOTE_AGENTS:
        if a in pv:
            p = pv[a][k]
            ps.append(p)
            row.append([round(p, 3), int(p >= need)])
        else:
            row.append(None)
    cons = wmean(pv, k)
    # Deger/Risk: gercek site orani yoksa ya da mac ongorulemezse onay vermez
    ev = cons * o - 1
    risky = m.get("src") == "model" or m["lg"] == "fifa.friendly" or len(ps) < 3
    row.append([round(ev, 3), int(ev >= cfg["ev"] and not risky)])
    return sum(x[1] for x in row if x), cons, row


def agent_best(m):
    """Her ajanin bu macta en cok guvendigi secim (oran TIP_O+) ve gol beklentisi:
    {ajan: [secenek, olasilik, ev xG, deplasman xG]}; Deger ajani icin [secenek, beklenen getiri]."""
    lam = {}
    pv = agent_probs(m, lam)
    ks = [k for k in AG_KEYS if m["o"].get(k) and m["o"][k] >= TIP_O]
    out = {}
    if not ks:
        return out
    for a in VOTE_AGENTS:
        if a in pv:
            sa = agent_score(lam[a], m["id"], a)     # analizci kendi tahmini skoruyla celisen secimi yapmaz
            ka = [x for x in ks if wins(x, *sa)] or                 [x for x in AG_KEYS if m["o"].get(x) and wins(x, *sa)] or ks   # oran esigi esner, tutarlilik esnemez
            k = max(ka, key=lambda x: pv[a][x])
            if pv[a][k] < 0.5:
                # kendi skoruyla celismeyen en iyi secim bile %50'nin altinda: karsi taraf daha olasi demektir.
                # Ajan bu macta "en guvendigi secim" gostermez (cekimser); gol beklentisi raporda kalir.
                out[a] = [None, round(pv[a][k], 3), round(lam[a][0], 2), round(lam[a][1], 2), sa]
                continue
            out[a] = [k, round(pv[a][k], 3), round(lam[a][0], 2), round(lam[a][1], 2), sa]
    if len(pv) >= 3 and m.get("src") != "model":
        cons = lambda k: wmean(pv, k)
        c = [k for k in ks if cons(k) >= 0.55 and wins(k, *m["p"]["score"])]
        if c:
            k = max(c, key=lambda x: cons(x) * m["o"][x])
            ev = cons(k) * m["o"][k] - 1
            if ev >= -0.05:                          # beklenen getirisi belirgin negatifse Rifki pas gecer
                out["vr"] = [k, round(ev, 3)]
    return out


def own_coupons(pool, base, types=("main", "hi", "sys", "big"), avoid=None):
    """Her analizcinin yalnizca kendi olasiliklariyla kurdugu banko / surpriz / sistem / yuksek oran kuponu.
    avoid: {analizci: kullanilmis mac kimlikleri} (sonradan eklenen kupon ayni maclari tekrar kullanmaz)."""
    mean = lambda xs: sum(xs) / len(xs)
    pvs, scs = {}, {}
    for m in pool:
        lam = {}
        pvs[m["id"]] = agent_probs(m, lam)
        scs[m["id"]] = {a: agent_score(l_, m["id"], a) for a, l_ in lam.items()}
        scs[m["id"]]["vr"] = m["p"]["score"]
    res = {}
    for a in AGENTS:
        used, res[a] = set((avoid or {}).get(a, ())), {}
        for typ in types:
            cfg, c = AG_TYPES[typ], []
            for m in pool:
                pv = pvs[m["id"]]
                if m["id"] in used:
                    continue
                if a == "vr":
                    if m.get("src") == "model" or m["lg"] == "fifa.friendly" or len(pv) < 3:
                        continue
                elif a not in pv:
                    continue
                best = None
                for k in cfg.get("keys", AG_KEYS):
                    o = m["o"].get(k)
                    if not o or not cfg["lo"] <= o <= cfg["hi"] or not wins(k, *scs[m["id"]][a]):
                        continue
                    if a == "vr":
                        pr = wmean(pv, k)
                        rank = pr * o - 1
                        ok = rank >= cfg["ev"] and pr >= {"main": 0.60, "sys": 0.46, "hi": 0.28, "big": 0.26}[typ]
                    else:
                        pr = pv[a][k]
                        rank = pr * o if typ in ("hi", "big") else pr
                        ok = pr >= cfg["need"](o)
                    if ok and (best is None or rank > best[0]):
                        best = (rank, pr, k, o)
                if best:
                    c.append(best + (m,))
            c.sort(key=lambda x: -x[0])
            if typ == "main":
                sel = mix_pick(c, 5, lambda x: x[2])
            elif typ == "sys":
                sel = c[:MOLLA_SYS[1]] if len(c) >= MOLLA_SYS[0] + 1 else []
            else:
                target, cap = (MOLLA_BIG, 9) if typ == "big" else (MOLLA_HI, 7)
                sel, tot = [], 1.0
                for x in c[:cap]:
                    sel.append(x)
                    tot *= x[3]
                    if tot >= target:
                        break
                if tot < target:
                    sel = []
            used |= {x[4]["id"] for x in sel}
            recs = [dict(base(m), k=k, o=o, p=round(pr, 3), sc=m["p"]["score"])
                    for _, pr, k, o, m in sorted(sel, key=lambda x: x[4]["d"])]
            res[a][typ] = {"k": MOLLA_SYS[0], "picks": recs} if typ == "sys" else recs
    return res


# ---- Devre ve skor kuponlari: ajanlarin ortak karariyla (ilk yari sonucu, ikinci yari sonucu, mac skoru) ----
XK_TYPES = ("hf", "sk", "hfs", "iyk")  # IY/MS, mac skoru, IY/MS sistem ve ilk yari karma (IY 1-X-2 / IY alt-ust / IY KG)
XK_ALL = ("iy", "y2", "hf", "sk", "hfs", "iyk", "t10", "bo1", "bo2", "bo3", "bo4", "pop", "pop2", "nab", "euro")  # sonuclandirma: eski (ayri ilk yari / ikinci yari) kuponlar da
XK_N = {"hf": 3, "sk": 2, "hfs": 8, "iyk": 3}   # her kupondaki mac sayisi (skor kuponu 2 mac: 3'lu skor kuponu neredeyse hic tutmaz)
# Ilk yari karma kuponu: her macta ilk yari icin tek secim; pazarlar karisik (bir pazardan en fazla yarisi)
IYK_KEYS = ("IY1", "IYX", "IY2", "IYO0.5", "IYO1.5", "IYU1.5", "IYKGV", "IYKGY")
IYK_FAM = {"IY1": "ms", "IYX": "ms", "IY2": "ms", "IYO0.5": "ou", "IYO1.5": "ou", "IYU1.5": "ou", "IYKGV": "kg", "IYKGY": "kg"}
IYK_O = (1.5, 3.6)                      # surpriz kuponu: dusuk oranli (IY KG Yok, IY Alt 1.5 ~1.3) secenekler alinmaz
IYK_NEED = {"ms": 0.38, "ou": 0.55, "kg": 0.55}   # bir ajanin onay esigi (uc secenekli pazarda daha dusuk)
XK_ALT = {"hf": 1, "hfs": 3}            # IY/MS kuponlarinda en az bu kadar "1/1 - 2/2 disi" secim (X/1, X/X, X/2 ...)
# Skor kuponu: gecmis tahmin arsivinde (646 mac) olculen isabet. Model "once en olasi sonuc" kurali yuzunden
# denk maclarda 1-1'i hic secmiyor, favori maclarda 1-0'a takiliyordu:
#   denk mac (favori < %45)  -> 1-1 %12.4 (model skoru %7.4)
#   favori >= %55            -> 2-0 / 0-2 %17-20 (1-0 %6.6)
SK_RATE = {"fav": 0.18, "draw": 0.124, "chain": 0.11}
HFS_K = 5                               # IY/MS sistem kuponu: 8 macin en az 5'i (5'li kolonlar, 56 kolon)
XK_NEED = 0.30                          # IY/MS secenegi icin bir ajanin onay esigi
XK_HF_MIN = 0.12                        # IY/MS kuponuna girecek secenegin en dusuk ortak olasiligi
HF_KEYS = ["1/1", "1/X", "1/2", "X/1", "X/X", "X/2", "2/1", "2/X", "2/2"]
HALF_F = 0.44                           # gollerin ilk yariya dusen payi (half_probs ile ayni)


def wins_x(k, e):
    """Devre / skor seceneklerini de bilen sonuc kontrolu. Devre skoru bilinmiyorsa None."""
    if k[:1] == "S" and "-" in k:
        a, b = k[1:].split("-")
        return [e["hs"], e["as"]] == [int(a), int(b)]
    if k[:2] in ("HF", "IY") and not e.get("h1"):
        # ilk yari skoru yok: mac skoruna gore mumkun tum ilk yarilar ayni sonucu veriyorsa sonuc kesindir
        # (or. 3-3 biten macta IY/MS 2/2 tutmaz, golsuz macta IY 0.5 ust tutmaz)
        got = {bool(wins_x(k, dict(e, h1=[i, j]))) for i in range(e["hs"] + 1) for j in range(e["as"] + 1)}
        return got.pop() if len(got) == 1 else None
    if k[:2] == "HF":                       # IY/MS: ilk yari sonucu / mac sonucu
        a, b = k[2:].split("/")
        return wins(a, *e["h1"]) and wins(b, e["hs"], e["as"])
    if k[:2] in ("IY", "2Y"):
        hv = e.get("h1") if k[:2] == "IY" else e.get("h2")
        return wins(k[2:], *hv) if hv else None
    return wins(k, e["hs"], e["as"])


def _res3(lh, la):
    """Bagimsiz Poisson ile 1 / X / 2 olasiliklari."""
    ph, pa = pois(lh)[:9], pois(la)[:9]
    w = sum(ph[i] * pa[j] for i in range(9) for j in range(9) if i > j)
    d = sum(ph[i] * pa[i] for i in range(9))
    s_ = sum(ph) * sum(pa)
    return [w / s_, d / s_, (s_ - w - d) / s_]


def _score_mat(lh, la):
    ph, pa = pois(lh), pois(la)
    mat = [[ph[i] * pa[j] * (_dc_tau(i, j, lh, la) if i < 2 and j < 2 else 1) for j in range(6)] for i in range(6)]
    tot = sum(map(sum, mat))
    return [[v / tot for v in r] for r in mat]


def sk_choice(cm, chain, p1, p2):
    """Skor kuponu icin skor: arsivde daha isabetli cikan kurala gore (SK_RATE). Doner: (skor, kural)."""
    fav = max(p1, p2)
    if fav < 0.45:
        return (1, 1), "draw"
    if p1 >= 0.55:
        return (2, 0), "fav"
    if p2 >= 0.55:
        return (0, 2), "fav"
    return tuple(chain), "chain"


def extra_coupons(pool, base, taken=None):
    """IY/MS ve mac skoru kuponlari. Her ajan kendi gol beklentisinden IY/MS ve skor olasiligi uretir;
    piyasa ajani IY/MS icin Nesine orani varsa onu kullanir. Ortak olasilik agirlikli ortalamadir;
    secim, en cok ajanin onayladigi (sonra ortak olasiligi en yuksek) maclardan kurulur.
    taken: {mac: [diger kuponlardaki secimler]} - skor kuponu bu secimlerle celisen skoru secmez."""
    taken = taken or {}
    cand = {x: [] for x in XK_TYPES}
    for m in pool:
        lg = LGMAP.get(m["lg"]) or {}
        if m["lg"] == "fifa.friendly":                   # hazirlik maclari ongorulemez
            continue
        no_ht = no_half(m["lg"])                         # ilk yari skoru gelmeyen lig: IY/MS'e giremez, skor kuponuna girer
        lam = {}
        agent_probs(m, lam)
        ags = [a for a in VOTE_AGENTS if a in lam]
        if len(ags) < 3:
            continue
        xo = m.get("xo") or {}
        W = {a: AG_W.get(a, 1.0) for a in ags}
        tw = sum(W.values())
        risky = m.get("src") == "model"
        bonus = 0.02 if not risky else 0.0
        # IY/MS: her ajanin gol beklentisinden 9 sonucun olasiligi; piyasa ajani Nesine IY/MS orani varsa onu kullanir
        hf_real = (xo.get("s") or ["model", "model"])[-1] != "model" and xo.get("hf")
        pa = {}
        for a in ags:
            pa[a] = half_probs(lam[a][0], lam[a][1], HALF_F)[1]
            if a == "mk" and hf_real:
                inv = [1 / x for x in xo["hf"]]
                pa[a] = [x / sum(inv) for x in inv]
        best = None
        sc0, ht0 = m["p"]["score"], m["p"].get("ht") or [0, 0]
        if no_ht:
            HF_SKIP = True
        else:
            HF_SKIP = False
        hf_ok = OUTC[_oc(*ht0)] + "/" + OUTC[_oc(*sc0)]   # tahmini ilk yari ve mac sonu skoruyla ayni IY/MS
        for i, r in enumerate(HF_KEYS):
            if HF_SKIP or r != hf_ok or not hf_real:
                continue
            cons = sum(W[a] * pa[a][i] for a in ags) / tw
            o = xo["hf"][i]
            if o < 1.3 or cons < XK_HF_MIN:                 # dokuz secenekli pazar: tek sonuc nadiren %30'u gecer
                continue
            row = [[round(pa[a][i], 3), int(pa[a][i] >= XK_NEED)] if a in pa else None for a in VOTE_AGENTS]
            ev = cons * o - 1
            row.append([round(ev, 3), int(ev >= -0.08 and not risky)])
            v = sum(x[1] for x in row if x)
            key = (v, cons + bonus)
            if best is None or key > best[0]:
                best = (key, "HF" + r, o, cons, v, row)
        if best:
            cand["hf"].append((best[0], dict(base(m), k=best[1], o=round(best[2], 2), p=round(best[3], 3),
                                            sc=m["p"]["score"], v=best[4], ag=best[5],
                                            os="Nesine")))
        # ilk yari karma: her ajanin ilk yari gol beklentisinden (toplamin %45'i) IY 1-X-2, IY alt/ust, IY KG;
        # secim tahmini ilk yari skoruyla tutarli olmali (karar zinciri). IY 1-X-2'de Nesine orani varsa o kullanilir.
        if not HF_SKIP:
            pi = {}
            for a in ags:
                h1, a1 = lam[a][0] * HALF_F, lam[a][1] * HALF_F
                r3 = _res3(h1, a1)
                e0h, e0a = math.exp(-h1), math.exp(-a1)
                p00 = e0h * e0a
                p_le1 = p00 * (1 + h1 + a1)                       # toplam ilk yari golu <= 1
                pi[a] = {"IY1": r3[0], "IYX": r3[1], "IY2": r3[2], "IYO0.5": 1 - p00, "IYO1.5": 1 - p_le1,
                         "IYU1.5": p_le1, "IYKGV": (1 - e0h) * (1 - e0a), "IYKGY": 1 - (1 - e0h) * (1 - e0a)}
            for k in IYK_KEYS:
                if not wins(k[2:], *ht0):
                    continue
                cons = sum(W[a] * pi[a][k] for a in ags) / tw
                o = cur_odd(m, k)
                if not o or not IYK_O[0] <= o <= IYK_O[1] or cons < 0.30:
                    continue
                fam = IYK_FAM[k]
                row = [[round(pi[a][k], 3), int(pi[a][k] >= IYK_NEED[fam])] if a in pi else None for a in VOTE_AGENTS]
                ev = cons * o - 1
                row.append([round(ev, 3), int(ev >= -0.08 and not risky)])
                v = sum(x[1] for x in row if x)
                cand["iyk"].append(((v, cons * o + bonus), fam,     # surpriz: onaydan sonra getiri (olasilik x oran)
                                    dict(base(m), k=k, o=round(o, 2), p=round(cons, 3),
                                    sc=m["p"]["score"], v=v, ag=row,
                                    os="Nesine")))
        # mac skoru: arsivde daha isabetli cikan kurala gore secilen skor (sk_choice); onay = o skoru en olasi
        # (ya da ilk ikide) goren ajanlar. Diger kuponlardaki secimlerle (PINS / taken) celisen skor secilmez.
        mats = {a: _score_mat(*lam[a]) for a in ags}
        cm = [[sum(W[a] * mats[a][i][j] for a in ags) / tw for j in range(6)] for i in range(6)]
        p1_ = sum(cm[i][j] for i in range(6) for j in range(6) if i > j)
        p2_ = sum(cm[i][j] for i in range(6) for j in range(6) if i < j)
        (ci, cj), rule = sk_choice(cm, m["p"]["score"], p1_, p2_)
        keys_ = list(taken.get(m["id"], [])) + [k_ for t_, k_ in PINS.get(m["id"], []) if t_ == "k"]
        if any(not wins_x(k_, {"hs": ci, "as": cj}) for k_ in keys_ if k_[:2] not in ("HF", "IY", "2Y")):
            (ci, cj), rule = tuple(m["p"]["score"]), "chain"     # diger kuponla celisirse modelin skoru
        if ci > 5 or cj > 5:
            continue
        cons = cm[ci][cj]
        row = []
        for a in VOTE_AGENTS:
            if a not in mats:
                row.append(None)
                continue
            top2 = sorted(((mats[a][i][j], (i, j)) for i in range(6) for j in range(6)), reverse=True)[:2]
            row.append([round(mats[a][ci][cj], 3), int((ci, cj) in [x[1] for x in top2])])
        o = cur_odd(m, f"S{ci}-{cj}")
        if not o:                                       # bu skora bahis sitesinde oran yok
            continue
        row.append([round(cons * o - 1, 3), int(cons * o >= 0.80 and not risky)])     # skor pazarinin payi buyuk: esik dusuk
        v = sum(x[1] for x in row if x)
        est = 0.5 * cons + 0.5 * SK_RATE[rule]          # beklenen isabet: model + arsiv olcumu
        cand["sk"].append(((est + bonus, v), dict(base(m), k=f"S{ci}-{cj}", o=o, p=round(cons, 3),
                                                   sc=[ci, cj], v=v, ag=row, os="Nesine")))
    def hf_mix(rows, n, alt):
        """IY/MS: siradaki en guclu secimler, ama en az `alt` tanesi 1/1 - 2/2 disi (X/1, X/X, X/2, 1/X ...).
        Favori maclarda 1/1 hep en olasi cikar; cesitlilik icin ilk yarisi berabere bitmesi beklenen maclar da girer."""
        fav = lambda x: x[1]["k"] in ("HF1/1", "HF2/2")
        alts = [x for x in rows if not fav(x)][:alt]
        rest = [x for x in rows if x not in alts][:n - len(alts)]
        return alts + rest

    out = {}
    hf_rows = sorted(cand["hf"], key=lambda x: (-x[0][0], -x[0][1]))
    c = hf_mix(hf_rows, XK_N["hf"], XK_ALT["hf"])
    if len(c) >= 2:
        out["hf"] = {"picks": sorted((x[1] for x in c), key=lambda r: r["d"])}
    c = sorted(cand["sk"], key=lambda x: (-x[0][0], -x[0][1]))[:XK_N["sk"]]
    if len(c) >= 2:
        out["sk"] = {"picks": sorted((x[1] for x in c), key=lambda r: r["d"])}
    # IY/MS sistem kuponu: ajanlarin en cok onayladigi 8 IY/MS secimi (en az 3'u 1/1 - 2/2 disi); 5'li tum
    # kombinasyonlar ayri kolondur, en az 5 mac tutarsa kazandirir. Tam 8 uygun mac yoksa kurulmaz (5/8 sabit).
    c = hf_mix(hf_rows, XK_N["hfs"], XK_ALT["hfs"])
    if len(c) == XK_N["hfs"]:
        out["hfs"] = {"k": HFS_K, "picks": sorted((x[1] for x in c), key=lambda r: r["d"])}
    # ilk yari karma: en guclu secimler, her mac bir kez, bir pazardan en fazla yarisi; IY/MS kuponundaki maclar alinmaz
    n_, cap = XK_N["iyk"], -(-XK_N["iyk"] // 2)
    usedm = {x["id"] for x in (out.get("hf") or {}).get("picks", [])}
    sel, fc = [], defaultdict(int)
    rows_ = sorted(cand["iyk"], key=lambda x: (-x[0][0], -x[0][1]))
    # once her pazardan en guclu secim (IY 1-X-2, IY alt/ust, IY KG), sonra siradakiler
    for first in (True, False):
        for key, fam, r in rows_:
            if len(sel) >= n_:
                break
            if r["id"] in usedm or fc[fam] >= (1 if first else cap):
                continue
            sel.append(r)
            usedm.add(r["id"])
            fc[fam] += 1
    if len(sel) >= 3 and len(fc) >= 2:
        out["iyk"] = {"picks": sorted(sel, key=lambda r: r["d"])}
    return out


# ---- Kupon duzeni (cv 4): alti baslik ------------------------------------------------------------
#   1) g    : her analizcinin en guvendigi 3 mac (oran en az 1.70; MS, ilk yari, alt/ust, KG) + ortak kupon
#   2) hf   : ilk yari / mac sonucu 3'er mac + ortak kupon
#   3) iyk  : yalnizca ilk yari (IY 1-X-2, IY alt/ust, IY KG) 3'er mac + ortak kupon
#   4) ou   : alt/ust ve karsilikli gol 3'er mac + ortak kupon
#   5) sys  : ortak sistem kuponu, tum secimlerin toplam orani en az 300 (N mac, N-2'li kolonlar)
#   6) sk / big / ideal : ortak skor kuponu, ortak 35+ karisik kupon ve Analiz365 ideal kuponu (anasayfada)
V4_N = 3
V4_AG_TYPES = ("g", "iyk", "ou")        # IY/MS yalnizca ortak kupon: analizci IY/MS kuponlarinin 74'unden 3'u tuttu
V4_JOINT = ("g", "hf", "iyk", "ou", "sys", "sk", "big", "ideal", "t10", "bo1", "bo2", "bo3", "bo4", "pop", "pop2", "nab")
OU_KEYS = ["O1.5", "U1.5", "O2.5", "U2.5", "O3.5", "U3.5", "KGV", "KGY"]
G_KEYS = [k for k in AG_KEYS if k not in DC_KEYS] + list(IYK_KEYS)
# cv 7 (kullanici kurali): hicbir kuponun toplam orani V7_MIN altinda olmaz, Ozel menusundekiler en az V7_SP.
# Bu sinirin ustunde kalan bilesimlerden tutma ihtimali EN YUKSEK olani secilir. 147 gunluk denemede 3x kuponlarin
# %28'i tuttu (hesap %26); 35x'te secim basina 1.40-2.20 oran, yuksek oranli az maca gore belirgin iyi cikti.
V7_MIN, V7_SP = 3.0, 35.0
# Tek istisna (kullanici secti): ortak Guven kuponu en az 1.80; testte 73 kuponun 39'u tuttu (secim basina oran 1.10+)
V7_G, V7_GO, G_V = 1.80, 1.10, 1
V7_SPK = ("ideal", "t10")              # Ozel menusu
V7_O = (1.40, 2.20)                    # bir secimin orani
V7_EV = ((0.84, 2.20), (0.80, 2.20), (0.80, 2.60))   # (en dusuk olasilik x oran, en yuksek oran): az macta sirayla gevser
V7_P = 0.36                            # bir secimin en dusuk olasiligi
# "Ben Olsam" (kullanici serbest birakti, cifte sans haric): 4 kupon; her biri oran sinirinin ustunde tutma ihtimali en
# yuksek bilesim. 147 gunluk denemede tutan: 1.50+ 2 mac %65, 2.00+ 2 mac %48-55, 3.00+ 3 mac %36, 5.00+ 3-6 mac %23-28.
BO = {"bo1": (1.50, 2, 2), "bo2": (2.00, 2, 2), "bo3": (3.00, 3, 3), "bo4": (5.00, 3, 6)}    # (en az oran, en az / en cok mac)
BO_EV, BO_P = (0.86, 2.50), 0.50       # (olasilik x oran alt siniri, secim basina en yuksek oran), secim basina en dusuk olasilik
OI_LO, OI_P, OI_V = 1.20, 0.20, 1       # Ilk Yari ve Alt/Ust: secim orani 1.20+ (toplam yine V7_MIN+); analizci kuponu ancak tutma ihtimali >= OI_P ise
V7_NMAX = 9                            # ozel kuponda en cok mac
V6_GATE = 0.50                         # sistem kuponunun en dusuk tutma ihtimali
V6_SLOTS = ("bo1", "bo2", "bo3", "bo4", "ideal", "t10", "g", "iyk", "ou", "sys")   # IY/MS, skor ve populer kuponlar artik kurulmaz
V4_KEYS = {"g": G_KEYS, "hf": ["HF" + r for r in HF_KEYS], "iyk": list(IYK_KEYS), "ou": OU_KEYS}
# sistem kuponu: 3.00+ oranli maclarin yalnizca %28'i geldi; 1.60-2.10 araliginda %61'i. 3/6: 66 denemenin %85'i tuttu (hesap %75),
# yarisi kar etti (4+ mac gelince); tam 3 mac gelirse yatirilanin yaklasik dortte biri doner.
SYS_O = (1.60, 2.10)                   # bir macin orani
SYS_KN = (3, 6)                        # 6 macin en az 3'u (3'lu 20 kolon)
SYS_V = 6                              # kural surumu: degisince baslamamis sistem kuponu yeniden kurulur
PURGE_ID = "2026-12-21d"               # bu etiketle bir kez: baslamamis eski kuralli kuponlar kalkar (sonuclananlar durur)
EURO_DAY = "2026-12-17"                # Avrupa Maclari Ozel Kuponu bu gun icin (Turkiye tarihi) bir kez kurulur
IDEAL_N = 4                            # Analiz365 ideal kuponu: bes (yoksa dort) ajanin onayladigi en guvenilir 4 secim


def v4_family(k):
    if k[:2] == "HF":
        return "hf"
    if k[:2] == "IY":
        return "iy" + IYK_FAM.get(k, "ms")
    return mk_family(k)


def v4_markets(m):
    """Bir mac icin analizcilerin tum pazarlardaki olasiliklari, oranlar ve oran kaynaklari.
    Doner: {"P": {ajan: {secenek: p}}, "O": {secenek: oran}, "S": {secenek: kaynak}, "sc": {ajan: tahmini skor}}"""
    lam = {}
    pv = agent_probs(m, lam)
    P = {}
    for a, v in pv.items():
        d = dict(v)
        if a in lam:
            h1, a1 = lam[a][0] * HALF_F, lam[a][1] * HALF_F
            r3 = _res3(h1, a1)
            e0h, e0a = math.exp(-h1), math.exp(-a1)
            p00 = e0h * e0a
            ple1 = p00 * (1 + h1 + a1)
            kgv = (1 - e0h) * (1 - e0a)
            d.update({"IY1": r3[0], "IYX": r3[1], "IY2": r3[2], "IYO0.5": 1 - p00, "IYO1.5": 1 - ple1,
                      "IYU1.5": ple1, "IYKGV": kgv, "IYKGY": 1 - kgv})
            hf = half_probs(lam[a][0], lam[a][1], HALF_F)[1]
            for i, r in enumerate(HF_KEYS):
                d["HF" + r] = hf[i]
        P[a] = d
    O, S = {}, {}
    for k in list(AG_KEYS) + list(IYK_KEYS) + ["HF" + r for r in HF_KEYS]:
        if k[:2] in ("IY", "HF") and no_half(m["lg"]):
            continue
        o = cur_odd(m, k)                            # gercek orani olmayan secenek kupona giremez (model orani kullanilmaz)
        if o:
            O[k], S[k] = o, odd_src(m, k)
    sc = {a: agent_score(lam[a], m["id"], a) for a in lam}
    return {"P": P, "O": O, "S": S, "sc": sc}


def v4_ok_score(k, sc, ht=None):
    """Secenek tahmini skorla celisiyor mu? IY secenekleri ilk yari skoruyla (verilmisse), IY/MS kontrol edilmez."""
    if k[:2] == "HF":
        return True
    if k[:2] == "IY":
        return ht is None or wins(k[2:], *ht)
    return wins(k, *sc)


def v4_pick(rows, n, alt_hf=False):
    """rows: [(siralama, olasilik, secenek, oran, mac, ...)] guclu basta. Her mac bir kez, bir pazardan en fazla
    n-1 (karisik); IY/MS'de en az bir secim 1/1 - 2/2 disi."""
    cap, out, fc, seen = max(1, n - 1), [], defaultdict(int), set()
    if alt_hf:
        alt = next((r for r in rows if r[2] not in ("HF1/1", "HF2/2")), None)
        if alt:
            out.append(alt)
            seen.add(alt[4]["id"])
    for r in rows:
        if len(out) >= n:
            break
        if r[4]["id"] in seen:
            continue
        f = v4_family(r[2])
        if not alt_hf and fc[f] >= cap:
            continue
        out.append(r)
        seen.add(r[4]["id"])
        fc[f] += 1
    return out if len(out) >= n else []


def v7_need(o):
    """Bir analizcinin secimi onaylamasi icin gereken olasilik: %60 ya da oranin gerektirdigi (0.92 / oran)."""
    return min(0.60, 0.92 / o)


def v7_votes(state):
    """Bekleyen cv 7 kuponlarinda onaylari v7_need ile yeniden sayar (olasiliklar ve secimler degismez)."""
    # ayni kuponlarin ikinci kopyasi (21.12.2026) kalkar
    b_, d_ = state["coupons"].get("2026-12-21b"), state["coupons"].get("2026-12-21d")
    if b_ and d_ and b_.get("cv") == 7 and d_.get("cv") == 7:
        del state["coupons"]["2026-12-21b"]
        state.get("arch", {}).pop("2026-12-21b", None)
    for c in state["coupons"].values():
        if c.get("cv") != 7:
            continue
        for t in ("ideal", "t10", "g", "ou", "iyk", "bo1", "bo2", "bo3", "bo4"):
            for x in (c.get(t) or {}).get("picks", []):
                if x.get("ok") is None and x.get("ag"):
                    x["ag"] = [[a[0], int(a[0] >= v7_need(x["o"]))] if a else a for a in x["ag"][:-1]] + x["ag"][-1:]
                    x["v"] = sum(a[1] for a in x["ag"] if a)


# 4.921 maclik geriye donuk denemenin iki yarisinda da hesaplanandan az gelen secenekler: (1.40 alti, 1.40-1.70, 1.70+ oranda) carpan.
# Ornek: KG Yok 1.40-1.70 oranda hesap %55, gerceklesen %50.
P_CAL = {"KGY": (0.80, 0.92, 0.95), "IY2": (0.89, 0.89, 0.83), "IYKGY": (0.92, 0.92, 0.92), "U2.5": (0.92, 0.93, 1.0), "U1.5": (0.83, 0.83, 0.83)}


CAL = os.path.join(ROOT, "data", "cal.json")
CAL_F = [None]                         # haftalik otomatik carpanlar {"secenek|dilim": carpan} (extra.cal_update); yoksa P_CAL


def p_cal(k, o):
    if CAL_F[0] is not None:
        return CAL_F[0].get(f"{k}|{XT.cal_bin(o)}", 1)
    return P_CAL.get(k, (1, 1, 1))[XT.cal_bin(o)]


def v6_cands(MK, keys, a=None, avoid=(), ev=V7_EV[0], lo=V7_O[0]):
    """Bir kupon icin tum adaylar (macta birden cok secenek olabilir): gercek oranli, orani V7_O icinde, tahmini skorla celismeyen.
    a: bir analizci; yalnizca kendisinin de en az ortak karar kadar inandigi secenekler (Rifki: getirisi en iyi olanlar)."""
    out = []
    for m, mk in MK:
        P, O = mk["P"], mk["O"]
        if m["id"] in avoid or m["lg"] == "fifa.friendly" or m.get("src") == "model" or "mk" not in P or len(P) < 3:
            continue
        if a and a != "vr" and a not in P:
            continue
        for k, (_, p_) in v4_probs(mk).items():
            o = O[k]
            raw, p_ = p_, p_ * p_cal(k, o)
            if k not in keys or k in DC_KEYS or not lo <= o <= ev[1] or p_ < V7_P or p_ * o < ev[0] or not v4_ok_score(k, m["p"]["score"], m["p"].get("ht")):
                continue
            if a and a != "vr" and P[a][k] < raw - 0.05:
                continue
            row = [[round(P[x][k], 3), int(P[x][k] >= v7_need(o))] if x in P else None for x in VOTE_AGENTS]
            row.append([round(p_ * o - 1, 3), int(p_ * o - 1 >= -0.08)])
            out.append((p_ * o, p_, k, o, m, sum(x[1] for x in row if x), row))
    return out


def v7_take(rows, used=None, cap=1, seen=None, target=V7_MIN, pmin=0):
    """3 ayri mac: toplam orani >= target olan ucluler icinde tutma ihtimali en yuksek olan (yoksa None).
    seen: kurulmus kuponlarin mac kumeleri; yeni kupon hicbiriyle birden fazla ortak mac tasimaz."""
    used = used if used is not None else {}
    bins = defaultdict(list)                         # her oran diliminden en olasi secenekler
    for x in rows:
        if used.get(x[4]["id"], 0) < cap:
            bins[int(x[3] * 20)].append(x)
    c = [x for v in bins.values() for x in sorted(v, key=lambda x: -x[1])[:7]]
    best = None
    for i, x in enumerate(c):
        for j in range(i + 1, len(c)):
            y = c[j]
            if x[4]["id"] == y[4]["id"]:
                continue
            p2, o2 = x[1] * y[1], x[3] * y[3]
            for z in c[j + 1:]:
                p = p2 * z[1]
                if (best and p <= best[0]) or o2 * z[3] < target or z[4]["id"] in (x[4]["id"], y[4]["id"]):
                    continue
                t_ = {x[4]["id"], y[4]["id"], z[4]["id"]}
                if not any(len(t_ & q) > 1 for q in seen or ()):
                    best = (p, (x, y, z))
    if not best or best[0] < pmin:
        return None
    for x in best[1]:
        used[x[4]["id"]] = used.get(x[4]["id"], 0) + 1
    if seen is not None:
        seen.append({x[4]["id"] for x in best[1]})
    return sorted(best[1], key=lambda x: x[4]["d"])


def v7_special(rows, target=V7_SP, nmax=V7_NMAX, avoid=(), nmin=3):
    """Ozel kupon: toplam orani >= target olan, 3-nmax ayri maclik bilesimlerden tutma ihtimali en yuksek olan.
    Sirt cantasi cozumu: her mactan en fazla bir secenek; durum = (mac sayisi, log oran), deger = log olasilik."""
    tgt = math.ceil(math.log(target) * 100)
    by = defaultdict(list)
    for x in sorted(rows, key=lambda x: -x[0])[:160]:
        if x[4]["id"] not in avoid:
            by[x[4]["id"]].append(x)
    st = {(0, 0): (0.0, ())}
    for opts in by.values():
        new = dict(st)
        for (n, b), (lp, pk) in st.items():
            if n >= nmax:
                continue
            for x in opts:
                key = (n + 1, min(tgt, b + int(math.log(x[3]) * 100)))       # asagi yuvarlanir: gercek oran sinirin altina dusmez
                q = lp + math.log(x[1])
                if key not in new or q > new[key][0]:
                    new[key] = (q, pk + (x,))
        st = new
    r = [v for (n, b), v in st.items() if b >= tgt and n >= nmin]
    return sorted(max(r, key=lambda v: v[0])[1], key=lambda x: x[4]["d"]) if r else None


def top10_ids(pool):
    """Top 10 sayfasindaki (cok oynanan / cok bahis yatirilan) ve iddaa'da en cok oynanan maclar."""
    hot = cache_read(os.path.join(ROOT, "data", "hot.json")) or {}
    ids = {r["id"] for n, x in (hot.get("l") or {}).items() if n != "bask" for r in x.get("r") or [] if r.get("id")}
    return ids | {m["id"] for m in sorted((m for m in pool if m.get("pc")), key=lambda m: -m["pc"])[:20]}


def v5_rec(base, x, S, joint=True):
    _, p_, k, o, m, v, row = x
    r = dict(base(m), k=k, o=round(o, 2), p=round(p_, 3), sc=m["p"]["score"])
    if joint:
        r.update(v=v, ag=row)
    if S[m["id"]].get(k):
        r["os"] = S[m["id"]][k]
    return r


def v4_joint_rows(MK, keys, lo, hi, avoid=()):
    """Ortak karar: her macta, ortak olasiligi en yuksek ve tahmini skorla (IY'de ilk yari skoruyla) celismeyen
    secenek. Onay: olasiligi orandan beklenenden (0.92 / oran) yuksek olan analizciler + Rifki (getiri -%5 ustu).
    Doner: [(onay, ortak olasilik, secenek, oran, mac, ajan satiri)] - onay, sonra olasilik sirasiyla."""
    rows = []
    for m, mk in MK:
        if m["id"] in avoid or m["lg"] == "fifa.friendly":
            continue
        P, O = mk["P"], mk["O"]
        ags = [a for a in VOTE_AGENTS if a in P]
        if len(ags) < 3:
            continue
        best = None
        for k in keys:
            o = O.get(k)
            if not o or not lo <= o <= hi or not v4_ok_score(k, m["p"]["score"], m["p"].get("ht")):
                continue
            if any(k not in P[a] for a in ags):
                continue
            tw = sum(AG_W.get(a, 1.0) for a in ags)
            cons = sum(AG_W.get(a, 1.0) * P[a][k] for a in ags) / tw
            need = max(0.30, 0.92 / o)
            row = [[round(P[a][k], 3), int(P[a][k] >= need)] if a in P else None for a in VOTE_AGENTS]
            ev = cons * o - 1
            row.append([round(ev, 3), int(ev >= -0.05 and m.get("src") != "model")])
            v = sum(x[1] for x in row if x)
            if best is None or cons > best[1]:       # once olasilik (onay yalnizca gosterilir)
                best = (v, cons, k, o, m, row)
        if best:
            rows.append(best)
    rows.sort(key=lambda x: (-x[0], -x[1]))
    return rows


def v4_rec(base, x, src=None):
    v, cons, k, o, m, row = x[:6]
    r = dict(base(m), k=k, o=round(o, 2), p=round(cons, 3), sc=m["p"]["score"], v=v, ag=row)
    if src:
        r["os"] = src
    return r


def v4_agent_rec(base, x, src=None):
    _, pr, k, o, m = x[:5]
    r = dict(base(m), k=k, o=round(o, 2), p=round(pr, 3), sc=m["p"]["score"])
    if src:
        r["os"] = src
    return r


def v4_probs(mk):
    """{secenek: (siralama olasiligi, ortak olasilik)}; siralama: ajanlarin ortak olasiligi ile piyasaninkinin ortalamasi."""
    P = mk["P"]
    ags = [a for a in VOTE_AGENTS if a in P]
    tw = sum(AG_W.get(a, 1.0) for a in ags)
    out = {}
    for k in mk["O"]:
        if ags and all(k in P[a] for a in ags):
            c = sum(AG_W.get(a, 1.0) * P[a][k] for a in ags) / tw
            out[k] = ((c + P["mk"][k]) / 2 if "mk" in P else c, c)
    return out


def v4_system(MK, base, avoid=()):
    """Sistem kuponu (SYS_KN): orani SYS_O icinde, tahmini skorla celismeyen, olasilik x orani en iyi maclar.
    Tutma ihtimali V6_GATE altindaysa ya da yeterli mac yoksa kupon kurulmaz."""
    k_, n_ = SYS_KN
    best = {}
    for x in v6_cands(MK, G_KEYS, None, avoid, (0.84, SYS_O[1]), SYS_O[0]):
        if x[4]["id"] not in best or x[0] > best[x[4]["id"]][0]:
            best[x[4]["id"]] = x
    got = sorted(best.values(), key=lambda x: -x[0])[:n_]
    if len(got) < n_:
        return None
    d = [1.0]                                        # d[i]: tam i secimin tutma ihtimali
    for x in got:
        d = [(d[i] * (1 - x[1]) if i < len(d) else 0) + (d[i - 1] * x[1] if i else 0) for i in range(len(d) + 1)]
    pw = sum(d[k_:])
    if pw < V6_GATE:
        return None
    back = math.prod(sorted(x[3] for x in got)[:k_]) / math.comb(n_, k_)                 # tam k mac tutarsa en az geri odeme
    S = {m["id"]: mk["S"] for m, mk in MK}
    return {"k": k_, "sv": SYS_V, "pw": round(pw, 3), "mn": round(back, 2),
            "picks": [v5_rec(base, x, S) for x in sorted(got, key=lambda x: x[4]["d"])]}


def euro_coupon(matches, base, day):
    """Avrupa Maclari Ozel Kuponu: o gunun (Turkiye saati) tum UEFA kupa maclari; her macta gercek orani olan secenekler
    (mac sonucu, alt/ust, karsilikli gol) icinde gelme olasiligi en yuksek olan. Cifte sans yok."""
    got = []
    for m in matches:
        if not m["lg"].startswith("uefa.") or (pdate(m["d"]) + timedelta(hours=3)).strftime("%Y-%m-%d") != day \
                or pdate(m["d"]) < NOW + timedelta(minutes=5):
            continue
        mk = v4_markets(m)
        c = [(p_, k) for k, (p_, _) in v4_probs(mk).items() if k in AG_KEYS and k not in DC_KEYS]
        if not c:
            print(f"   Avrupa kuponu: {m['h']} - {m['a']} gercek orani yok, atlandi", flush=True)
            continue
        p_, k = max(c)
        got.append(dict(base(m), k=k, o=round(mk["O"][k], 2), p=round(p_, 3), sc=m["p"]["score"], eu=1, os=mk["S"].get(k)))
    if len(got) < 2:
        return None
    return {"day": day, "pa": round(math.prod(x["p"] for x in got), 5), "picks": sorted(got, key=lambda x: (x["d"], -x["p"]))}


# ---- Cok oynanan / cok bahis yatirilan maclar ---------------------------------------------------
#   pop  = "Cok Oynanan Maclar": iddaa.com'un resmi oynanma yuzdesi ile Nesine populer kuponlarindaki oyuncu sayisina
#          gore en cok oynanan 5 mac; secenek, iddaa.com ve Bilyoner'de o macta en cok oynanan secenektir.
#   pop2 = "Cok Bahis Yatirilan Maclar": bet365, Nesine, Bilyoner ve iddaa mac basina yatirilan parayi yayinlamaz.
#          Yatirilan parayi acikca yayinlayan bahis borsasi Smarkets'in mac sonucu hacmi kullanilir (ulasilamazsa
#          Polymarket); en yuksek hacimli 5 macta secenegi Analiz365 heyeti belirler (cifte sans yok).
NES_POP_URL = "https://pc.nesine.com/v1/PopularCoupons?eventCount={}"
POP_N = 5
POP_V = 2                              # kural surumu: degisince guncel donemdeki pop / pop2 kuponlari yeniden kurulur
POP_OMAX = 4.0
_nes_pop = [None]


def nes_popular():
    """Doner: {"pick": {(nesine kodu, secenek): {"n": oyuncu, "o": oran}}, "match": {nesine kodu: oyuncu}}."""
    if _nes_pop[0] is not None:
        return _nes_pop[0]
    path = os.path.join(CACHE, "nespop.json")
    c = cache_read(path)
    if c and time.time() - c.get("ts", 0) < NES_TTL[1]:
        _nes_pop[0] = c["v"]
        return c["v"]
    cps = {}
    for n in range(0, 6):
        try:
            req = urllib.request.Request(NES_POP_URL.format(n), headers={
                "User-Agent": FM_UA, "Accept": "application/json", "Accept-Encoding": "gzip",
                "Referer": "https://www.nesine.com/", "Origin": "https://www.nesine.com"})
            with urllib.request.urlopen(req, timeout=25) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
            for cp in (json.loads(raw.decode("utf-8")) or {}).get("d") or []:
                if cp.get("couponHash"):
                    cps[cp["couponHash"]] = cp
        except Exception as ex:
            print(f"   Nesine populer kuponlar ({n}) okunamadi: {ex}", flush=True)
    pick, match = {}, defaultdict(int)
    for cp in cps.values():
        cnt = int(cp.get("count") or 0)
        for e in cp.get("events") or []:
            if e.get("sportId") != 1 or not e.get("code"):
                continue
            match[str(e["code"])] += cnt
            for oc in e.get("outcomes") or []:
                k = pop_key(e.get("marketName") or "", oc.get("name") or "", e.get("specialOddsValue"))
                if not k:
                    continue
                try:
                    o = float(str(oc.get("odd") or "0").replace(".", "").replace(",", "."))
                except ValueError:
                    o = 0
                key = f"{e['code']}|{k}"
                x = pick.setdefault(key, {"n": 0, "o": o})
                x["n"] += cnt
    v = {"pick": pick, "match": dict(match), "cp": len(cps)}
    cache_write(path, {"ts": time.time(), "v": v})
    _nes_pop[0] = v
    return v


def pop_key(mn, on, sov):
    """Nesine pazar / secenek adi -> sitenin secenek kodu (sonuclandirilabilen pazarlar; digerleri None)."""
    mn, on = mn.strip(), on.strip()
    sv = lambda: ("%.1f" % float(sov)) if sov else None
    if mn == "Maç Sonucu" and on in ("1", "X", "2"):
        return on
    if mn == "Çifte Şans":
        return {"1-X": "1X", "1X": "1X", "1-2": "12", "12": "12", "X-2": "X2", "X2": "X2"}.get(on.replace(" ", ""))
    if mn in ("Karşılıklı Gol", "Karşılıklı Gol Var/Yok"):
        return {"Var": "KGV", "Yok": "KGY"}.get(on)
    if mn in ("Toplam Gol", "Alt/Üst") or re.fullmatch(r"(Toplam Gol|Alt/Üst) ?\(?[\d,\.]+\)?", mn):
        m_ = re.search(r"(Üst|Alt)", on)
        if m_ and sv() in ("1.5", "2.5", "3.5"):
            return ("O" if m_.group(1) == "Üst" else "U") + sv()
    if mn in ("1. Yarı Sonucu", "İlk Yarı Sonucu", "1.Y Sonucu") and on in ("1", "X", "2"):
        return "IY" + on
    if mn == "İlk Yarı/Maç Sonucu" and re.fullmatch(r"[1X2]/[1X2]", on):
        return "HF" + on
    if mn in ("1.Y Gol", "1. Yarı Gol", "İlk Yarı Alt/Üst"):
        m_ = re.search(r"(Üst|Alt)", on)
        if m_ and sv() in ("0.5", "1.5"):
            k = ("IYO" if m_.group(1) == "Üst" else "IYU") + sv()
            return k if k in IYK_KEYS else None
    if mn in ("1. Yarı Karşılıklı Gol", "İlk Yarı Karşılıklı Gol"):
        return {"Var": "IYKGV", "Yok": "IYKGY"}.get(on)
    return None


SMK = "https://api.smarkets.com/v3/"
POLY = "https://gamma-api.polymarket.com/events?tag_slug=soccer&closed=false&limit=100&order=volume24hr&ascending=false"
_money = [None]


def money_volumes():
    """Onumuzdeki 48 saatin maclarinda yatirilan para: [{"t", "h", "a", "o": hacim, "cur": "£" | "$"}]."""
    if _money[0] is not None:
        return _money[0]

    def get_(u):
        req = urllib.request.Request(u, headers={"User-Agent": FM_UA, "Accept": "application/json", "Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8"))

    out, lim = [], NOW + timedelta(hours=48)
    try:
        ev, u = [], (SMK + "events/?type_domain=football&type=football_match&state=upcoming&sort=start_datetime,id&limit=100"
                     "&start_datetime_max=" + lim.strftime("%Y-%m-%dT%H:%M:%SZ"))
        while u and len(ev) < 800:
            d = get_(u)
            ev += d.get("events") or []
            n = (d.get("pagination") or {}).get("next_page")
            u = SMK + "events/" + n if n and d.get("events") else None
        mk = {}
        for i in range(0, len(ev), 40):
            ids = ",".join(e["id"] for e in ev[i:i + 40])
            for m in get_(SMK + f"events/{ids}/markets/?limit_by_event=3&sort=event_id,display_order").get("markets") or []:
                if (m.get("market_type") or {}).get("name") == "WINNER_3_WAY" and m["name"] == "Full-time result":
                    mk[m["event_id"]] = m["id"]
        vol, ids = {}, list(mk.values())
        for i in range(0, len(ids), 80):
            for v in get_(SMK + "markets/" + ",".join(ids[i:i + 80]) + "/volumes/").get("volumes") or []:
                vol[v["market_id"]] = v.get("volume") or 0
        for e in ev:
            v, nm = vol.get(mk.get(e["id"])), e["name"].split(" vs ")
            if v and len(nm) == 2:
                out.append({"t": int(pdate(e["start_datetime"][:16] + "Z").timestamp()), "h": nm[0], "a": nm[1], "o": v, "cur": "£"})
    except Exception as ex:
        print("   Smarkets hacimleri okunamadi:", ex, flush=True)
        out = []
    if len(out) < 5:
        try:
            out = []
            for e in get_(POLY):
                nm = re.split(r" vs\.? ", e.get("title") or "")
                if len(nm) == 2 and " - " not in nm[1] and e.get("startTime") and e.get("volume"):
                    out.append({"t": int(pdate(e["startTime"][:16] + "Z").timestamp()), "h": nm[0], "a": nm[1],
                                "o": float(e["volume"]), "cur": "$"})
        except Exception as ex:
            print("   Polymarket hacimleri okunamadi:", ex, flush=True)
    print(f"   Bahis hacmi: {len(out)} mac ({out[0]['cur'] if out else '-'})", flush=True)
    _money[0] = out
    return out


#   nab = "Nabiz": dunya genelinde en cok bahis alan 5 mac, futbol ve basketbol (NBA) birlikte. Iki sporu ayni para
#         biriminde ve tum dunyadan gelen islemlerle yayinlayan tek acik kaynak Polymarket'tir: siralama mac sonucu
#         pazarlarinin hacmine gore, secenek ise o macta en cok para yatirilan taraftir (alis islemleri).
_bbm = []                              # basketbol maclari (molla() doldurur)
GAMMA = "https://gamma-api.polymarket.com/events?closed=false&limit=100&order=volume&ascending=false"
PM_TRADES = "https://data-api.polymarket.com/v2/trades?side=BUY&limit=500&condition="


def pulse_coupon(MK, base, avoid=()):
    """Nabiz kuponu: {"picks": [...]} ya da None (veri yoksa ya da 5 mac cikmazsa)."""
    def get_(u):
        req = urllib.request.Request(u, headers={"User-Agent": FM_UA, "Accept": "application/json", "Accept-Encoding": "gzip"})
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8"))

    t0, t1 = NOW + timedelta(minutes=20), NOW + timedelta(hours=48)
    evs = {"soccer": [], "basketball": []}
    for tag in evs:
        for off in (0, 100, 200):
            rows = get_(f"{GAMMA}&tag_slug={tag}&offset={off}&end_date_min={NOW.strftime('%Y-%m-%dT%H:%M:%SZ')}") or []
            for e in rows:
                nm = re.split(r" vs\.? ", e.get("title") or "")
                if len(nm) != 2 or " - " in nm[1] or not e.get("startTime"):
                    continue
                mk = [m for m in e.get("markets") or [] if m.get("sportsMarketType") == "moneyline" and m.get("conditionId")]
                vol = sum(float(m.get("volume") or 0) for m in mk)
                if mk and vol > 0:
                    evs[tag].append({"t": int(pdate(e["startTime"][:16] + "Z").timestamp()), "h": nm[0], "a": nm[1],
                                     "o": vol, "mk": mk})
            if len(rows) < 100:
                break

    def bought(cond):
        """Bir pazarda secenek basina yatirilan para (alis islemleri, en yeni 10 bin islem)."""
        out, cur = defaultdict(float), None
        for _ in range(20):
            d = get_(PM_TRADES + cond + ("&cursor=" + urllib.parse.quote(cur) if cur else ""))
            for x in d.get("data") or []:
                out[x["outcome"]] += x["size"] * x["price"]
            cur = (d.get("pagination") or {}).get("next_cursor")
            if not cur:
                break
        return out

    hot = []
    for m, mk in MK:
        if m["id"] in avoid or not t0 < pdate(m["d"]) <= t1:
            continue
        b = base(m)
        e = nes_find(evs["soccer"], pdate(m["d"]), [b["hn"]], [b["an"]], full=True)
        if e:
            hot.append((e["o"], e, m, b, False))
    for m in _bbm:
        if m["id"] in avoid or not t0 < pdate(m["d"]) <= t1:
            continue
        b = {k: m[k] for k in ("id", "lg", "d", "h", "a", "hn", "an")}
        e = nes_find(evs["basketball"], pdate(m["d"]), [b["an"]], [b["hn"]], full=True) or \
            nes_find(evs["basketball"], pdate(m["d"]), [b["hn"]], [b["an"]], full=True)
        if e:
            hot.append((e["o"], e, m, b, True))
    sel = []
    for vol, e, m, b, bb in sorted(hot, key=lambda x: -x[0]):
        side = lambda n: "1" if name_sim(n, b["hn"]) >= name_sim(n, b["an"]) else "2"
        amt = defaultdict(float)
        try:
            if bb:
                for n, v in bought(e["mk"][0]["conditionId"]).items():
                    amt[side(n)] += v
            else:
                for x in e["mk"]:                        # futbolda her sonuc ayri Evet / Hayir pazaridir
                    n = x.get("groupItemTitle") or ""
                    amt["X" if n.startswith("Draw") else side(n)] += bought(x["conditionId"]).get("Yes", 0)
        except Exception as ex:
            print("   Nabiz: islem verisi okunamadi:", b["hn"], b["an"], ex, flush=True)
            continue
        if not sum(amt.values()):
            continue
        k = max(amt, key=lambda x: amt[x])
        o = cur_odd(m, k)
        if not o or o < 1.05:                            # gercek site orani yoksa kupona girmez
            continue
        sel.append(dict(b, k=k, o=round(o, 2), os=odd_src(m, k), vol=int(sum(amt.values())), vc="$", vb=1,
                        vs=round(100 * amt[k] / sum(amt.values()))))
        if len(sel) >= POP_N:
            break
    print(f"   Nabiz: {len(hot)} eslesen mac, {len(sel)} secim", flush=True)
    return {"picks": sorted(sel, key=lambda r: r["d"])} if len(sel) >= POP_N else None


def pop_coupons(MK, base, avoid=()):
    """{"pop": cok oynanan maclar, "pop2": cok bahis yatirilan maclar} (veri yoksa o kupon kurulmaz)."""
    NP = nes_popular()
    t0 = (NOW + timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%MZ")
    use_ = [(m, mk) for m, mk in MK if m["id"] not in avoid and m["d"] > t0]
    out = {}
    # 1) en cok oynanan maclar: iki kaynagin paylari toplanir; secenek = kalabaligin o macta en cok oynadigi
    bym = {m["nc"]: (m, mk) for m, mk in use_ if m.get("nc")}
    tp = sum(m.get("pc") or 0 for m, _ in bym.values()) or 1
    tn = sum(NP["match"].get(c, 0) for c in bym) or 1
    heat = lambda c: (bym[c][0].get("pc") or 0) / tp + NP["match"].get(c, 0) / tn
    sel = []
    for c in sorted((c for c in bym if heat(c) > 0), key=heat, reverse=True):
        m, mk = bym[c]
        pl = m.get("pk") or {k.split("|", 1)[1]: x["n"] for k, x in NP["pick"].items() if k.split("|", 1)[0] == c}
        ks = [k for k in pl if mk["O"].get(k) and 1.10 <= mk["O"][k] <= POP_OMAX]
        if not ks:
            continue
        k = max(ks, key=lambda k: pl[k])
        sel.append(dict(base(m), k=k, o=round(mk["O"][k], 2), p=round(pop_cons(mk, k), 3), sc=m["p"]["score"], os=mk["S"][k],
                        **({"pc": m["pc"]} if m.get("pc") else {"n": NP["match"].get(c, 0)})))
        if len(sel) >= POP_N:
            break
    if len(sel) >= POP_N:
        out["pop"] = {"pv": POP_V, "picks": sorted(sel, key=lambda r: r["d"])}
    # 2) en cok bahis yatirilan maclar
    vol, hot = money_volumes(), []
    for m, mk in use_:
        b_ = base(m)
        e = nes_find(vol, pdate(m["d"]), [b_["hn"]], [b_["an"]], full=True) if vol else None
        if e:
            hot.append((e["o"], e["cur"], m, mk))
    sel = []
    for v, cur, m, mk in sorted(hot, key=lambda x: -x[0]):
        rows = v4_joint_rows([(m, mk)], G_KEYS, 1.20, 3.40)
        if rows:
            sel.append(dict(v4_rec(base, rows[0], mk["S"].get(rows[0][2])), vol=int(v), vc=cur))
        if len(sel) >= POP_N:
            break
    if len(sel) >= POP_N:
        out["pop2"] = {"pv": POP_V, "picks": sorted(sel, key=lambda r: r["d"])}
    return out


def pop_cons(mk, k):
    ags = [a for a in VOTE_AGENTS if k in mk["P"].get(a, {})]
    if not ags:
        return 0.0
    return sum(AG_W.get(a, 1.0) * mk["P"][a][k] for a in ags) / sum(AG_W.get(a, 1.0) for a in ags)


def v4_build(pool, base, slots, cur=None, avoid=None):
    """Istenen bos kupon yuvalarini kurar. slots: ["g", "ac:fn:g", ...]; avoid: {yuva: mac kimlikleri}.
    Doner: {yuva: kupon} (kurulamayan yuva yer almaz)."""
    avoid = avoid or {}
    MK = [(m, v4_markets(m)) for m in pool]
    S = {m["id"]: mk["S"] for m, mk in MK}
    out = {}
    ex = None
    # ayni mac en fazla iki kuponda: bekleyen kuponlardaki maclar da sayilir
    ujt, uac = Counter(), {t_: Counter() for t_ in V4_AG_TYPES}
    for t_ in ("g", "hf", "iyk", "ou"):
        ujt.update(x["id"] for x in ((cur or {}).get(t_) or {}).get("picks", []))
    for o_ in ((cur or {}).get("ac") or {}).values():
        for t_ in V4_AG_TYPES:
            uac[t_].update(x["id"] for x in o_.get(t_) or [])
    seen = [{x["id"] for x in ((cur or {}).get(t_) or {}).get("picks", [])} for t_ in ("g", "iyk", "ou")]
    seen += [{x["id"] for x in o_.get(t_) or []} for o_ in ((cur or {}).get("ac") or {}).values() for t_ in V4_AG_TYPES]
    hot_ = top10_ids(pool) if "t10" in slots else set()
    order = {"bo1": 0, "bo2": 0, "bo3": 0, "bo4": 0, "t10": 1, "ideal": 2, "g": 3, "ou": 4, "iyk": 4}
    turn = lambda x: (AGENTS.index(x.split(":")[1]) + NOW.toordinal()) % len(AGENTS) if x.startswith("ac:") else 0   # ilk secen her gun degisir
    for sl in sorted(slots, key=lambda x: (order.get(x, 6), turn(x), x)):
        av = set(avoid.get(sl, ()))
        if sl.startswith("ac:"):
            _, a, typ = sl.split(":")
            busy = {i_ for i_, c_ in (sum(uac.values(), Counter()) + Counter(ujt)).items() if c_ >= 4}
            lo_, pm_ = (V7_O[0], 0) if typ == "g" else (OI_LO, OI_P)
            sel = next(filter(None, (v7_take(v6_cands(MK, V4_KEYS[typ], a, av | busy, ev, lo_), uac[typ], cap=2, seen=seen, pmin=pm_) for ev in V7_EV)), None)
            if sel:
                out[sl] = [v5_rec(base, x, S, False) for x in sel]
        elif sl in V7_SPK:
            pk_ = MK if sl != "t10" else [(m, mk) for m, mk in MK if m["id"] in hot_]
            oth = {x["id"] for t_ in V7_SPK if t_ != sl for x in (out.get(t_) or (cur or {}).get(t_) or {}).get("picks", [])}
            sel = None                                                          # iki ozel kupon olabildigince ayri maclardan
            for ev, no in [(ev, oth) for ev in V7_EV] + [(ev, ()) for ev in V7_EV]:
                sel = sel or v7_special(v6_cands(pk_, V4_KEYS["g"], None, av, ev), avoid=no)
            if sel:
                out[sl] = {"picks": [v5_rec(base, x, S) for x in sel]}
        elif sl in BO:
            tg_, n0, n1 = BO[sl]
            ubo = Counter(x["id"] for t_ in BO for x in (out.get(t_) or (cur or {}).get(t_) or {}).get("picks", []))
            rows_ = [x for x in v6_cands(MK, G_KEYS, None, av, BO_EV, 1.05) if x[1] >= BO_P]
            sel = v7_special(rows_, tg_, n1, {i_ for i_, n_ in ubo.items() if n_ >= 2}, n0)   # ayni mac en fazla iki kuponda
            if sel:
                out[sl] = {"picks": [v5_rec(base, x, S) for x in sel]}
        elif sl == "g":
            sel = next(filter(None, (v7_take(v6_cands(MK, G_KEYS, None, av, ev, V7_GO), ujt, seen=seen, target=V7_G) for ev in V7_EV)), None)
            if sel:
                out[sl] = {"gv": G_V, "picks": [v5_rec(base, x, S) for x in sel]}
        elif sl in ("ou", "iyk"):
            sel = next(filter(None, (v7_take(v6_cands(MK, V4_KEYS[sl], None, av, ev, OI_LO), ujt, cap=2, seen=seen) for ev in V7_EV)), None)
            if sel:
                out[sl] = {"picks": [v5_rec(base, x, S) for x in sel]}
        elif sl == "sys":
            r = v4_system(MK, base, av)
            if r:
                out[sl] = r
        elif sl == "sk":
            if ex is None:
                ex = extra_coupons([m for m in pool if m["id"] not in av], base, taken_of(cur or {}))
            if sl in ex:
                out[sl] = ex[sl]
        elif sl == "nab":
            try:
                r = pulse_coupon(MK, base, av)
            except Exception as ex_:
                print("   Nabiz kuponu atlandi:", ex_, flush=True)
                r = None
            if r:
                out[sl] = r
        elif sl in ("pop", "pop2"):
            try:
                r = pop_coupons(MK, base, av).get(sl)
            except Exception as ex:
                print("   Cok oynanan kuponu atlandi:", ex, flush=True)
                r = None
            if r:
                out[sl] = r
    return out


def coupon_lost(v, t):
    """Kupon kaybetti mi? Liste ya da {"k", "picks"}; sistem kuponunda (sys / hfs) kural: kayip > N - k."""
    pk = v if isinstance(v, list) else (v or {}).get("picks", [])
    if not pk:
        return False
    no = sum(1 for x in pk if x.get("ok") is False)
    if t in ("sys", "hfs"):
        return no > len(pk) - ((v or {}).get("k") or MOLLA_SYS[0])
    return no > 0


def coupon_done(v, t):
    """Kupon sonuclandi mi (kaybetti ya da tum maclari bitti)?"""
    pk = v if isinstance(v, list) else (v or {}).get("picks", [])
    # sonucu 30 saattir gelmeyen mac yuvayi kapatmasin: kupon arsive gecer (sonuc gelince orada islenir), yenisi kurulur
    old = NOW - timedelta(hours=30)
    return bool(pk) and (coupon_lost(v, t) or all(x.get("ok") is not None or pdate(x["d"]) < old for x in pk))


def purge_old(state):
    """Eski kurallarla (cv < MOLLA_CV) kurulup hicbir maci baslamamis kuponlari siler; sonuclanan ve oynanan kalir.
    Bos kalan donemler kalkar, guncel donem kaydi korunur. Doner: silinen kupon sayisi."""
    n = 0

    def drop(c, v, t):
        pk = v if isinstance(v, list) else (v or {}).get("picks", [])
        if not pk or c.get("cv", 0) >= MOLLA_CV:
            return False
        if t in ("big", "sk", "hf", "ideal") and not coupon_done(v, t):      # artik yayinlanmayan turler (kullanici istegi)
            return True
        # sonuclanmamis, oran sinirinin altindaki kupon (basladiysa da) kalkar; sonuclananlar oldugu gibi durur
        if t not in ("sys", "hfs", "scores") and not coupon_done(v, t) and math.prod(x["o"] for x in pk) < (V7_SP if t in V7_SPK else V7_G if isinstance(v, dict) and v.get("gv") else V7_MIN):
            return True
        return all(pdate(x["d"]) > NOW for x in pk)

    def clean(c):
        nonlocal n
        left = 0
        for t in ["picks", *V4_JOINT, "hi", "iy", "y2", "hfs", "euro"]:
            pk = c.get(t) if isinstance(c.get(t), list) else (c.get(t) or {}).get("picks")
            if pk and drop(c, c[t], t):
                n += 1
                if t == "picks":
                    c[t] = []
                else:
                    c.pop(t)
            elif pk:
                left += 1
        for own in (c.get("ac") or {}).values():
            for t in list(own):
                if drop(c, own[t], t):
                    n += 1
                    own.pop(t)
                elif (own[t].get("picks") if isinstance(own[t], dict) else own[t]):
                    left += 1
        if c.get("scores"):
            c["scores"] = [x for x in c["scores"] if "res" not in x and pdate(x["d"]) > NOW - timedelta(hours=30)]
        return left

    arch = {}
    for k, es in (state.get("arch") or {}).items():
        arch[k] = [e for e in es if clean(e)]
    last = max(state["coupons"], default=None)
    for k in list(state["coupons"]):
        if not clean(state["coupons"][k]) and k != last and not arch.get(k):
            del state["coupons"][k]
    state["arch"] = {k: v for k, v in arch.items() if v and k in state["coupons"]}
    return n


MEM_STATE = []


def drop_lost(state):
    """Yeni yil temizligi: LOST_BEFORE'dan once kaybeden kuponlar silinir (tekrar calismasi zararsiz). Doner: silinen sayi."""
    n, lim = 0, pdate(LOST_BEFORE)

    def bad(v, t):
        if not coupon_lost(v, t):
            return False
        pk = v if isinstance(v, list) else v["picks"]
        no = sorted(pdate(x["d"]) for x in pk if x.get("ok") is False)
        return no[len(pk) - (v.get("k") or MOLLA_SYS[0]) if t in ("sys", "hfs") else 0] < lim      # kaybin kesinlestigi mac

    for c in list(state["coupons"].values()) + [e for es in (state.get("arch") or {}).values() for e in es]:
        for t in ["picks", *V4_JOINT, "hi", "iy", "y2", "hf", "hfs", "sk", "big", "sys", "pop", "pop2", "nab", "euro"]:
            if c.get(t) and bad(c[t], t):
                n += 1
                if t == "picks":
                    c[t] = []
                else:
                    c.pop(t)
        for own in (c.get("ac") or {}).values():
            for t in [t for t in own if own[t] and bad(own[t], t)]:
                n += 1
                own.pop(t)
    return n


def taken_of(c):
    """Bir donemin ana kuponlarindaki secimler: {mac: [secimler]} (skor kuponu bunlarla celismez)."""
    t = defaultdict(list)
    for x in list(c.get("picks") or []) + (c.get("hi") or {}).get("picks", []) +             (c.get("sys") or {}).get("picks", []) + (c.get("big") or {}).get("picks", []):
        t[x["id"]].append(x["k"])
    return t


def coupon_picks(c):
    """Bir donemin tum kuponlarindaki secimler (ortak + analizcilerin kendi kuponlari + devre / skor kuponlari)."""
    out = list(c["picks"]) + (c.get("hi") or {}).get("picks", []) + (c.get("sys") or {}).get("picks", []) + \
        (c.get("big") or {}).get("picks", [])
    out += (c.get("ideal") or {}).get("picks", []) + (c.get("g") or {}).get("picks", []) + \
        (c.get("ou") or {}).get("picks", [])
    for x in XK_ALL:
        out += (c.get(x) or {}).get("picks", [])
    for own in (c.get("ac") or {}).values():
        for v in own.values():                       # main / hi / big / g / hf / iyk / ou (liste) ve sys ({k, picks})
            out += v.get("picks", []) if isinstance(v, dict) else v
    return out


def agent_panel(pool, typ, avoid=()):
    """Havuzdaki her mac icin ajanlarin en cok onayladigi secenegi bulur.
    Doner: [(onay, ortak olasilik, secenek, oran, ajan satiri, mac)] - en guclu ortak karar basta."""
    cfg, out = AG_TYPES[typ], []
    for m in pool:
        if m["id"] in avoid:
            continue
        pv, best = agent_probs(m), None
        for k in cfg.get("keys", AG_KEYS):
            o = cur_odd(m, k)                        # kuponlara yalnizca gercek bahis sitesi orani girer
            if not o or not cfg["lo"] <= o <= cfg["hi"] or not wins(k, *m["p"]["score"]):
                continue
            v, cons, row = agent_eval(m, k, typ, pv)
            key = (v, cons * o if typ == "hi" else cons)
            if best is None or key > best[0]:
                best = (key, v, cons, k, o, row)
        if best:
            out.append(best[1:] + (m,))
    out.sort(key=lambda x: (-x[0], -x[1]))
    return out


def cur_odd(m, k):
    """Bir secenegin su anki GERCEK orani (model orani degil); yoksa None. Kapanis orani takibi icin."""
    xo = m.get("xo") or {}
    xs = xo.get("s") or ["model", "model"]
    if k[:2] == "HF":
        return xo["hf"][HF_KEYS.index(k[2:])] if xs[1] != "model" and xo.get("hf") and k[2:] in HF_KEYS else None
    if k in ("IY1", "IYX", "IY2"):
        return xo["iy"][("1", "X", "2").index(k[2:])] if xs[0] != "model" and xo.get("iy") else None
    if k[:2] == "IY":
        return (xo.get("k") or {}).get(k)
    if k[:1] == "S":
        return (xo.get("sk") or {}).get(k[1:])
    if k in AG_KEYS and m.get("src") and m["src"] != "model":
        grp = {"1": "ms", "X": "ms", "2": "ms", "1X": "dc", "12": "dc", "X2": "dc", "O1.5": "ou15", "U1.5": "ou15",
               "O2.5": "ou25", "U2.5": "ou25", "O3.5": "ou35", "U3.5": "ou35", "KGV": "kg", "KGY": "kg"}[k]
        if grp == "ms" or (m.get("ss") or {}).get(grp, "model") != "model":
            return m["o"].get(k)
    return None


OU_GRP = {"1.5": "ou15", "2.5": "ou25", "3.5": "ou35"}


def odd_src(m, k):
    """Gercek oranin kaynagi (bet365 / Nesine / DraftKings ...); gercek oran yoksa None."""
    if cur_odd(m, k) is None:
        return None
    if k not in AG_KEYS:
        return "Nesine"
    g = "dc" if k in DC_KEYS else "kg" if k[:2] == "KG" else OU_GRP[k[1:]] if k[0] in "OU" else "ms"
    return m["src"] if g == "ms" else (m.get("ss") or {}).get(g)


def clv_stats(state):
    """Kapanis orani karnesi (STATS_FROM'dan beri, sonuclanan secimler): {sahip: [secim sayisi, ort. getiri farki]}.
    Fark = alinan oran / kapanis orani - 1; surekli pozitifse secimler piyasadan once degeri buluyor demektir."""
    agg = defaultdict(lambda: [0, 0.0])
    per = list((state.get("coupons") or {}).items()) + [(k_, e_) for k_, es_ in (state.get("arch") or {}).items() for e_ in es_]
    for key, c in per:                               # arsive tasinan (sonuclanip yenilenen) kuponlar da sayilir
        if key[:10] < STATS_FROM[:10]:
            continue
        own_ids = set()
        for a, d in (c.get("ac") or {}).items():
            for v in d.values():
                for pk in (v.get("picks", []) if isinstance(v, dict) else v):
                    own_ids.add(id(pk))
                    if pk.get("co") and "res" in pk:
                        agg[a][0] += 1
                        agg[a][1] += pk["o"] / pk["co"] - 1
        for pk in coupon_picks(c):
            if id(pk) not in own_ids and pk.get("co") and "res" in pk:
                agg["all"][0] += 1
                agg["all"][1] += pk["o"] / pk["co"] - 1
    return {a: [n, round(s_ / n, 4)] for a, (n, s_) in agg.items() if n}


def molla(matches, done_by_id, src_team, use, bb=None):
    _bbm[:] = [dict(m, hn=bb["teams"][m["h"]]["n"], an=bb["teams"][m["a"]]["n"]) for m in (bb or {}).get("matches", [])]
    done_by_id = {**done_by_id, **((bb or {}).get("_done") or {})}
    state = cache_read(MOLLA) or {"coupons": {}}
    today = (NOW + timedelta(hours=5)).strftime("%Y-%m-%d")   # Askabat gunu
    # 1) bitmis maclari sonuclandir (kaybedip arsive tasinan kuponlar dahil)
    state.setdefault("arch", {})
    mby_ = {m["id"]: m for m in matches + _bbm if pdate(m["d"]) > NOW}
    for c in list(state["coupons"].values()) + [e for es in state["arch"].values() for e in es]:
        for pk in coupon_picks(c):
            if "res" not in pk and pk["id"] in mby_:      # kapanis orani: maca kadar her calismada son gercek oran
                pk["d"] = mby_[pk["id"]]["d"]                  # saati degisen mac kuponda da dogru gorunsun
                co_ = cur_odd(mby_[pk["id"]], pk["k"])
                if co_:
                    pk["co"] = round(co_, 2)
            e = done_by_id.get(pk["id"])
            if e and "res" not in pk:
                pk["res"] = [e["hs"], e["as"]]
            if e and pk.get("ok") is None:               # ilk yari skoru sonradan gelen secim de sonuclanir
                pk["ok"] = wins_x(pk["k"], e)
                if pk["k"][:2] in ("IY", "2Y", "HF") and e.get("h1"):
                    pk["hr"] = e["h2"] if pk["k"][:2] == "2Y" else e["h1"]
        for sc in c.get("scores", []):
            e = done_by_id.get(sc["id"])
            if e and "res" not in sc:
                sc["res"] = [e["hs"], e["as"]]
                sc["ok"] = [e["hs"], e["as"]] == sc["sc"]
    # 2) iki gunluk kupon: her 2 gunde bir, o iki gunun en saglam maclariyla olusturulur
    #    (mac sayisi sabit degil; sonradan degistirilmez)
    keys = sorted(state["coupons"])
    if keys:
        last = state["coupons"][keys[-1]]
        if last.get("v") != 2:                       # eski (gunluk 10 macli) kurallarla uretilmis kupon: bir kez yenile
            del state["coupons"][keys[-1]]
            keys = keys[:-1]
    day0 = datetime.strptime(today, "%Y-%m-%d")
    # guncel kuponda tutmayan mac varsa iki gun beklenmeden yeni kupon yayinlanir
    # (sistem kuponu haric: 3/5 kurali tek kayibi normal sayar; bugunun kuponu zaten varsa bir daha uretilmez)
    # ayni gun icinde de: kaybeden kuponun yerine hemen yenisi gelir (anahtar: gun + harf, or. 2026-11-17b)
    busted = False          # kaybeden kuponlar artik donem icinde yerinde yenilenir (asagida 2-)
    due = not keys or busted or (day0 - datetime.strptime(keys[-1][:10], "%Y-%m-%d")).days >= MOLLA_DAYS
    # kural surumu degisince (cv) guncel donem beklenmeden yeni kurallarla yeni donem acilir; eski donemin bekleyen
    # kuponlari sonuclanana kadar yerinde kalir. cv 3: banko cifte sanssiz, IY/MS cesitli, yeni skor kurali.
    if keys and ("ac" not in state["coupons"][keys[-1]] or state["coupons"][keys[-1]].get("cv", 0) < MOLLA_CV):
        due = True                                   # tutarli karar zincirine gecis: guncel kupon bir kez yeniden kurulur

    def penalty(m):
        lg = LGMAP[m["lg"]]
        v = 0.03 if m["src"] != "model" else -0.03      # gercek piyasa orani olan maclar daha guvenilir
        if lg["tier"] > 1:
            v -= 0.04
        if m["lg"] == "fifa.friendly":                   # hazirlik maclari ongorulemez
            v -= 0.06
        return v

    def options(m, lo=1.18, hi=99.0):
        """Tahmini skorla celismeyen secenekler: [(olasilik, pazar, oran)]."""
        p = m["p"]
        pr = {"1": p["p1"], "X": p["px"], "2": p["p2"], "1X": p["p1"] + p["px"], "X2": p["px"] + p["p2"],
              "12": p["p1"] + p["p2"], "O1.5": p["o15"], "U3.5": 1 - p["o35"],
              "O2.5": p["o25"], "U2.5": 1 - p["o25"], "KGV": p["btts"], "KGY": 1 - p["btts"]}
        return [(pr[k], k, m["o"][k]) for k in pr if m["o"].get(k) and lo <= m["o"][k] <= hi
                and wins(k, *p["score"])]

    def base(m):
        return {"id": m["id"], "lg": m["lg"], "d": m["d"], "h": m["h"], "a": m["a"],
                "hn": src_team[m["h"]]["n"], "an": src_team[m["a"]]["n"]}

    def rec(t, m):
        return dict(base(m), k=t[1], o=t[2], p=round(t[0], 3), sc=m["p"]["score"])

    def window(key=None):
        """Kuponda yeralacak maclar: onumuzdeki en fazla 72 saat icinde oynanacaklar."""
        return [m for m in matches if NOW + timedelta(minutes=15) < pdate(m["d"]) <= NOW + timedelta(hours=72)]

    def high_coupon(pool, avoid=()):
        """Toplam orani en az MOLLA_HI olan kupon: olasiligi en yuksek orta oranli secimler.
        Ana kuponda yeralan maclari (avoid) tekrar secmez: uc kupon farkli maclardan kurulur."""
        pool = [m for m in pool if m["id"] not in avoid]
        for lo, hi, pmin, cap in ((1.5, 3.0, 0.45, 9), (1.7, 4.5, 0.33, 8)):
            c = []
            for m in pool:
                opts = [x for x in options(m, lo, hi) if x[0] >= pmin]
                if opts:
                    best = max(opts, key=lambda x: x[0] + 0.05 * min(x[2] - lo, 1))
                    c.append((best[0] + penalty(m), best, m))
            c.sort(key=lambda x: -x[0])
            out, tot = [], 1.0
            for _, t, m in c[:cap]:
                out.append((t, m))
                tot *= t[2]
                if tot >= MOLLA_HI:
                    out.sort(key=lambda x: x[1]["d"])
                    return {"picks": [rec(t_, m_) for t_, m_ in out]}
        return None

    def system_coupon(pool, avoid):
        """Sistem kuponu: oran 1.5+ en guvenilir 5 mac; 3'lu kolonlar (en az 3 dogru kazandirir)."""
        need, n = MOLLA_SYS
        c = []
        for m in pool:
            if m["id"] in avoid:              # ana/yuksek oran kuponundaki maclar sistem kuponuna giremez
                continue
            opts = [x for x in options(m, 1.5, 2.8) if x[0] >= 0.48]
            if opts:
                best = max(opts, key=lambda x: x[0])
                c.append((-(best[0] + penalty(m)), best, m))
        c.sort(key=lambda x: x[0])
        c = c[:n]
        if len(c) < need + 1:
            return None
        c.sort(key=lambda x: x[2]["d"])
        return {"k": need, "picks": [rec(t, m) for _, t, m in c]}

    def arec(x):
        v, cons, k, o, row, m = x
        return dict(base(m), k=k, o=o, p=round(cons, 3), sc=m["p"]["score"], v=v, ag=row, os=odd_src(m, k))

    by_date = lambda xs: sorted(xs, key=lambda x: x[5]["d"])

    def banko(pool, avoid=()):
        """Banko: en az 4 ajanin (yoksa 3) onayladigi dusuk oranli secimler."""
        pan = agent_panel(pool, "main", avoid)
        kf = lambda x: x[2]
        got = mix_pick([x for x in pan if x[0] >= 4], 6, kf)
        if len(got) < 3:
            got = mix_pick([x for x in pan if x[0] >= 3], 6, kf)
        return got if len(got) >= 3 else mix_pick(pan, 3, kf)

    def ideal_coupon(pool):
        """Ideal kupon: yalnizca bes ajanin da onayladigi secimler, en guvenilir (ortak olasiligi en yuksek) olanlardan
        baslayarak toplam oran MOLLA_IDEAL'e ulasana kadar. Ayni pazardan en fazla IDEAL_FAM. Ulasamazsa kurulmaz."""
        pan = sorted([x for x in agent_panel(pool, "ideal") if x[0] >= 5], key=lambda x: -x[1])
        IDEAL_DIAG.update(n5=len(pan), best=round(math.prod(x[3] for x in pan[:IDEAL_MAX]), 2) if pan else 0)
        got, tot, fc = [], 1.0, defaultdict(int)
        for x in pan:
            f = mk_family(x[2])
            if fc[f] >= IDEAL_FAM:
                continue
            got.append(x)
            fc[f] += 1
            tot *= x[3]
            if tot >= MOLLA_IDEAL:
                return got
            if len(got) >= IDEAL_MAX:
                break
        return None

    def big_coupon(pool, avoid=()):
        """Yuksek oran: analizcilerin en cok onayladigi orta-yuksek oranli secimler; toplam oran en az MOLLA_BIG."""
        pan_b = agent_panel(pool, "big", avoid)
        for minv in (3, 2, 0):
            got, tot = [], 1.0
            for x in [y for y in pan_b if y[0] >= minv and y[2] not in DC_KEYS][:9]:     # cifte sans yok
                got.append(x)
                tot *= x[3]
                if tot >= MOLLA_BIG:
                    return got
        return None

    def v4_slots_all():
        return list(V6_SLOTS) + [f"ac:{a_}:{t_}" for a_ in AGENTS for t_ in V4_AG_TYPES]

    def v4_apply(cur, got):
        for sl, v in got.items():
            if sl.startswith("ac:"):
                _, a_, t_ = sl.split(":")
                cur.setdefault("ac", {}).setdefault(a_, {})[t_] = v
            else:
                cur[sl] = v

    def v4_fill(cur, slots, avoid=None):
        """Bos yuvalari kurar (35+ karisik kupon ajan panelinden, digerleri v4_build ile)."""
        pool_ = window(today)
        got = v4_build(pool_, base, [x for x in slots if x != "big"], cur, avoid)
        if "big" in slots:
            bg = big_coupon([m for m in pool_ if m["id"] not in set((avoid or {}).get("big", ()))])
            if bg:
                got["big"] = {"picks": [arec(x) for x in by_date(bg)]}
        v4_apply(cur, got)
        return got

    if due and MOLLA_CV >= 4:
        until = (day0 + timedelta(days=MOLLA_DAYS - 1)).strftime("%Y-%m-%d")
        pool = window(today)
        if len(pool) < 6:
            print(f"   MollaMyrat: 48 saatlik pencerede yeterli mac yok ({len(pool)} mac), yeni kupon bekletiliyor", flush=True)
        else:
            best = [(m, agent_best(m)) for m in pool]
            rep_ = {}
            for a_ in AGENTS:
                rows = sorted(((b[a_][1], b[a_][0], m) for m, b in best if a_ in b and b[a_][0] and cur_odd(m, b[a_][0])), key=lambda x: -x[0])[:4]
                rep_[a_] = [dict(base(m), k=k, o=m["o"][k], p=v) for v, k, m in rows]
            cpn = {"v": 2, "cv": MOLLA_CV, "xk": 2, "until": until, "picks": [], "scores": [],
                   "panel": {"n": len(pool), "rep": rep_}, "ac": {a_: {} for a_ in AGENTS}}
            got = v4_fill(cpn, v4_slots_all())
            cpn["bd"] = {sl: today for sl in got}
            key = today
            n_ = 0
            while key <= max(state["coupons"], default=""):      # gunun son doneminden sonra gelsin
                n_ += 1
                key = today + chr(ord("a") + n_)
            state["coupons"][key] = cpn
            print(f"   MollaMyrat (6 baslik): {len(pool)} mac -> kurulan {len(got)}/{len(v4_slots_all())} kupon: "
                  f"{sorted(k for k in got if not k.startswith('ac:'))}", flush=True)
        due = False
    for c_ in state["coupons"].values():             # eski kuralli (300+) sistem kuponu baslamadiysa onceki donemden de kalkar
        o_ = c_.get("sys")
        if o_ and c_.get("cv", 0) >= 4 and o_.get("sv") != SYS_V and all(pdate(x["d"]) > NOW for x in o_["picks"]):
            c_.pop("sys")
    # cv 4 guncel donem: sonuclanan (kaybeden ya da tutan) kupon arsive, bos kalan yuvalar yeniden kurulur
    keys = sorted(state["coupons"])
    if keys and state["coupons"][keys[-1]].get("cv", 0) >= 4:
        ck = keys[-1]
        cur = state["coupons"][ck]
        ent = {"until": cur.get("until"), "picks": [], "ac": {}, "cv": cur["cv"]}
        avoid = {}
        for t_ in V4_JOINT:
            if coupon_done(cur.get(t_), t_):
                ent[t_] = cur.pop(t_)
                avoid[t_] = {x["id"] for x in ent[t_]["picks"]}
        for a_, o_ in (cur.get("ac") or {}).items():
            for t_ in V4_AG_TYPES:
                if coupon_done(o_.get(t_), t_):
                    ent["ac"].setdefault(a_, {})[t_] = o_.pop(t_)
                    avoid[f"ac:{a_}:{t_}"] = {x["id"] for x in ent["ac"][a_][t_]}
        # icinde model (Analiz365) orani olan ve hicbir maci baslamamis kupon kaldirilir: yerine gercek oranli kupon kurulur.
        # Baslamis kuponda secim degismez (gecmisi yeniden yazmamak icin); sonuclaninca yenisi zaten gercek oranli olur.
        mm_ = {m["id"]: m for m in matches + _bbm}
        soon_ = NOW + timedelta(minutes=10)

        def is_mdl(x):
            if x.get("os"):
                return x["os"] == "model"
            return pdate(x["d"]) > NOW and x["id"] in mm_ and cur_odd(mm_[x["id"]], x["k"]) is None

        def mdl(pk):
            if not any(is_mdl(x) for x in pk):
                return False
            if all(pdate(x["d"]) > soon_ for x in pk):
                return True
            for x in pk:                                 # baslamis kupon: kalan maclarda oran acildiysa gercegi yazilir
                o = cur_odd(mm_[x["id"]], x["k"]) if pdate(x["d"]) > soon_ and x["id"] in mm_ and is_mdl(x) else None
                if o:
                    x["o"], x["os"] = round(o, 2), odd_src(mm_[x["id"]], x["k"])
            return False

        for t_ in ("pop", "pop2"):                       # eski kuralla kurulmus: baslamissa arsivde izlenir, yoksa kaldirilir
            o_ = cur.get(t_)
            if o_ and o_.get("pv") != POP_V:
                cur.pop(t_)
                if any(pdate(x["d"]) <= NOW for x in o_["picks"]):
                    ent[t_] = o_
        o_ = cur.get("sys")                              # sistem kuponunun kurali degisti: ayni islem
        if o_ and o_.get("sv") != SYS_V:
            cur.pop("sys")
            if any(pdate(x["d"]) <= NOW for x in o_["picks"]):
                ent["sys"] = o_
        o_ = cur.get("g")                                # Guven kuponunun kurali degisti: baslamadiysa yenisi kurulur
        if o_ and o_.get("gv") != G_V and all(pdate(x["d"]) > NOW for x in o_["picks"]):
            cur.pop("g")
        if not cur.get("g") and cur.get("gvr") != G_V:   # kural degisikliginde "gunde bir kupon" siniri bir kez kalkar
            (cur.get("bd") or {}).pop("g", None)
        cur["gvr"] = G_V
        if cur.get("oiv") != OI_V:                       # Ilk Yari / Alt-Ust kurali degisti: baslamamis olanlar bir kez yeniden kurulur
            own_ = [(cur, t_, t_) for t_ in ("ou", "iyk")] + [(cur["ac"].setdefault(a_, {}), t_, f"ac:{a_}:{t_}") for a_ in AGENTS for t_ in ("ou", "iyk")]
            for d_, t_, sl_ in own_:
                pk_ = d_[t_].get("picks") if isinstance(d_.get(t_), dict) else d_.get(t_)
                if pk_ and all(pdate(x["d"]) > NOW for x in pk_):
                    d_.pop(t_)
                    pk_ = None
                if not pk_:
                    (cur.get("bd") or {}).pop(sl_, None)
            cur["oiv"] = OI_V
        for t_ in V4_JOINT:
            if mdl((cur.get(t_) or {}).get("picks") or []):
                cur.pop(t_)
                print(f"   MollaMyrat: model oranli {t_} kuponu gercek oranlarla yeniden kuruluyor", flush=True)
        for a_, o_ in (cur.get("ac") or {}).items():
            for t_ in V4_AG_TYPES:
                if mdl(o_.get(t_) or []):
                    o_.pop(t_)
        if len(ent) > 4 or ent["ac"]:
            state["arch"].setdefault(ck, []).append(ent)
            print(f"   MollaMyrat: sonuclanan kupon yenileniyor: {sorted(avoid)}", flush=True)
        empty = [sl for sl in v4_slots_all() if not (
            (cur.get("ac") or {}).get(sl.split(":")[1], {}).get(sl.split(":")[2]) if sl.startswith("ac:")
            else (cur.get(sl) or {}).get("picks"))]
        # kaybeden kuponun yerine ayni gun artik maclardan yenisi kurulmaz: her yuva gunde en fazla bir kupon
        bd_ = cur.setdefault("bd", {})
        empty = [sl for sl in empty if bd_.get(sl) != today]
        if empty:
            got = v4_fill(cur, empty, avoid)
            bd_.update({sl: today for sl in got})
            if got:
                print(f"   MollaMyrat: bos kupon yuvalari dolduruldu: {sorted(got)}", flush=True)
        state["next"] = None
        if not any((c_.get("euro") or {}).get("day") == EURO_DAY for c_ in state["coupons"].values()):
            try:
                eu_ = euro_coupon(matches, base, EURO_DAY)
                if eu_:
                    cur["euro"] = eu_
                    print(f"   Avrupa kuponu: {len(eu_['picks'])} mac", flush=True)
            except Exception as ex:
                print("   Avrupa kuponu atlandi:", ex, flush=True)
    if due:
        until = (day0 + timedelta(days=MOLLA_DAYS - 1)).strftime("%Y-%m-%d")
        pool = window(today)
        picks = banko(pool)
        # kaybeden kuponun yerine: sitede hemen gosterilen yedek kupon gecerliyse (maclari baslamamis) aynen yayinlanir
        res_ = [r for r in (state.get("next") or {}).get("picks", []) if pdate(r["d"]) > NOW + timedelta(minutes=10)]
        reserve = busted and len(res_) >= 3 and len(res_) == len((state.get("next") or {}).get("picks", []))
        used = {r["id"] for r in res_} if reserve else {x[5]["id"] for x in picks}
        # Surpriz: ajanlarin "orani degerinin altinda" buldugu yuksek oranli secimler; toplam oran en az MOLLA_HI
        pan_hi, hi = agent_panel(pool, "hi", used), None
        for minv in (3, 2, 0):
            got, tot = [], 1.0
            for x in [y for y in pan_hi if y[0] >= minv][:7]:
                got.append(x)
                tot *= x[3]
                if tot >= MOLLA_HI:
                    break
            if tot >= MOLLA_HI:
                hi = got
                break
        used |= {x[5]["id"] for x in hi or []}
        # Sistem: orta oranli, en cok onay alan 5 mac (3'lu kolonlar)
        need, n = MOLLA_SYS
        pan_sys = agent_panel(pool, "sys", used)
        sy = [x for x in pan_sys if x[0] >= 3][:n]
        if len(sy) < n:
            sy = pan_sys[:n]
        used |= {x[5]["id"] for x in sy}
        big = big_coupon(pool, used)
        # Ajan raporlari: her ajanin havuzda tek basina en cok guvendigi maclar
        best = [(m, agent_best(m)) for m in pool]
        rep_ = {}
        for a_ in AGENTS:
            rows = sorted(((b[a_][1], b[a_][0], m) for m, b in best if a_ in b and b[a_][0] and cur_odd(m, b[a_][0])), key=lambda x: -x[0])[:4]
            rep_[a_] = [dict(base(m), k=k, o=m["o"][k], p=v) for v, k, m in rows]

        def sprob(m):
            if m["p"].get("sp"):
                return m["p"]["sp"]
            sc = m["p"]["score"]
            return next((x[2] for x in m["p"]["top"] if x[:2] == sc), m["p"]["top"][0][2])

        best_sc = sorted(pool, key=lambda m: -(sprob(m) + penalty(m) / 3))[:5]
        if len(picks) < 3 and not reserve:
            print(f"   MollaMyrat: 48 saatlik pencerede yeterli mac yok ({len(pool)} mac), yeni kupon bekletiliyor", flush=True)
            picks = []
        if picks:
            cpn = {"v": 2, "until": until,
                   "picks": res_ if reserve else [arec(x) for x in by_date(picks)],
                   "scores": [dict(base(m), sc=m["p"]["score"], sp=round(sprob(m), 3)) for m in
                              sorted(best_sc, key=lambda m: m["d"])],
                   "panel": {"n": len(pool), "rep": rep_}, "ac": own_coupons(pool, base)}
            if hi:
                cpn["hi"] = {"picks": [arec(x) for x in by_date(hi)]}
            if big:
                cpn["big"] = {"picks": [arec(x) for x in by_date(big)]}
            if len(sy) >= need + 1:
                cpn["sys"] = {"k": need, "picks": [arec(x) for x in by_date(sy)]}
            cpn.update(extra_coupons(pool, base, taken_of(cpn)))
            cpn["xk"] = 2
            cpn["cv"] = MOLLA_CV
            key = today
            n_ = 0
            while key <= max(state["coupons"], default=""):                # ayni gun ikinci kupon: 2026-11-17b, c ...
                n_ += 1
                key = today + chr(ord("a") + n_)
            state["coupons"][key] = cpn
            print(f"   MollaMyrat ajan heyeti: {len(pool)} mac tarandi -> banko {len(picks)}, "
                  f"surpriz {len(hi or [])}, sistem {len(sy) if len(sy) >= need + 1 else 0}", flush=True)
    # 2-) kaybeden kupon: yerine hemen yenisi. Kaybeden kupon arsive (state["arch"]) tasinir ve guncel donemden
    #     cikarilir; asagidaki doldurma adimlari (2a-2c) bos kalan turu ayni calismada yeniden kurar.
    keys = sorted(state["coupons"])
    if keys and state["coupons"][keys[-1]].get("cv", 0) < 4:                     # eski (cv < 4) donem
        ck = keys[-1]
        cur = state["coupons"][ck]
        lost_j = [t for t in ("picks", "hi", "sys", "big", "ideal") + XK_TYPES
                  if coupon_lost(cur.get(t), t) and (t != "picks" or cur.get("ac"))]
        lost_a = [(a_, t) for a_, o_ in (cur.get("ac") or {}).items() for t in ("main", "hi", "sys", "big")
                  if coupon_lost(o_.get(t), t)]
        if lost_j or lost_a:
            ent = {"until": cur.get("until"), "picks": [], "ac": {}}
            for t in lost_j:
                if t == "picks":
                    ent["picks"], cur["picks"] = cur["picks"], []
                else:
                    ent[t] = cur.pop(t)
            for a_, t in lost_a:
                ent["ac"].setdefault(a_, {})[t] = cur["ac"][a_][t]
                cur["ac"][a_][t] = {"k": MOLLA_SYS[0], "picks": []} if t == "sys" else []
            state["arch"].setdefault(ck, []).append(ent)
            print(f"   MollaMyrat: kaybeden kupon yenileniyor: {lost_j} {lost_a}", flush=True)
        # analizcilerin bos kalan kendi kuponlari (kaybedip arsive giden ya da sonuclanip silinen): ayni tur yeniden,
        # analizcinin bekleyen kuponlarindaki maclar haric
        empty_ = lambda o_, t: not ((o_.get("sys") or {}).get("picks") if t == "sys" else o_.get(t))
        fill_a = [(a_, t) for a_, o_ in (cur.get("ac") or {}).items() for t in ("main", "hi", "sys", "big") if empty_(o_, t)]
        if fill_a:
            pool_ = window(ck)
            for t in sorted({t for _, t in fill_a}):
                av = {a_: {x["id"] for k_ in ("main", "hi", "big") for x in o_.get(k_, [])} |
                      {x["id"] for x in (o_.get("sys") or {}).get("picks", [])}
                      for a_, o_ in cur["ac"].items()}
                ob = own_coupons(pool_, base, (t,), av)
                for a_, t2 in fill_a:
                    if t2 == t and not empty_({t: (ob.get(a_) or {}).get(t)}, t):
                        cur["ac"][a_][t] = ob[a_][t]
        # banko bossa (kaybetti ya da sonuclanan kupon silindi): yedek kupon gecerliyse o, yoksa yeni banko
        if cur.get("ac") is not None and not cur.get("picks"):
            nx_ = (state.get("next") or {}).get("picks", [])
            res_ = [r for r in nx_ if pdate(r["d"]) > NOW + timedelta(minutes=10)]
            if len(res_) >= 3 and len(res_) == len(nx_):
                cur["picks"] = res_
            else:
                avoid_ = set(taken_of(cur))
                nb = banko(window(today), avoid_)
                if len(nb) >= 3:
                    cur["picks"] = [arec(x) for x in by_date(nb)]
            if cur.get("picks"):
                print(f"   MollaMyrat: yeni banko kupon yayinlandi ({len(cur['picks'])} mac)", flush=True)
    # 2a) yuksek oran kuponu (35+): donemde yoksa bir kez eklenir; ortak ve analizciler daha once kullandiklari
    #     maclari tekrar kullanmaz. Kurulan kupon sonradan degismez.
    keys = sorted(state["coupons"])
    if keys and state["coupons"][keys[-1]].get("cv", 0) < 4 and "big" not in state["coupons"][keys[-1]] and "ac" in state["coupons"][keys[-1]]:
        cur = state["coupons"][keys[-1]]
        pool = window(keys[-1])
        used = {x["id"] for x in cur["picks"] + (cur.get("hi") or {}).get("picks", []) + (cur.get("sys") or {}).get("picks", [])}
        bg = big_coupon(pool, used)
        cur["big"] = {"picks": [arec(x) for x in by_date(bg)]} if bg else {"picks": []}
        av = {a_: {x["id"] for x in o_.get("main", []) + o_.get("hi", []) + (o_.get("sys") or {}).get("picks", [])}
              for a_, o_ in cur["ac"].items()}
        ob = own_coupons(pool, base, ("big",), av)
        for a_, o_ in cur["ac"].items():
            if not o_.get("big"):                    # bekleyen kendi kuponu korunur; yalnizca bos olan kurulur
                o_["big"] = (ob.get(a_) or {}).get("big", [])
        print(f"   MollaMyrat: yuksek oran kuponu eklendi (ortak {len(cur['big']['picks'])} mac, "
              f"analizciler {[len(o_['big']) for o_ in cur['ac'].values()]})", flush=True)
    # 2b) guncel kuponun yaninda yuksek oranli ve sistem kuponu (bir kez uretilir, sonra degismez)
    keys = sorted(state["coupons"])
    if keys and state["coupons"][keys[-1]].get("cv", 0) < 4:
        cur = state["coupons"][keys[-1]]
        if "hi" not in cur or "sys" not in cur:
            pool = window(keys[-1])
            if "hi" not in cur:
                hc = high_coupon(pool, {x["id"] for x in cur["picks"]})
                if hc:
                    cur["hi"] = hc
            if "sys" not in cur:
                avoid = {x["id"] for x in cur["picks"]} | {x["id"] for x in (cur.get("hi") or {}).get("picks", [])}
                sc_ = system_coupon(pool, avoid)
                if sc_:
                    cur["sys"] = sc_
    # 2c) devre ve skor kuponlari (guncel kuponda yoksa bir kez uretilir; baslamis maclar alinmaz)
    keys = sorted(state["coupons"])
    if keys and state["coupons"][keys[-1]].get("cv", 0) < 4 and any(not (state["coupons"][keys[-1]].get(x) or {}).get("picks") for x in XK_TYPES)             and state["coupons"][keys[-1]].get("xk", 0) >= 2:
        cur = state["coupons"][keys[-1]]
        ex = extra_coupons(window(keys[-1]), base, taken_of(cur))
        for x in XK_TYPES:
            if not (cur.get(x) or {}).get("picks") and x in ex:
                cur[x] = ex[x]
                print(f"   MollaMyrat: bos kalan {x} kuponu dolduruldu ({len(ex[x]['picks'])} mac)", flush=True)
    if keys and state["coupons"][keys[-1]].get("cv", 0) < 4 and state["coupons"][keys[-1]].get("xk", 0) < 2:
        cur = state["coupons"][keys[-1]]
        cur.pop("iy", None)                          # ayri ilk yari / ikinci yari kuponlari IY/MS kuponuyla degisti
        cur.pop("y2", None)
        ex = extra_coupons(window(keys[-1]), base)
        for x in XK_TYPES:
            if x not in cur and x in ex:             # mevcut skor kuponu korunur
                cur[x] = ex[x]
        cur["xk"] = 2
    # 2c2) ideal kupon (5/5 onay, 20+ oran): guncel donemde yoksa ya da kaybedip arsive gittiyse yeniden kurulur
    keys = sorted(state["coupons"])
    if keys and state["coupons"][keys[-1]].get("cv", 0) < 4 and "ac" in state["coupons"][keys[-1]] and not (state["coupons"][keys[-1]].get("ideal") or {}).get("picks"):
        cur = state["coupons"][keys[-1]]
        ic = ideal_coupon([m for m in matches if NOW + timedelta(minutes=15) < pdate(m["d"]) <= NOW + timedelta(hours=IDEAL_HOURS)])
        cur["ideal"] = {"picks": [arec(x) for x in by_date(ic)]} if ic else {"picks": [], "why": dict(IDEAL_DIAG)}
        if ic:
            print(f"   MollaMyrat: ideal kupon kuruldu ({len(ic)} mac, oran {math.prod(x[3] for x in ic):.2f})", flush=True)
    # 2d) yedek banko kupon: guncel kupon kaybederse site bunu hemen gosterir, sonraki guncellemede resmi kupon olur
    keys = sorted(state["coupons"])
    if keys and state["coupons"][keys[-1]].get("cv", 0) < 4:
        cur = state["coupons"][keys[-1]]
        nx = banko(window(today), {x["id"] for x in cur["picks"]})
        state["next"] = {"picks": [arec(x) for x in by_date(nx)]} if len(nx) >= 3 else None
    v7_votes(state)
    if state.get("purged") != PURGE_ID:
        n_ = purge_old(state)
        state["purged"] = PURGE_ID
        print(f"   MollaMyrat: {n_} kupon silindi (eski kural, baslamamis)", flush=True)
    MEM_STATE[:] = [json.loads(json.dumps(state))]      # takim hafizasi silinen kaybedenleri de ogrenir
    n_ = drop_lost(state)
    if n_:
        print(f"   MollaMyrat: yeni yil temizligi, {n_} kaybeden kupon silindi", flush=True)
    # 3) eski kayitlari at, kaydet
    keep = (NOW - timedelta(days=400)).strftime("%Y-%m-%d")
    state["coupons"] = {k: v for k, v in state["coupons"].items() if k >= keep}
    state["arch"] = {k: v for k, v in state.get("arch", {}).items() if k in state["coupons"]}
    cache_write(MOLLA, state)
    show = keep
    # eski donemlerde analizcilerin kendi kuponlari ve raporlari yayinlanmaz (dosya sismesin); son 4 donem tam
    for i, k in enumerate(sorted(state["coupons"], reverse=True)):
        if i >= 12:
            state["coupons"][k].pop("ac", None)
            state["coupons"][k].pop("panel", None)
    cache_write(MOLLA, state)
    out = []
    for i, (k, v) in enumerate(sorted(state["coupons"].items(), reverse=True)):
        if k < show:
            continue
        v = dict(v, date=k)
        if i >= 4:
            v.pop("ac", None)
            v.pop("panel", None)
        v.pop("bd", None)
        out.append(v)
        for j, e in enumerate(state["arch"].get(k, [])):   # kaybedip yenilenen kuponlar donemin hemen ardindan
            e = dict(e, date=f"{k}~{j + 1}", arch=1)
            if i >= 4:
                e.pop("ac", None)
            out.append(e)
    for c in out:
        reps = [x for rows in ((c.get("panel") or {}).get("rep") or {}).values() for x in rows]
        for x in coupon_picks(c) + c.get("scores", []) + reps:
            if x["lg"] == "nba":                         # basketbol takimlari ayri sozlukte (bb.teams)
                continue
            use(x["h"])
            use(x["a"])
    nxt = state.get("next")
    for x in (nxt or {}).get("picks", []):
        use(x["h"])
        use(x["a"])
    return {"today": today, "coupons": out, "next": nxt}


# ---- Basketbol (NBA) -------------------------------------------------------
def phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def bb_wins(k, hs, as_, line):
    if k == "1":
        return hs > as_
    if k == "2":
        return hs < as_
    return hs + as_ > line if k == "BO" else hs + as_ < line


BB_TS = {"avgPoints": "ppg", "avgPointsAgainst": "opp", "fieldGoalPct": "fg", "threePointFieldGoalPct": "tp",
         "avgRebounds": "reb", "avgAssists": "ast", "avgSteals": "stl", "avgBlocks": "blk",
         "avgTotalTurnovers": "to", "Last Ten Games": "l10", "streak": "strk"}
BB_LEAD = {"pointsPerGame": "pts", "assistsPerGame": "ast", "reboundsPerGame": "reb"}


# ---- Basketbol analiz ajanlari (NBA) ----------------------------------------
# Her ajan macin sayi farkini ve toplam sayisini kendi verisinden tahmin eder; fark ve toplam
# normal dagilimla (fark sd 12.5, toplam sd 18.5) mac sonucu / alt-ust olasiligina cevrilir.
#   pw  Guc Siralamasi  : sezonun tum maclarindan atilan / yenen sayi gucu
#   mk  Piyasa          : bahis sitesi oranlarindan paydan arindirilmis olasilik (site orani yoksa cekimser)
#   fm  Form            : yalnizca son 6 mac
#   rs  Saha ve Dinlenme: ic saha / deplasman karnesi + dinlenme gunu (art arda gun maci cezasi)
#   in  Kadro           : sakatlik raporu; eksik oyuncu takimin sayi / asist / ribaund lideriyse etkisi buyur
BB_AGENTS = ["pw", "mk", "fm", "rs", "in"]
BB_NEED = 0.55                 # bir ajanin secenegi onaylamasi icin verdigi en dusuk olasilik
BB_B2B, BB_RESTED = -2.2, 0.6  # art arda gun maci cezasi / 3+ gun dinlenme katkisi (sayi)


def bb_inj_penalty(inj, leaders):
    """Eksik oyuncularin takima maliyeti (sayi). Lider eksigi agir, digerleri hafif sayilir."""
    lead = {}
    for x in leaders or []:
        lead[x["n"]] = max(lead.get(x["n"], 0), 3.2 if x.get("k") == "pts" else 2.0)
    pen = 0.0
    for x in inj or []:
        st_ = (x.get("s") or "").lower()
        w = 1.0 if "out" in st_ else 0.4 if ("day" in st_ or "doubt" in st_ or "question" in st_) else 0.0
        pen += w * lead.get(x["n"], 0.5)
    return min(pen, 7.5)


def bb_agent_probs(est, line, mk):
    """est: {ajan: (fark, toplam)} -> {ajan: {secenek: olasilik}}; mk: piyasa olasiliklari (ya da None)."""
    out = {}
    for a, (mg, tot) in est.items():
        p1, po = phi(mg / 12.5), 1 - phi((line - tot) / 18.5)
        out[a] = {"1": p1, "2": 1 - p1, "BO": po, "BU": 1 - po}
    if mk:
        out["mk"] = mk
    return out


def bb_consensus(pv, o, line, score):
    """Ajanlarin en cok onayladigi secenek. Doner: (secenek, ortak olasilik, onay, ajan satiri)."""
    best = None
    for k in ("1", "2", "BO", "BU"):
        if not o.get(k):
            continue
        row, ps = [], []
        for a in BB_AGENTS:
            p = (pv.get(a) or {}).get(k)
            if p is None:
                row.append(None)
            else:
                ps.append(p)
                row.append([round(p, 3), int(p >= BB_NEED)])
        if not ps:
            continue
        v, cons = sum(x[1] for x in row if x), sum(ps) / len(ps)
        key = (bb_wins(k, score[0], score[1], line), o[k] >= 1.3, v, cons)
        if best is None or key > best[0]:
            best = (key, k, cons, v, row)
    return best[1:]


def bb_summary(eid):
    """Mac onizlemesi: takim liderleri, sakat/eksik oyuncular, takim istatistikleri."""
    path = os.path.join(CACHE, "bbs", eid + ".json")
    c = cache_read(path)
    if c and time.time() - c.get("ts", 0) < 5 * 3600:
        return eid, c["v"]
    d = get(f"{BB_SITE}summary?event={eid}")
    if d is None:
        return eid, (c or {}).get("v", {})
    res = {}

    def slot(x):
        return res.setdefault(str((x.get("team") or {}).get("id")), {"pl": [], "inj": [], "ts": {}})

    def ath(a):
        return {"n": fx(a.get("displayName") or a.get("fullName") or ""), "j": a.get("jersey") or "",
                "p": (a.get("position") or {}).get("abbreviation") or ""}

    for grp in d.get("leaders") or []:
        s = slot(grp)
        for cat in grp.get("leaders") or []:
            top = (cat.get("leaders") or [None])[0]
            k = BB_LEAD.get(cat.get("name"))
            if not top or not k:
                continue
            row = ath(top.get("athlete") or {})
            if row["n"]:
                s["pl"].append(dict(row, k=k, v=str(top.get("displayValue") or "")))
    for grp in d.get("injuries") or []:
        s = slot(grp)
        for x in (grp.get("injuries") or [])[:8]:
            row = ath(x.get("athlete") or {})
            if row["n"]:
                s["inj"].append({"n": row["n"], "p": row["p"], "s": x.get("status") or "",
                                 "t": fx((x.get("details") or {}).get("type") or "")})
    for grp in (d.get("boxscore") or {}).get("teams") or []:
        s = slot(grp)
        for x in grp.get("statistics") or []:
            k = BB_TS.get(x.get("name"))
            if k and x.get("displayValue") not in (None, ""):
                s["ts"][k] = str(x["displayValue"])
    cache_write(path, {"ts": time.time(), "v": res})
    return eid, res


def basketball():
    start = datetime(NOW.year if NOW.month >= 9 else NOW.year - 1, 10, 1, tzinfo=timezone.utc)
    days, d = [], start
    while d <= NOW + timedelta(days=8):
        days.append(d)
        d += timedelta(days=1)
    ev = {}
    for evs in pmap(load_day, [("nba", x) for x in days]):
        for e in evs:
            ev[e["id"]] = e
    allev = sorted(ev.values(), key=lambda e: e["d"])
    for e in allev:
        e["dt"] = pdate(e["d"])
    done = [e for e in allev if e["status"] == "STATUS_FINAL" and e["hs"] + e["as"] > 100]
    up = [e for e in allev if e["state"] == "pre" and e["status"] == "STATUS_SCHEDULED"
          and NOW - timedelta(hours=1) <= e["dt"] <= NOW + timedelta(days=7)]
    if not done and not up:
        return None
    new = lambda: {"p": 0, "w": 0, "pf": 0, "pa": 0, "f": []}
    st = defaultdict(lambda: {"all": new(), "home": new(), "away": new()})
    by_team = defaultdict(list)
    tot = n = 0
    for g in done:
        tot += g["hs"] + g["as"]
        n += 1
        by_team[g["h"]["id"]].append(g)
        by_team[g["a"]["id"]].append(g)
        for side, tid, pf, pa in (("home", g["h"]["id"], g["hs"], g["as"]), ("away", g["a"]["id"], g["as"], g["hs"])):
            for k in ("all", side):
                s = st[tid][k]
                s["p"] += 1
                s["w"] += pf > pa
                s["pf"] += pf
                s["pa"] += pa
                s["f"].append("W" if pf > pa else "L")
    avg = tot / (2 * n) if n else 113.0
    K = 3.0

    def rate(v, p):
        return (v + K * avg) / (p + K)

    def form_of(tid, k=6):
        out = []
        for g in by_team[tid][-k:][::-1]:
            home = g["h"]["id"] == tid
            gf, ga = (g["hs"], g["as"]) if home else (g["as"], g["hs"])
            out.append({"d": g["d"], "lg": "nba", "o": "b" + g["a" if home else "h"]["id"],
                        "ha": "H" if home else "A", "gf": gf, "ga": ga, "r": "W" if gf > ga else "L"})
        return out

    def split(s):
        return {"p": s["p"], "w": s["w"], "l": s["p"] - s["w"], "pf": s["pf"], "pa": s["pa"]}

    teams = {}
    for e in allev:
        for s in ("h", "a"):
            teams["b" + e[s]["id"]] = {"n": e[s]["n"], "s": e[s]["s"], "l": e[s]["l"]}
    odds = dict(pmap(load_odds, up))
    summ = dict(pmap(bb_summary, [m["id"] for m in up]))
    try:
        nes_bb = nesine_load()["bb"]
    except Exception:
        nes_bb = []
    # dinlenme: takimin bu mactan onceki son maci (oynanmis ya da programda) kac gun once
    sched = defaultdict(list)
    for e in allev:
        if not any(w in (e["status"] or "") for w in ("POSTPONED", "CANCEL")):
            sched[e["h"]["id"]].append(e["dt"])
            sched[e["a"]["id"]].append(e["dt"])

    def rest_days(tid, dt):
        prev = [x for x in sched[tid] if x < dt - timedelta(hours=2)]
        # NBA sayimi: art arda gunlerde mac = 0 gun dinlenme
        return None if not prev else max(0, round((dt - prev[-1]).total_seconds() / 86400) - 1)

    def fatigue(r):
        return 0.0 if r is None else BB_B2B if r == 0 else BB_RESTED if r >= 3 else 0.0

    matches = []
    for m in up:
        hid, aid = m["h"]["id"], m["a"]["id"]
        h, a = st[hid]["all"], st[aid]["all"]
        eh = avg + (rate(h["pf"], h["p"]) - avg) + (rate(a["pa"], a["p"]) - avg) + 1.6
        ea = avg + (rate(a["pf"], a["p"]) - avg) + (rate(h["pa"], h["p"]) - avg) - 1.6
        model = [round(eh, 1), round(ea, 1)]
        est = {"pw": (eh - ea, eh + ea)}              # ajan tahminleri: (sayi farki, toplam sayi)
        alt = (odds.get(m["id"]) or {}).get("alt")
        if not alt and nes_bb:
            no = nes_find(nes_bb, m["dt"], [m["h"]["n"], m["h"]["s"]], [m["a"]["n"], m["a"]["s"]])
            if no and no.get("1") and no.get("2"):
                alt = dict(no, name="Nesine")
        if alt:
            i1, i2 = 1 / alt["1"], 1 / alt["2"]
            q1 = i1 / (i1 + i2)
            # piyasa olasiligindan sayi farki (sd 12.5) ve varsa toplam cizgisi
            lo, hi = -40.0, 40.0
            for _ in range(40):
                mid = (lo + hi) / 2
                if phi(mid / 12.5) < q1:
                    lo = mid
                else:
                    hi = mid
            margin = 0.75 * lo + 0.25 * (eh - ea)
            total = 0.75 * alt["line"] + 0.25 * (eh + ea) if alt.get("line") else eh + ea
            eh, ea = (total + margin) / 2, (total - margin) / 2
        p1 = phi((eh - ea) / 12.5)
        total = eh + ea
        if alt:
            o = {"1": alt["1"], "2": alt["2"]}
            src = alt["name"]
        else:
            o = {"1": odd(p1), "2": odd(1 - p1)}
            src = "model"
        if alt and alt.get("line"):
            line = alt["line"]
            o["BO"], o["BU"] = alt["O"], alt["U"]
        else:
            line = round(total) + 0.5
        po = 1 - phi((line - total) / 18.5)
        if "BO" not in o:
            o["BO"], o["BU"] = odd(po), odd(1 - po)
        sh, sa = round(eh), round(ea)
        if sh == sa:
            sh += 1 if p1 >= 0.5 else -1
        sm = summ.get(m["id"]) or {}
        side = lambda tid, k, dflt: (sm.get(tid) or {}).get(k) or dflt
        # --- ajan ekibi ---
        fh, fa = form_of(hid), form_of(aid)
        if len(fh) >= 3 and len(fa) >= 3:
            av = lambda f, k: sum(x[k] for x in f) / len(f)
            fe_h = (av(fh, "gf") + av(fa, "ga")) / 2 + 1.6
            fe_a = (av(fa, "gf") + av(fh, "ga")) / 2 - 1.6
            est["fm"] = (fe_h - fe_a, fe_h + fe_a)
        hs_, as__ = st[hid]["home"], st[aid]["away"]
        rest = [rest_days(hid, m["dt"]), rest_days(aid, m["dt"])]
        if hs_["p"] >= 3 and as__["p"] >= 3:
            re_h = (rate(hs_["pf"], hs_["p"]) + rate(as__["pa"], as__["p"])) / 2 + fatigue(rest[0])
            re_a = (rate(as__["pf"], as__["p"]) + rate(hs_["pa"], hs_["p"])) / 2 + fatigue(rest[1])
            est["rs"] = (re_h - re_a, re_h + re_a)
        pen = [bb_inj_penalty(side(hid, "inj", []), side(hid, "pl", [])),
               bb_inj_penalty(side(aid, "inj", []), side(aid, "pl", []))]
        if sm:                                        # sakatlik raporu gelmis maclarda
            pm, pt = est["pw"]
            est["in"] = (pm - pen[0] + pen[1], pt - 0.6 * (pen[0] + pen[1]))
        mkp = None
        if alt:                                       # yalnizca gercek site orani varsa
            mkp = {"1": q1, "2": 1 - q1}
            if alt.get("line") and alt.get("O") and alt.get("U"):
                io_, iu_ = 1 / alt["O"], 1 / alt["U"]
                mkp["BO"], mkp["BU"] = io_ / (io_ + iu_), iu_ / (io_ + iu_)
        pv = bb_agent_probs(est, line, mkp)
        # yayinlanan tahmin ajanlarin ortalamasidir: olasilik, sayi farki, toplam ve skor ayni kaynaktan gelir
        mean = lambda xs: sum(xs) / len(xs)
        p1 = mean([v["1"] for v in pv.values()])
        po = mean([v["BO"] for v in pv.values() if "BO" in v])
        cm = mean([v[0] for v in est.values()] + ([eh - ea] if alt else []))
        total = mean([v[1] for v in est.values()] + ([eh + ea] if alt else []))
        if (cm >= 0) != (p1 >= 0.5):                  # fark ile olasilik ayni tarafi gostersin
            cm = 0.5 if p1 >= 0.5 else -0.5
        sh, sa = round((total + cm) / 2), round((total - cm) / 2)
        if sh == sa or (sh > sa) != (p1 >= 0.5):
            sh, sa = (max(sh, sa) + (sh == sa), min(sh, sa)) if p1 >= 0.5 else (min(sh, sa), max(sh, sa) + (sh == sa))
        tk, tcons, tv, trow = bb_consensus(pv, o, line, (sh, sa))
        tp = (tcons, tk, o[tk])
        ok_ks = [k for k in ("1", "2", "BO", "BU") if o.get(k) and o[k] >= 1.3] or [k for k in ("1", "2", "BO", "BU") if o.get(k)]
        ag = {}
        for a_ in BB_AGENTS:
            ks_ = [k for k in ok_ks if k in (pv.get(a_) or {})]
            if ks_:
                bk = max(ks_, key=lambda k: pv[a_][k])
                ag[a_] = [bk, round(pv[a_][bk], 3)]
        n_out = lambda tid: sum(1 for x in side(tid, "inj", []) if "out" in (x.get("s") or "").lower())
        h2h = [{"d": g["d"], "lg": "nba", "h": "b" + g["h"]["id"], "a": "b" + g["a"]["id"], "hs": g["hs"], "as": g["as"]}
               for g in by_team[hid] if {g["h"]["id"], g["a"]["id"]} == {hid, aid}][-6:][::-1]
        matches.append({"id": "b" + m["id"], "sport": "bb", "lg": "nba", "d": m["d"], "h": "b" + hid,
                        "a": "b" + aid, "v": m["v"], "src": src, "o": o, "line": line,
                        "p": {"p1": round(p1, 4), "p2": round(1 - p1, 4), "score": [sh, sa], "total": round(total, 1),
                              "margin": round(cm, 1), "po": round(po, 4), "model": model},
                        "tip": {"k": tp[1], "p": round(tp[0], 4), "o": tp[2], "v": tv, "ag": trow},
                        "ag": ag, "agx": {"rest": rest, "out": [n_out(hid), n_out(aid)],
                                          "pen": [round(pen[0], 1), round(pen[1], 1)],
                                          # Analiz sekmesi: her ajanin (sayi farki, toplam) tahmini, lig ortalamasi, toplam cizgisinin kaynagi
                                          "est": {a_: [round(v[0], 1), round(v[1], 1)] for a_, v in est.items()},
                                          "avg": round(avg, 1), "lsrc": alt["name"] if alt and alt.get("line") else "model"},
                        "f": {"h": fh, "a": fa}, "h2h": h2h,
                        "st": {"h": split(st[hid]["home"]), "a": split(st[aid]["away"]),
                               "ha": split(st[hid]["all"]), "aa": split(st[aid]["all"])},
                        "pl": {"h": side(hid, "pl", []), "a": side(aid, "pl", [])},
                        "inj": {"h": side(hid, "inj", []), "a": side(aid, "inj", [])},
                        "ts": {"h": side(hid, "ts", {}), "a": side(aid, "ts", {})}})
    cutoff = NOW - timedelta(days=RESULT_DAYS)
    results = [{"id": "b" + e["id"], "lg": "nba", "d": e["d"], "h": "b" + e["h"]["id"], "a": "b" + e["a"]["id"],
                "hs": e["hs"], "as": e["as"]} for e in done if e["dt"] >= cutoff][::-1]
    tables = {}
    for k in ("all", "home", "away"):
        tables[k] = sorted(({"t": "b" + tid, "p": s[k]["p"], "w": s[k]["w"], "l": s[k]["p"] - s[k]["w"],
                             "pf": round(s[k]["pf"] / s[k]["p"], 1), "pa": round(s[k]["pa"] / s[k]["p"], 1),
                             "f": s[k]["f"][-5:]} for tid, s in st.items() if s[k]["p"]),
                           key=lambda r: (-r["w"] / r["p"], -r["w"], -(r["pf"] - r["pa"])))
    print(f"   NBA: {len(matches)} mac, {len(results)} sonuc", flush=True)
    return {"teams": teams, "matches": matches, "results": results, "table": tables["all"], "tables": tables,
            "_done": {"b" + e["id"]: e for e in done}}


# ---- Ana akis --------------------------------------------------------------
def extras(matches, allev, done, by_team, lg_done, tables, src_team):
    """Analize ek bilgiler (extra.py): biri okunamazsa digerleri ve bulten etkilenmez."""
    for m in matches:
        m["_dt"] = pdate(m["d"])
    ddir = os.path.join(ROOT, "data")

    def cal():
        st = XT.cal_update(cache_read(CAL), NOW, P_CAL, {e["id"]: e for e in done}, wins_x)
        CAL_F[0] = st["f"]
        for m in matches:
            if m.get("src") == "model" or m["_dt"] <= NOW:
                continue
            mk = v4_markets(m)
            if "mk" in mk["P"] and len(mk["P"]) >= 3:
                XT.cal_add(st, m, {k: v[1] for k, v in v4_probs(mk).items()}, mk["O"])
        cache_write(CAL, st)
        return f"{len(st['p'])} mac bekliyor, {sum(r[0] for d in st['n'].values() for r in d.values())} secenek olculdu, {len(st['f'])} carpan"

    def mv():
        p = os.path.join(ddir, "move.json")
        cache_write(p, XT.moves(cache_read(p) or {}, matches, NOW))
        return f"{sum(1 for m in matches if m.get('mv'))} macta degisim"

    def ck():
        lgs = {m["lg"] for m in matches if m["id"][:1] not in "TN"}
        ck_backfill(done, lgs)
        n, LG_ = 0, {l: XT.ck_league(lg_done.get(l) or []) for l in lgs}
        for m in matches:
            r = XT.ck_match(by_team, LG_.get(m["lg"]), m["h"], m["a"])
            if r:
                m["ck"], n = r, n + 1
        return f"{n} mac"

    def rf():
        return "%d/%d mac" % XT.referees(matches, cache_read, cache_write, NOW, CACHE)

    def im():
        sched, n = defaultdict(list), 0
        for e in allev:
            if e["dt"] > NOW and e.get("state") == "pre":
                for s in ("h", "a"):
                    sched[e[s]["id"]].append((e["dt"], e["lg"]))
        for m in matches:
            r = XT.importance(m, src_team[m["h"]]["n"], src_team[m["a"]]["n"], (tables.get(m["lg"]) or {}).get("all"), sched)
            if r:
                m["im"], n = r, n + 1
        return f"{n} mac"

    def lu():
        p = os.path.join(ddir, "lu.json")
        r = XT.lu_plan(matches, cache_read(p) or {}, NOW)
        cache_write(p, r)
        return f"{len(r)} macin duzenli oyunculari"

    for nm, f in (("Ihtimal duzeltme", cal), ("Oran hareketi", mv), ("Korner / kart", ck), ("Hakem", rf), ("Macin onemi", im), ("Kadro kontrolu", lu)):
        try:
            print(f"   {nm}: {f()}", flush=True)
        except Exception as ex:
            print(f"   {nm} atlandi: {ex!r}", flush=True)
    for m in matches:
        m.pop("_dt", None)


def main():
    t0 = time.time()
    print("Analiz365 guncelleme basladi:", NOW.strftime("%Y-%m-%d %H:%M UTC"), flush=True)
    start = datetime.strptime(HISTORY_START, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    end = NOW + timedelta(days=DAYS_AHEAD + 1)
    days, d = [], start
    while d <= end:
        days.append(d)
        d += timedelta(days=1)
    jobs = [(lg["id"], day) for lg in LEAGUES if not lg["tsdb"] for day in days]
    print(f"1/6 Fikstur ve sonuclar ({len(jobs)} gun-lig)...", flush=True)
    events = {}
    for evs in pmap(load_day, jobs, "fikstur"):
        for e in evs:
            events[e["id"]] = e
    for lg in LEAGUES:
        if lg["tsdb"]:
            evs = tsdb_events(lg)
            hist_ = tsdb_history(lg)
            print(f"   {lg['n']['tr']}: {len(evs)} mac (TheSportsDB), gecen sezondan {len(hist_)}", flush=True)
            for e in hist_ + evs:
                events[e["id"]] = e
    try:
        next_round(events)
    except Exception as ex:
        print("   Devre arasi maclari atlandi:", repr(ex), flush=True)
    allev = sorted(events.values(), key=lambda e: e["d"])
    for e in allev:
        e["dt"] = pdate(e["d"])
    try:                                             # Nesine'de acilan diger ligler
        nx_, np_ = nesx_events(allev, nesine_load()["fb"])
        for e in nx_ + np_:
            e["dt"] = pdate(e["d"])
            events[e["id"]] = e
        allev = sorted(events.values(), key=lambda e: e["d"])
    except Exception as ex:
        print("   Nesine ligleri atlandi:", repr(ex), flush=True)
    try:
        fix_times(allev)
    except Exception as ex:
        print("   Baslama saatleri denetlenemedi:", ex, flush=True)
    allev.sort(key=lambda e: e["d"])
    hv_ = cache_read(HALVES) or {}
    for e in allev:                                  # daha once tamamlanan alt lig ilk yari skorlari
        if e["id"] in hv_ and not e.get("h1"):
            half_apply(e, hv_[e["id"]])
        if e["id"] in FIX_RES and e["status"] not in FINAL:
            half_apply(e, FIX_RES[e["id"]])
    done = [e for e in allev if e["status"] in FINAL]
    upcoming = [e for e in allev if e["state"] == "pre" and e["status"] == "STATUS_SCHEDULED"
                and NOW - timedelta(hours=1) <= e["dt"] <= horizon(e["lg"])]
    print(f"   {len(done)} bitmis mac, {len(upcoming)} bulten maci", flush=True)

    src_team = {}
    for e in allev:
        for s in ("h", "a"):
            src_team[e[s]["id"]] = e[s]
    teams = {}

    def use(tid):
        if tid not in teams and tid in src_team:
            t = src_team[tid]
            teams[tid] = {"n": t["n"], "s": t["s"], "l": t["l"]}

    by_team = defaultdict(list)
    for e in done:
        by_team[e["h"]["id"]].append(e)
        by_team[e["a"]["id"]].append(e)

    tables, lstats, fstr, mxfit = {}, {}, {}, {}
    lg_done = defaultdict(list)
    for e in done:
        lg_done[e["lg"]].append(e)
    load_pins()
    for lg in LEAGUES:
        lid = lg["id"]
        season = [e for e in done if e["lg"] == lid and e["dt"] >= SEASON_START]
        slug = ""
        if lg["cup"]:
            nxt = [e for e in upcoming if e["lg"] == lid]
            ref = nxt[0] if nxt else (season[-1] if season else None)
            slug = ref["slug"] if ref else ""
            season = [e for e in season if e["slug"] == slug] or season
            if not any(w in slug for w in ("league", "group")):
                slug = ""
        ids = {e[s]["id"] for e in season for s in ("h", "a")}
        if ids and lg["table"] and not lg["nat"] and (not lg["cup"] or slug):
            tables[lid] = build_tables(season, ids)
            for t in ids:
                use(t)
        lstats[lid] = team_stats(season)
        long_ = lg_done[lid] if len(season) >= 10 else season      # gecen sezon dahil: ajanlarin takim hafizasi
        fstr[lid] = fenasi_strengths(long_, lstats[lid][1], lstats[lid][2])
        mxfit[lid] = maher_fit(long_, NOW)

    print("2/6 Oranlar (bet365 / diger saglayicilar)...", flush=True)
    odds = dict(pmap(load_odds, upcoming, "oran"))
    nb = sum(1 for v in odds.values() if "b365" in v)
    na = sum(1 for v in odds.values() if "b365" not in v and "alt" in v)
    print(f"   ESPN akisi: {nb} macta bet365, {na} macta diger saglayici", flush=True)

    nes_odds, nes_code, nes_x = {}, {}, {}
    try:
        nes_fb = nesine_load()["fb"]
        by_code = {str(x.get("c")): x for x in nes_fb}
        tr_nat = {}
        if nes_fb:
            try:
                cidx = make_index(country_rows(), drop=False)
            except Exception:
                cidx = {}
            for e in upcoming:
                if LGMAP[e["lg"]]["nat"]:
                    for sd in ("h", "a"):
                        rec = cidx.get(norm(NAT_ALIAS.get(e[sd]["n"], e[sd]["n"]), False))
                        if rec and rec[1]["tr"]:
                            tr_nat[e[sd]["id"]] = rec[1]["tr"]
        for e in upcoming:
            names = lambda t: [x for x in (t["n"], t["s"], tr_nat.get(t["id"]), NES_ALIAS.get(t["n"])) if x]
            ne_ = by_code.get(e["c"]) if e["id"][:1] == "N" else nes_find(nes_fb, e["dt"], names(e["h"]), names(e["a"]), full=True)
            no = ne_["o"] if ne_ else None
            if ne_ and ne_.get("c"):
                nes_code[e["id"]] = str(ne_["c"])
                nes_x[e["id"]] = ne_
            if no and all(k in no for k in ("1", "X", "2")):
                nes_odds[e["id"]] = no
        print(f"   Nesine: bultendeki {len(nes_fb)} futbol macindan {len(nes_odds)} tanesi eslesti", flush=True)
    except Exception as ex:
        print("   Nesine atlandi:", ex, flush=True)
    try:
        for e in fill_halves(allev, nes_code, lambda t: [x for x in (t["n"], t["s"], NES_ALIAS.get(t["n"])) if x]):
            done.append(e)
            by_team[e["h"]["id"]].append(e)
            by_team[e["a"]["id"]].append(e)
        done.sort(key=lambda e: e["d"])
    except Exception as ex:
        print("   Ilk yari skorlari tamamlanamadi:", ex, flush=True)

    print("3/6 Kadrolar ve oyuncu istatistikleri...", flush=True)
    soon = [m for m in upcoming if m["dt"] <= NOW + timedelta(days=DETAIL_DAYS) and not LGMAP[m["lg"]]["tsdb"]]
    need = {}
    for m in soon:
        n_games = 3 if LGMAP[m["lg"]]["tier"] == 1 else 1
        for s in ("h", "a"):
            for g in by_team[m[s]["id"]][-n_games:]:
                if g["id"][:1] not in "TNH":
                    need[g["id"]] = (g["lg"], g["id"])
    lineups = dict(pmap(load_lineup, list(need.values()), "kadro"))
    rjobs = sorted({(m["lg"], m[s]["id"]) for m in soon for s in ("h", "a")})
    rosters = dict(pmap(load_roster, rjobs, "oyuncu"))

    # gercek eksik listesi (API-Football); tahmin istekleri kullanilmadigi icin artik cagrilmiyor (kotayi harciyordu)
    absn = load_nes_absences(upcoming, nes_code)   # once Nesine istatistik (anahtarsiz, maca bagli resmi liste)
    rest_ = [m for m in upcoming if m["id"] not in absn]
    for k_, v_ in (load_fm_absences(rest_).items() if rest_ else ()):     # sonra FotMob
        absn[k_] = v_
    rest_ = [m for m in upcoming if m["id"] not in absn]
    if APF_KEY and rest_:
        for k_, v_ in load_apf_absences(rest_).items():
            v_["s"] = "apf"
            absn[k_] = v_
    print(f"   Eksik listesi: Nesine {NS_STAT['n']}/{NS_STAT['try']} mac" + (f" [{NS_STAT['err']}]" if NS_STAT["err"] else "")
          + f", FotMob {FM_STAT['n']} mac (eslesen {FM_STAT['pick']}/{FM_STAT['fx']})"
          + (f" [{FM_STAT['err']}]" if FM_STAT["err"] else "") + f", API-Football {APF_STAT['n']} mac", flush=True)

    print("4/6 Tahminler ve analiz...", flush=True)
    if os.getenv("ANALIZ_TUNE"):                     # gelistirme: Fenasi ayarlarini geriye donuk testle karsilastir
        global FN_K, FN_HALF
        for FN_K, FN_HALF in ((4, 150), (4, 9999), (8, 150), (8, 9999), (12, 9999), (6, 300), (10, 300), (16, 9999)):
            r = backtest_agents(done)["fn"]
            print(f"   TUNE K={FN_K} yari omur={FN_HALF}: {r['hit']}/{r['n']} = {r['hit'] / r['n']:.3f}, ust/alt {r['ou'] / r['n']:.3f}, Brier {r['br']}", flush=True)
        sys.exit(0)
    agbt, mem = {}, mem_load()
    try:
        mem, log_ = mem_load(), []
        if mem["t"]:
            agbt = backtest_agents([e for e in done if e["id"][:1] not in "NH"], log=log_)
        else:                                        # ilk kurulus: defter bu sezonun tum maclariyla doldurulur
            backtest_agents(done, days=200, log=log_)
            agbt = backtest_agents([e for e in done if e["id"][:1] not in "NH"])
        print(f"   Takim hafizasi: {mem_learn(mem, log_)} yeni tahmin islendi, {len(mem['t'])} takim hatirlaniyor", flush=True)
        brs = [r["br"] for r in agbt.values() if r["n"] >= 100 and r["br"]]
        if brs:
            for a_, r in agbt.items():
                if r["n"] >= 100 and r["br"]:
                    AG_W[a_] = round(math.exp(-10 * (r["br"] - min(brs))), 3)
            if not (agbt.get("mk", {}).get("n", 0) >= 100 and agbt["mk"]["br"]):
                AG_W["mk"] = round(max(AG_W[a_] for a_ in ("fn", "st", "fm")) * 1.15, 3)   # yeterli arsiv yoksa: en iyi modelden biraz agir
        AG_W["mk"] = round(sum(AG_W[a_] for a_ in ("fn", "st", "fm", "el")) * MK_SHARE / (1 - MK_SHARE), 3)
        print("   Geriye donuk test (45 gun): " + ", ".join(
            f"{a_} {r['hit']}/{r['n']} Brier {r['br']} agirlik {AG_W[a_]}" for a_, r in agbt.items()), flush=True)
    except Exception as ex:
        print("   geriye donuk test atlandi:", ex, flush=True)

    ELO_R.clear()
    ELO_N.clear()
    ELO_M.clear()
    r_, n_, m_ = elo_walk(done, ELO_GS[0])
    ELO_R.update(r_)
    ELO_N.update(n_)
    ELO_M.update(m_)
    print(f"   Elo: {len(ELO_R)} takim puanlandi, gol katsayisi {ELO_GS[0]}", flush=True)

    def form_of(tid, n=6):
        out = []
        for g in by_team[tid][-n:][::-1]:
            home = g["h"]["id"] == tid
            gf, ga = (g["hs"], g["as"]) if home else (g["as"], g["hs"])
            opp = g["a" if home else "h"]["id"]
            use(opp)
            out.append({"d": g["d"], "lg": g["lg"], "o": opp, "ha": "H" if home else "A", "gf": gf, "ga": ga,
                        "r": "W" if gf > ga else "D" if gf == ga else "L"})
        return out

    def form_ratio(f):
        f = f[:5]
        if not f:
            return 0.5
        return sum(3 if x["r"] == "W" else 1 if x["r"] == "D" else 0 for x in f) / (3 * len(f))

    def squad(tid, lg):
        games = by_team[tid][-3:]
        lus = [(g, (lineups.get(g["id"]) or {}).get(tid)) for g in games]
        lus = [(g, l) for g, l in lus if l]
        if not lus:
            return None
        g, last = lus[-1]
        home = g["h"]["id"] == tid
        out = []
        same = [(gg, l) for gg, l in lus if gg["lg"] == lg]
        if same:
            for nm in same[-1][1].get("red", []):
                out.append({"n": nm, "w": "red"})
        prev = lus[:-1]
        if len(prev) >= 2:
            insq = {p["n"] for p in last["xi"]} | set(last.get("bench", []))
            cnt = defaultdict(int)
            for _, l in prev:
                for p in l["xi"]:
                    cnt[p["n"]] += 1
            for nm, c in cnt.items():
                if c == len(prev) and nm not in insq and not any(o["n"] == nm for o in out):
                    out.append({"n": nm, "w": "absent"})
        opp = g["a" if home else "h"]["id"]
        use(opp)
        return {"f": last["f"], "d": g["d"], "o": opp, "xi": sorted(last["xi"], key=lambda p: p["o"]), "out": out}

    matches = []
    for m in upcoming:
        lid = m["lg"]
        lg = LGMAP[lid]
        st, avg_h, avg_a = lstats[lid]
        hid, aid = m["h"]["id"], m["a"]["id"]
        use(hid)
        use(aid)
        fh, fa = form_of(hid), form_of(aid)
        old_l = model_lambdas(st, avg_h, avg_a, hid, aid, form_ratio(fh), form_ratio(fa))
        mx_l = maher_lambdas(mxfit.get(lid), hid, aid)
        lh, la = blend_lambdas({"mx": mx_l, "old": old_l, "fm": form_lambdas(fh, fa)})
        o = odds.get(m["id"]) or {}
        b365, alt, nes = o.get("b365"), o.get("alt"), nes_odds.get(m["id"])
        # oncelik: bet365 > Nesine > diger saglayici (or. DraftKings) > Analiz365 modeli
        ref = b365 or nes or alt
        ref_name = "bet365" if b365 else "Nesine" if nes else alt["name"] if alt else "model"
        if ref:
            inv = [1 / ref["1"], 1 / ref["X"], 1 / ref["2"]]
            sm_ = sum(inv)
            mh, ma = market_lambdas(inv[0] / sm_, inv[1] / sm_, inv[2] / sm_)
            w = (0.75 if lg["cup"] else 0.5) if b365 else (0.9 if lg["cup"] else 0.6)
            lh, la = w * mh + (1 - w) * lh, w * ma + (1 - w) * la
        p = predict(lh, la)
        sc_, sp_, _ = consistent_score(full_matrix(lh, la))
        p["score"], p["sp"] = sc_, round(sp_, 4)
        p["ht"] = consistent_ht(lh, la, sc_)
        mk, ss = {}, {"ms": ref_name}
        if ref:
            mk.update({k: ref[k] for k in ("1", "X", "2")})
        else:
            mk.update({"1": odd(p["p1"]), "X": odd(p["px"]), "2": odd(p["p2"])})

        def pick(keys, cands):
            """Bir pazar grubunun tum secenekleri ayni kaynaktan gelir."""
            for name, src_ in cands:
                if src_ and all(src_.get(k) for k in keys):
                    return name, {k: src_[k] for k in keys}
            return "model", None

        dc_p = {"1X": p["p1"] + p["px"], "12": p["p1"] + p["p2"], "X2": p["px"] + p["p2"]}
        ss["dc"], got = pick(("1X", "12", "X2"), (("bet365", b365), ("Nesine", nes)))
        mk.update(got or {k: odd(v) for k, v in dc_p.items()})
        alt25 = {"O2.5": alt["O"], "U2.5": alt["U"]} if alt and alt.get("line") == 2.5 and alt.get("O") and alt.get("U") else None
        for n, key in ((1, "o15"), (2, "o25"), (3, "o35")):
            ks = (f"O{n}.5", f"U{n}.5")
            cands = [("bet365", b365), ("Nesine", nes)] + ([(alt["name"], alt25)] if n == 2 and alt25 else [])
            ss[f"ou{n}5"], got = pick(ks, cands)
            mk.update(got or {ks[0]: odd(p[key]), ks[1]: odd(1 - p[key])})
        ou_src = ss["ou25"]
        ss["kg"], got = pick(("KGV", "KGY"), (("Nesine", nes),))
        mk.update(got or {"KGV": odd(p["btts"]), "KGY": odd(1 - p["btts"])})
        # cifte sans iki sonucu birden kapsar: orani her iki tek sonuc oranindan da dusuk olmalidir
        for k_, (a_, b_) in (("1X", ("1", "X")), ("12", ("1", "2")), ("X2", ("X", "2"))):
            if mk.get(k_) and mk.get(a_) and mk.get(b_) and mk[k_] > min(mk[a_], mk[b_]) - 0.005:
                mk[k_] = round(max(1.01, 1 / (1 / mk[a_] + 1 / mk[b_])), 2)
        h2h = []
        for g in by_team[hid]:
            if {g["h"]["id"], g["a"]["id"]} == {hid, aid}:
                h2h.append({"d": g["d"], "lg": g["lg"], "h": g["h"]["id"], "a": g["a"]["id"],
                            "hs": g["hs"], "as": g["as"]})
        h2h = h2h[-6:][::-1]
        detail = m["dt"] <= NOW + timedelta(days=DETAIL_DAYS)
        sqh, sqa = (squad(hid, lid), squad(aid, lid)) if detail else (None, None)
        ab = absn.get(m["id"])
        if ab is not None:                           # resmi eksik listesi: kadro tahmininin yerine gecer
            for sq_, k_ in ((sqh, "h"), (sqa, "a")):  # izlenmeyen takimda (None) kadro tahmini kalir
                if sq_ and ab[k_] is not None:
                    sq_["out"] = ab[k_]
            real_ = lambda L, sq_: {"out": [x for x in L if x["w"] != "doubt"]} if L is not None else sq_   # suphe modele katilmaz
            fnl = fenasi_lambdas(fstr[lid], avg_h, avg_a, hid, aid, by_team, lg, m["dt"], real_(ab["h"], sqh), real_(ab["a"], sqa))
        else:
            fnl = fenasi_lambdas(fstr[lid], avg_h, avg_a, hid, aid, by_team, lg, m["dt"], sqh, sqa)
        rec = {"id": m["id"], "lg": lid, "d": m["d"], "h": hid, "a": aid, "v": m["v"],
               "src": ref_name, "ou": ou_src, "ss": ss,
               "o": mk, "p": p, "f": {"h": fh, "a": fa}, "h2h": h2h, "mq": sharp_market(b365, alt, nes),
               "st": {"h": dict(st[hid]["home"]), "a": dict(st[aid]["away"])},
               "sq": {"h": sqh, "a": sqa},
               "pl": {"h": rosters.get((lid, hid), []), "a": rosters.get((lid, aid), [])}}
        if m.get("tr"):
            rec["tr"] = m["tr"]
        if ab is not None:
            rec["ab"] = ab                           # resmi eksikler (analiz sayfasinda dogrudan gosterilir)
        # ilk yari sonucu ve IY/MS: Nesine orani varsa o, yoksa model
        hp_iy, hp_hf = half_probs(p["lh"], p["la"])
        rec["xo"] = {"iy": (nes or {}).get("iy") or [odd(x) for x in hp_iy],
                     "hf": (nes or {}).get("hf") or [odd(x) for x in hp_hf],
                     "sk": (nes or {}).get("sk") or None,
                     "s": ["Nesine" if (nes or {}).get("iy") else "model", "Nesine" if (nes or {}).get("hf") else "model"]}
        rec["xp"] = {"iy": [round(x, 3) for x in hp_iy], "hf": [round(x, 3) for x in hp_hf]}
        if (nes or {}).get("iyk"):                    # ilk yari alt/ust ve ilk yari KG: gercek Nesine orani
            rec["xo"]["k"] = {k_: v_ for k_, v_ in nes["iyk"].items() if k_ in IYK_KEYS}
        if mx_l and ab is not None:                   # istatistik modeli de resmi eksikleri hesaba katar (Fenasi ile ayni kural)
            wn_ = [sum(x.get("k", 1) for x in (ab[s_] or []) if x["w"] != "doubt") for s_ in ("h", "a")]
            mx_l = (mx_l[0] * max(0.85, 1 - 0.04 * wn_[0]) * min(1.08, 1 + 0.015 * wn_[1]),
                    mx_l[1] * max(0.85, 1 - 0.04 * wn_[1]) * min(1.08, 1 + 0.015 * wn_[0]))
        if mx_l:
            rec["mx"] = [round(mx_l[0], 3), round(mx_l[1], 3)]
        if nes_code.get(m["id"]):
            rec["nc"] = nes_code[m["id"]]
            nx_ = nes_x.get(m["id"]) or {}
            if nx_.get("x"):
                rec["mo"] = nx_["x"]                 # diger tum gercek pazarlar (mac sayfasi, Oranlar sekmesi)
            if nx_.get("pk"):
                rec["pk"] = nx_["pk"]                # yalnizca kupon kurarken kullanilir, siteye yazilmaz
            if nx_.get("pc"):
                rec["pc"] = round(nx_["pc"], 1)      # iddaa kuponlarinin yuzde kacinda bu mac var
        if ELO_N[hid] >= ELO_MIN and ELO_N[aid] >= ELO_MIN:   # Kemal: [ev xG, dep xG, ev puani, dep puani]
            el_, em_ = elo_lambdas(ELO_R[hid], ELO_R[aid], avg_h, avg_a), elo_mem(ELO_M, hid, aid, m["dt"])
            el_ = (_clampl(el_[0] * em_[0]), _clampl(el_[1] * em_[1]))
            rec["el"] = [round(el_[0], 3), round(el_[1], 3), round(ELO_R[hid]), round(ELO_R[aid])]
        if fnl:
            rec["fn"] = [fnl[0], fnl[1]]
            rec["agx"] = {"rest": fnl[2], "out": fnl[3]}
        # Analiz365 = analizci heyetinin agirlikli ortak dagilimi (tek kaynak)
        lam_ = {}
        pv_ = agent_probs(rec, lam_)
        if lam_:
            p = rec["p"] = committee_p(lam_, {a: v for a, v in pv_.items() if a in lam_}, mid=m["id"])
            pv0 = _pvec(p)
            for grp, ks_ in (("ms", ("1", "X", "2")), ("dc", ("1X", "12", "X2")), ("ou15", ("O1.5", "U1.5")),
                             ("ou25", ("O2.5", "U2.5")), ("ou35", ("O3.5", "U3.5")), ("kg", ("KGV", "KGY"))):
                if ss.get(grp, "model") == "model":    # site orani olmayan pazarlar heyetin olasiligindan
                    for k_ in ks_:
                        mk[k_] = odd(pv0[k_])
            hp_iy, hp_hf = half_probs(p["lh"], p["la"])
            if rec["xo"]["s"][0] == "model":
                rec["xo"]["iy"] = [odd(x) for x in hp_iy]
            if rec["xo"]["s"][1] == "model":
                rec["xo"]["hf"] = [odd(x) for x in hp_hf]
            rec["xp"] = {"iy": [round(x, 3) for x in hp_iy], "hf": [round(x, 3) for x in hp_hf]}
        for k_, (a_, b_) in (("1X", ("1", "X")), ("12", ("1", "2")), ("X2", ("X", "2"))):
            if mk.get(k_) and mk.get(a_) and mk.get(b_) and mk[k_] > min(mk[a_], mk[b_]) - 0.005:
                mk[k_] = round(max(1.01, 1 / (1 / mk[a_] + 1 / mk[b_])), 2)
        rec["ag"] = agent_best(rec)
        rec["av"] = {a: [round(1000 * v[k]) for k in AG_KEYS] for a, v in pv_.items()}
        if "mk" in pv_:                              # birlestirmeden onceki kendi gol beklentileri + piyasaninki
            own_ = {}
            agent_probs({**rec, "src": "model"}, own_)
            rec["own"] = {a: [round(x, 2) for x in l_] for a, l_ in own_.items()}
        rec["cons"] = analiz_tip(rec)
        mv_ = mem_view(mem, hid, aid)
        if mv_:
            rec["mem"] = mv_
        matches.append(rec)

    cutoff = NOW - timedelta(days=RESULT_DAYS)
    results = []
    for e in done:
        if e["dt"] >= cutoff and e["id"][:1] != "H":     # H: yalnizca takim gecmisi (sitede yayinlanmamis mac)
            use(e["h"]["id"])
            use(e["a"]["id"])
            results.append({"id": e["id"], "lg": e["lg"], "d": e["d"], "h": e["h"]["id"], "a": e["a"]["id"],
                            "hs": e["hs"], "as": e["as"]})
            if e.get("h1"):                           # ilk yari skoru: IY / IY-MS secimlerini sonuclandirmak icin
                results[-1]["h1"] = list(e["h1"])
    results.reverse()

    cs = defaultdict(int)
    for m in matches:
        cs[m["src"]] += 1
    print("   Mac sonucu orani kaynagi: " + ", ".join(f"{k} {v}" for k, v in sorted(cs.items(), key=lambda x: -x[1])), flush=True)
    print("5/6 Takim adlari (TR / RU / TM)...", flush=True)
    up_ids = {m["id"] for m in upcoming}
    recent = []
    for e in allev:
        if e["id"] in up_ids or e["status"] in FINAL or not (NOW - timedelta(hours=20) <= e["dt"] <= NOW + timedelta(hours=1)):
            continue
        if any(w in (e["status"] or "") for w in ("POSTPONED", "CANCEL", "ABANDON", "SUSPEND")):
            continue
        use(e["h"]["id"])
        use(e["a"]["id"])
        recent.append({"id": e["id"], "lg": e["lg"], "d": e["d"], "h": e["h"]["id"], "a": e["a"]["id"]})
        if e.get("tr"):
            recent[-1]["tr"] = e["tr"]
    print("6/6 Basketbol (NBA)...", flush=True)
    try:
        bb = basketball()
    except Exception as ex:
        print("   basketbol atlandi:", ex, flush=True)
        bb = None
    extras(matches, allev, done, by_team, lg_done, tables, src_team)
    molla_data = molla(matches, {e["id"]: e for e in done}, src_team, use, bb)
    try:
        daily = daily_picks(matches, {e["id"]: e for e in done}, src_team)
        for x in [x for v in daily.values() for x in v]:
            use(x["h"])
            use(x["a"])
        print("   Gunun secimleri: " + ", ".join(f"{d} {len(v)}" for d, v in list(daily.items())[-4:]), flush=True)
    except Exception as ex:
        print("   gunun secimleri atlandi:", ex, flush=True)
        daily = {}
    # veri kaynagi sagligi: bir kaynak sessizce bosalirsa (eksik listesi, Nesine oranlari, populer kuponlar)
    # sitede ve gunlukte uyari cikar; boylece analizler eksik veriyle calisirken fark edilir
    health = []
    soon_n = sum(1 for m in matches if pdate(m["d"]) <= NOW + timedelta(hours=48))
    if soon_n >= 20 and not [m for m in matches if m.get("ab")]:
        health.append("inj")
    if soon_n >= 20 and len(nes_odds) < 0.2 * soon_n:
        health.append("nes")
    if _nes_pop[0] is not None and not _nes_pop[0].get("cp"):
        health.append("pop")
    for h_ in health:
        print(f"   UYARI: veri kaynagi bos -> {h_}", flush=True)
    try:
        clv = clv_stats(cache_read(MOLLA) or {})
    except Exception as ex:
        print("   kapanis orani karnesi atlandi:", ex, flush=True)
        clv = {}
    nat_ids = {e[s]["id"] for e in allev if LGMAP[e["lg"]]["nat"] for s in ("h", "a")}
    team_country = {e[s]["id"]: LG_COUNTRY[e["lg"]] for e in allev if e["lg"] in LG_COUNTRY for s in ("h", "a")}
    try:
        localize(teams, nat_ids, team_country)
    except Exception as ex:  # ceviri servisi kapaliysa bulten yine de uretilsin
        print("   isim cevirisi atlandi:", ex, flush=True)

    try:
        mem_coupons(mem, MEM_STATE[0] if MEM_STATE else cache_read(MOLLA) or {})
        mem_save(mem)
    except Exception as ex:
        print("   takim hafizasi kaydedilemedi:", ex, flush=True)

    # ---- tahmin arsivi: mac baslayana kadar son tahmin saklanir, sonra donar ----
    preds_path = os.path.join(ROOT, "data", "preds.json")
    preds = cache_read(preds_path) or {}
    for m in matches:
        pr_, k_, o_ = tip_of(m)
        preds[m["id"]] = {"d": m["d"], "lg": m["lg"], "sc": m["p"]["score"], "k": k_, "o": o_,
                          "t3": [x[:2] for x in m["p"]["top"][:3]],
                          "p": [m["p"]["p1"], m["p"]["px"], m["p"]["p2"]],
                          "ag": {a: v[0] for a, v in (m.get("ag") or {}).items() if v[0]}}
    for m in (bb or {}).get("matches", []):
        preds[m["id"]] = {"d": m["d"], "lg": "nba", "sc": m["p"]["score"], "k": m["tip"]["k"], "o": m["tip"]["o"],
                          "ln": m["line"], "p": [m["p"]["p1"], 0, m["p"]["p2"]],
                          "ag": {a: v[0] for a, v in (m.get("ag") or {}).items() if v[0]}}
    pkeep = (NOW - timedelta(days=45)).strftime("%Y-%m-%d")
    preds = {k: v for k, v in preds.items() if v["d"][:10] >= pkeep}
    cache_write(preds_path, preds)

    # ---- oran arsivi: her pazar icin yayinlanan en yuksek oran (kupon dogrulamasi icin) ----
    odds_path = os.path.join(ROOT, "data", "odds.json")
    oarc = cache_read(odds_path) or {}
    for m in matches + (bb or {}).get("matches", []):
        rec = oarc.setdefault(m["id"], {"d": m["d"], "o": {}})
        rec["d"] = m["d"]
        for k, v in m["o"].items():
            if v and v > rec["o"].get(k, 0):
                rec["o"][k] = v
        if m.get("mq"):                              # mac oncesi son temiz piyasa olasiligi (ajan testi bunu kullanir)
            rec["q"] = m["mq"]
    oarc = {k: v for k, v in oarc.items() if v["d"][:10] >= pkeep}
    cache_write(odds_path, oarc)

    def attach(rows):
        for r in rows:
            pv = preds.get(r["id"])
            if pv:
                r["pr"] = {"sc": pv["sc"], "k": pv["k"], "o": pv["o"]}
                if "ln" in pv:
                    r["pr"]["ln"] = pv["ln"]

    attach(results)
    if bb:
        attach(bb["results"])

    # ---- sitenin son 30 gunluk isabeti (futbol) ----
    acc = {"n": 0, "tip": 0, "res": 0, "sc": 0, "sc3": 0, "n3": 0, "lg": {}}
    agacc, agaccbb = {}, {}
    # sayac sifirlamasi: STATS_FROM gununun Askabat gece yarisindan (UTC 19:00, onceki gun) once oynananlar sayilmaz
    stats_from = (pdate(STATS_FROM) if "T" in STATS_FROM else
                  datetime.strptime(STATS_FROM, "%Y-%m-%d").replace(tzinfo=timezone.utc) - timedelta(hours=5))
    since = max(NOW - timedelta(days=30), stats_from)
    for e in done:
        pv = preds.get(e["id"])
        if not pv or e["dt"] < since:
            continue
        hs, as_ = e["hs"], e["as"]
        out = 0 if hs > as_ else 1 if hs == as_ else 2
        t_ok = wins(pv["k"], hs, as_)
        acc["n"] += 1
        acc["tip"] += int(t_ok)
        acc["res"] += int(max(range(3), key=lambda i: pv["p"][i]) == out)
        acc["sc"] += int(pv["sc"] == [hs, as_])
        if pv.get("t3"):
            acc["n3"] += 1
            acc["sc3"] += int([hs, as_] in pv["t3"])
        row = acc["lg"].setdefault(e["lg"], [0, 0])
        row[0] += 1
        row[1] += int(t_ok)
        # analizci karnesi: her ajanin mac baslamadan kaydedilen secimi sonucla karsilastirilir
        for a_, k_ in (pv.get("ag") or {}).items():
            if a_ in AGENTS:
                r_ = agacc.setdefault(a_, [0, 0])
                r_[0] += 1
                r_[1] += int(wins(k_, hs, as_))

    # ---- son 30 gunluk isabet (basketbol) ----
    accbb = {"n": 0, "tip": 0, "res": 0}
    for bid, e in ((bb or {}).pop("_done", None) or {}).items():
        pv = preds.get(bid)
        if not pv or e["dt"] < since:
            continue
        accbb["n"] += 1
        accbb["tip"] += int(bb_wins(pv["k"], e["hs"], e["as"], pv.get("ln", 0)))
        accbb["res"] += int((pv["p"][0] >= pv["p"][2]) == (e["hs"] > e["as"]))
        for a_, k_ in (pv.get("ag") or {}).items():
            if a_ in BB_AGENTS:
                r_ = agaccbb.setdefault(a_, [0, 0])
                r_[0] += 1
                r_[1] += int(bb_wins(k_, e["hs"], e["as"], pv.get("ln", 0)))

    # ---- mac detayi (form, aralarindaki maclar, karne, kadro, oyuncular) lig dosyalarina ayrilir:
    #      acilista inen data.js kuculur, detay yalnizca mac acilinca yuklenir ----
    ddir = os.path.join(ROOT, "data", "detail")
    detail = defaultdict(dict)
    for m in matches:
        m.pop("fn", None)
        m.pop("mx", None)
        m.pop("mq", None)
        m.pop("pk", None)
        (m.get("xo") or {}).pop("sk", None)          # skor oranlari mac detayindaki tam listede
        detail[m["lg"]][m["id"]] = {k: m.pop(k) for k in ("f", "h2h", "st", "sq", "pl", "xp", "mo", "mem", "av", "own", "ck", "rf") if k in m}
    os.makedirs(ddir, exist_ok=True)
    for lid, rows in detail.items():
        cache_write(os.path.join(ddir, lid + ".json"), rows)
    for fn in os.listdir(ddir):
        if fn.endswith(".json") and fn[:-5] not in detail:
            os.remove(os.path.join(ddir, fn))

    used_lg = {x["lg"] for x in matches + results + recent} | {g["lg"] for d_ in detail.values() for r in d_.values() for k in ("h", "a") for g in (r.get("f") or {}).get(k, [])}
    used_lg |= {g["lg"] for d_ in detail.values() for r in d_.values() for g in r.get("h2h") or []}
    data = {"updated": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "split": 1,
            "leagues": [{"id": l["id"], "n": l["n"], "g": l["g"], "cup": l["cup"], "nat": l["nat"], "tier": l["tier"], "tsdb": bool(l["tsdb"]), "b": l.get("b")}
                        for l in sorted(LEAGUES, key=lambda l: l["g"] != "tr") if not l.get("x") or l["id"] in used_lg],
            "teams": teams, "tables": tables, "matches": matches, "results": results, "bb": bb, "molla": molla_data, "daily": daily, "recent": recent, "acc": acc, "accbb": accbb, "since": STATS_FROM,
            "agacc": agacc, "agaccbb": agaccbb, "agents": AGENTS, "clv": clv, "cal": {k: (cache_read(CAL) or {}).get(k) for k in ("f", "t")}, "health": health,
            "agbt": agbt, "agw": AG_W,
            "inj": {"ns": NS_STAT, "fm": FM_STAT, "apf": APF_STAT, "n": len([m for m in matches if m.get("ab")])}}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("window.AHAL_DATA=")
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        f.write(";")
    os.replace(tmp, OUT)
    try:
        write_seo_pages(data)
    except Exception as ex:                       # SEO sayfalari bulteni asla durdurmaz
        print("   SEO sayfalari atlandi:", ex, flush=True)
    print(f"Bitti: {len(matches)} mac, {len(results)} sonuc -> {OUT} "
          f"({os.path.getsize(OUT) // 1024} KB, {time.time() - t0:.0f} sn)", flush=True)


# ---- Arama motorlari icin statik lig sayfalari + site haritasi ------------------------------
# Uygulama "#/" adresleriyle calistigi icin arama motorlari mac / analiz icerigini goremez.
# Her lig icin yaklasan maclari ve Analiz365 tahminini duz HTML olarak yazan bir sayfa uretilir
# (lig/<lig>.html); ziyaretci sayfadaki baglantiyla uygulamaya gecer. sitemap.xml bunlari listeler.
SITE_URL = "https://" + (open(os.path.join(ROOT, "CNAME"), encoding="utf-8").read().strip()
                         if os.path.exists(os.path.join(ROOT, "CNAME")) else "thedentaldigest.org")
SEO_TZ = timezone(timedelta(hours=3))          # sayfalar Turkce: saatler TSI
SEO_LAB = {"1": "MS 1", "X": "MS X", "2": "MS 2", "1X": "Çifte Şans 1X", "12": "Çifte Şans 12", "X2": "Çifte Şans X2",
           "KGV": "Karşılıklı Gol Var", "KGY": "Karşılıklı Gol Yok"}
SEO_DAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
SEO_MON = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


def seo_lab(k):
    if k in SEO_LAB:
        return SEO_LAB[k]
    if k[:1] in "OU":
        return ("Üst " if k[0] == "O" else "Alt ") + k[1:]
    return k


def write_seo_pages(data):
    from html import escape as H
    teams = data["teams"]
    tn = lambda i: (teams.get(i) or {}).get("tr") or (teams.get(i) or {}).get("n") or "?"
    odir = os.path.join(ROOT, "lig")
    os.makedirs(odir, exist_ok=True)
    by_lg = defaultdict(list)
    for m in data["matches"]:
        by_lg[m["lg"]].append(m)
    made = []
    for l in data["leagues"]:
        ms = sorted(by_lg.get(l["id"], []), key=lambda m: m["d"])
        if not ms:
            continue
        name = l["n"].get("tr") or l["id"]
        rows, day = [], None
        for m in ms[:60]:
            dt = pdate(m["d"]).astimezone(SEO_TZ)
            dk = f"{dt.day} {SEO_MON[dt.month - 1]} {SEO_DAYS[dt.weekday()]}"
            if dk != day:
                rows.append(f'<tr class="d"><th colspan="4">{dk}</th></tr>')
                day = dk
            c = m.get("cons") or {}
            p = m.get("p") or {}
            sc = p.get("score")
            tip = f'{H(seo_lab(c["k"]))} <small>({c["o"]:.2f})</small>' if c.get("k") else "–"
            rows.append(f'<tr><td>{dt:%H:%M}</td><td><a href="../#/mac/{H(m["id"])}">{H(tn(m["h"]))} – {H(tn(m["a"]))}</a></td>'
                        f'<td>{f"{sc[0]}-{sc[1]}" if sc else "–"}</td><td>{tip}</td></tr>')
        desc = (f"{name} maç programı, oranlar ve Analiz365 skor tahminleri: "
                + ", ".join(f"{tn(m['h'])} – {tn(m['a'])}" for m in ms[:4]) + ".")[:300]
        url = f"{SITE_URL}/lig/{l['id']}.html"
        html_ = f"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{H(name)} Tahminleri ve Maç Programı — Analiz365</title>
<meta name="description" content="{H(desc)}">
<link rel="canonical" href="{url}">
<meta property="og:title" content="{H(name)} Tahminleri — Analiz365">
<meta property="og:description" content="{H(desc)}">
<meta property="og:url" content="{url}">
<link rel="icon" href="../img/icon.svg" type="image/svg+xml">
<style>
:root{{--bg:#07090f;--s1:#0e121c;--tx:#f2f5fc;--mut:#8d96ac;--line:#1e2534;--ac:#34e5a8}}
body{{margin:0;background:var(--bg);color:var(--tx);font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}}
main{{max-width:860px;margin:0 auto;padding:20px 16px 40px}}
a{{color:var(--ac)}} h1{{font-size:24px;margin:8px 0}} p{{color:var(--mut)}}
table{{width:100%;border-collapse:collapse;background:var(--s1);border-radius:12px;overflow:hidden}}
td,th{{padding:9px 10px;border-bottom:1px solid var(--line);text-align:left}} tr.d th{{color:var(--mut);font-weight:600;font-size:13px}}
small{{color:var(--mut)}} .btn{{display:inline-block;margin:12px 0;padding:10px 16px;border-radius:10px;background:var(--ac);color:#06110a;font-weight:700;text-decoration:none}}
</style>
</head>
<body>
<main>
<a href="../">← Analiz365</a>
<h1>{H(name)} tahminleri ve maç programı</h1>
<p>Yaklaşan {H(name)} maçları, Analiz365 modelinin tahmini skoru ve beş analiz ajanının ortak tahmini. Saatler Türkiye saatine (TSİ) göredir. Son güncelleme: {NOW.astimezone(SEO_TZ):%d.%m.%Y %H:%M}.</p>
<a class="btn" href="../#/">Canlı bülten ve detaylı analiz</a>
<table>
<thead><tr><th>Saat</th><th>Maç</th><th>Tahmini skor</th><th>Analiz365 tahmini</th></tr></thead>
<tbody>
{chr(10).join(rows)}
</tbody>
</table>
<p>Tahminler istatistiksel modele dayanır, kesinlik içermez. 18 yaşından küçüklerin bahis oynaması yasaktır.</p>
</main>
</body>
</html>
"""
        with open(os.path.join(odir, l["id"] + ".html"), "w", encoding="utf-8") as f:
            f.write(html_)
        made.append(l["id"])
    for fn in os.listdir(odir):                       # bultende maci kalmayan ligin sayfasi kaldirilir
        if fn.endswith(".html") and fn[:-5] not in made:
            os.remove(os.path.join(odir, fn))
    today = NOW.strftime("%Y-%m-%d")
    urls = [f'  <url><loc>{SITE_URL}/</loc><lastmod>{today}</lastmod><changefreq>hourly</changefreq><priority>1.0</priority></url>']
    urls += [f'  <url><loc>{SITE_URL}/lig/{i}.html</loc><lastmod>{today}</lastmod><changefreq>daily</changefreq><priority>0.7</priority></url>'
             for i in made]
    with open(os.path.join(ROOT, "sitemap.xml"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                + "\n".join(urls) + "\n</urlset>\n")
    print(f"   SEO: {len(made)} lig sayfasi + sitemap.xml", flush=True)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        main()
    except Exception as ex_:                         # nedeni GitHub'daki calisma sayfasinda da gorunsun
        import traceback
        traceback.print_exc()
        if os.environ.get("GITHUB_ACTIONS"):
            print("::error title=Bulten guncelleme coktu::" + f"{type(ex_).__name__}: {ex_} | " + " < ".join(
                f"{f.name}:{f.lineno}" for f in traceback.extract_tb(ex_.__traceback__)[::-1][:5]).replace("\n", " "), flush=True)
        sys.exit(1)
    try:                                             # Top 10 sayfasinin yedek kopyasi (asil dosya saat basi Supabase'de)
        import hot
        hot.write_local()
    except Exception as ex_:
        print("   top10 atlandi:", ex_, flush=True)
