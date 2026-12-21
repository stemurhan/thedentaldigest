#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Analiz365 - Nesine'nin herkese acik mac verisi: ESPN / TheSportsDB'de olmayan ligler icin.

- day(gun): "Canli Sonuclar" sayfasinin gunluk listesi (lig adi, skor, ilk yari, bulten kodu). ~10 gun geriye gider.
- live(): su an oynanan maclar.
- history(kod): istatistik sayfasindaki son maclar (iki takimin gecmisi, ilk yari skorlariyla).
- header(kod): macin turnuva kimligi.
Bu liglerdeki maclarin site kimligi "N<bulten kodu>", takim kimligi "N<takim no>", lig kimligi "n<turnuva no>" bicimindedir.
"""
import gzip
import json
import re
import urllib.request
from datetime import datetime, timedelta, timezone

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
LS = "https://ls.nesine.com/api/v2/LiveScore/"
ST = "https://apistats.nesine.com/api/v3/HeadToHead/{}/{}"
DONE = {5: "STATUS_FULL_TIME", 22: "STATUS_FINAL_AET", 24: "STATUS_FINAL_PEN"}
MON = {"Ocak": 1, "Şubat": 2, "Mart": 3, "Nisan": 4, "Mayıs": 5, "Haziran": 6, "Temmuz": 7, "Ağustos": 8,
       "Eylül": 9, "Ekim": 10, "Kasım": 11, "Aralık": 12}
# tahmini guvenilmez: genc / rezerv takimlar, kadinlar, amator ve hazirlik maclari
SKIP = re.compile(r"\bU ?-?\d\d\b|\(K\)|Kadın|Rezerv|Genç|Amatör|Hazırlık|Dostluk|Primavera|\bB Takım", re.I)


def _get(url, ref):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", "Accept-Encoding": "gzip", "Referer": ref})
    with urllib.request.urlopen(req, timeout=25) as r:
        raw = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    return (json.loads(raw.decode("utf-8")) or {}).get("d") or {}


def _row(x):
    es = {e.get("T"): (e.get("H"), e.get("A")) for e in x.get("ES") or []}
    ft = es.get(3) if x.get("S") in DONE else es.get(1)          # 3: 90 dakika sonu, 1: guncel skor, 2: ilk yari
    ft = ft or es.get(1)
    st = {m.get("T"): m.get("value") for m in x.get("MDT") or []}
    return {"c": str(x.get("C") or ""), "lg": (x.get("L") or "").strip(), "cc": (x.get("FC") or "").upper(), "s": x.get("S"),
            "d": x.get("matchDate"), "h": x.get("HTTR") or x.get("HT"), "a": x.get("ATTR") or x.get("AT"),
            "ft": list(ft) if ft else None, "ht": list(es[2]) if 2 in es else None, "st": st, "tx": x.get("ST") or ""}


def day(d):
    """Bir gunun (Turkiye tarihi, YYYY-AA-GG) tum futbol maclari."""
    return [_row(x) for x in _get(LS + "GetUnliveMatches?sportType=1&date=" + d, "https://www.nesine.com/") or []]


def live():
    return [_row(x) for x in _get(LS + "GetLiveMatchListWithVersion?sportType=1&v=0", "https://www.nesine.com/") or []]


def minute(r, now=None):
    """Oynanan macin dakikasi: '37'' / '45+'' ; devre arasi 'HT'."""
    now = now or datetime.now(timezone.utc)
    t = lambda k: datetime.fromisoformat(r["st"][k][:19] + "+00:00")
    if 3 in r["st"]:
        n, cap = 46 + int((now - t(3)).total_seconds() // 60), 90
    elif 2 in r["st"]:
        return "HT"
    elif 1 in r["st"]:
        n, cap = 1 + int((now - t(1)).total_seconds() // 60), 45
    else:
        return ""
    return f"{cap}+'" if n > cap else f"{n}'"


def state(rows, codes):
    """{kod: canli kayit} - live.py / settle.py icin ortak bicim."""
    out = {}
    for r in rows:
        if r["c"] not in codes or not r["ft"] or r["ft"][0] is None:
            continue
        if r["s"] in DONE:
            out[r["c"]] = {"s": "post", "hs": r["ft"][0], "as": r["ft"][1], "n": DONE[r["s"]], "c": ""}
        elif r["s"] not in (1, 15) and r["st"].get(1):
            m = minute(r)
            out[r["c"]] = {"s": "in", "hs": r["ft"][0], "as": r["ft"][1], "n": "STATUS_HALFTIME" if m == "HT" else "", "c": "" if m == "HT" else m}
    return out


def tr_day(dt):
    return (dt + timedelta(hours=3)).strftime("%Y-%m-%d")


def header(code):
    d = _get(ST.format(code, "Header"), "https://istatistik.nesine.com/")
    return str((d.get("TOUR") or {}).get("TID") or "")


def history(code):
    """Doner: ({"h": takim, "a": takim}, [gecmis maclar]). takim: {id, n, s, l}"""
    d = _get(ST.format(code, "LastMatches"), "https://istatistik.nesine.com/")
    tm = lambda t: {"id": "N" + str(t["TID"]), "n": t["N"], "s": t.get("NS") or t["N"], "l": t.get("MLURL") or ""}
    teams, seen, out = [], set(), []
    for g in d.get("ML") or []:
        for tt in g.get("TT") or []:
            for x in tt.get("TMS") or []:
                if x.get("TID") and x.get("N") and len(teams) < 2 and all(t["id"] != "N" + str(x["TID"]) for t in teams):
                    teams.append(tm(x))
                for m in x.get("ML") or []:
                    if m.get("MID") in seen:
                        continue
                    seen.add(m.get("MID"))
                    sc = {s.get("TY"): s for s in m.get("SC") or []}
                    q = re.match(r"(\d+) (\w+) (\d{4})", m.get("POFMD") or "")
                    if not q or q.group(2) not in MON or 2 not in sc or not (m.get("HT") or {}).get("TID") or not (m.get("AT") or {}).get("TID"):
                        continue
                    ft = [sc[2].get("HTS"), sc[2].get("ATS")]
                    ht = [sc[1].get("HTS"), sc[1].get("ATS")] if 1 in sc else [None, None]
                    if not all(isinstance(v, int) for v in ft):
                        continue
                    lg = m.get("LG") or {}
                    out.append({"mid": str(m["MID"]), "c": str(m.get("C") or ""), "lt": str(lg.get("TID") or "0"), "ln": lg.get("N") or "?",
                                "d": f"{q.group(3)}-{MON[q.group(2)]:02d}-{int(q.group(1)):02d}T12:00Z", "h": tm(m["HT"]), "a": tm(m["AT"]),
                                "ft": ft, "ht": ht if all(isinstance(v, int) for v in ht) and ht[0] <= ft[0] and ht[1] <= ft[1] else None})
    return ({"h": teams[0], "a": teams[1]} if len(teams) == 2 else None), out
