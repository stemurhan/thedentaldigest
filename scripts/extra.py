#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Analiz365 - analize ek bilgiler (update.py ve hot.py kullanir):

  kendini duzelten ihtimaller   cal_*        data/cal.json   (secenek x oran dilimi: hesaplanan / gerceklesen; haftada bir carpan)
  oran hareketi                 moves        data/move.json  (ilk yayinlanan gercek oran -> simdiki oran, ayni kaynaktan)
  korner ve kart                ck_*         ESPN gunluk listesi (.cache/sb), yalnizca bilgi: kupona girmez
  hakem                         referees     Nesine istatistik (son maclarindaki sari / kirmizi kart ortalamasi)
  macin onemi                   importance   puan durumu, kalan mac, derbi, yakindaki Avrupa maci
  kadro son kontrol             lu_plan / lu_check   Nesine kadro sayfasi (aciklanan ilk 11 ile duzenli oynayanlarin farki)

Bunlarin hicbiri ihtimalleri dogrudan degistirmez; yalnizca cal carpani, gecmiste fazla iyimser cikan secenekleri asagi ceker.
"""
import math
import os
import re
import time
import unicodedata
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import nesls

REF = "https://istatistik.nesine.com/"


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _ns(code, page):
    try:
        d = nesls._get(nesls.ST.format(code, page), REF)
        return d if isinstance(d, dict) else {}
    except Exception:
        return None


# ---- kendini duzelten ihtimaller -------------------------------------------------------------
# Maca kadar her secenegin (duzeltmesiz) hesaplanan olasiligi ve gercek orani saklanir; mac bitince secenek x oran
# dilimi sayacina islenir. Haftada bir carpan yeniden hesaplanir: gerceklesen / hesaplanan, elle olculen baslangic
# degerine CAL_K maclik agirlikla cekilir. Carpan 1'i asmaz (yalnizca fazla iyimser secenekler duzeltilir) ve
# haftada en fazla CAL_STEP oynar.
CAL_K, CAL_MIN, CAL_LO, CAL_STEP, CAL_WEEKS = 300, 60, 0.75, 0.05, 26


def cal_bin(o):
    return 0 if o < 1.4 else 1 if o < 1.7 else 2


def cal_week(now):
    y, w, _ = now.isocalendar()
    return f"{y}-{w:02d}"


def cal_update(st, now, prior, done, wins):
    """st: {"p": bekleyen, "n": {hafta: {"secenek|dilim": [adet, hesaplanan toplami, tutan]}}, "f": carpanlar, "w": hafta}.
    done: {mac_id: mac}; wins(k, mac) -> True / False / None. Doner: st (yerinde degisir)."""
    st = st or {}
    P, N = st.setdefault("p", {}), st.setdefault("n", {})
    wk, old = cal_week(now), (now - timedelta(days=5)).strftime("%Y-%m-%d")
    for mid in list(P):
        e = done.get(mid)
        if e:
            for k, (p, o) in P[mid]["k"].items():
                w = wins(k, e)
                if w is not None:
                    r = N.setdefault(wk, {}).setdefault(f"{k}|{cal_bin(o)}", [0, 0.0, 0])
                    r[0] += 1
                    r[1] = round(r[1] + p, 3)
                    r[2] += int(bool(w))
        if e or P[mid]["d"][:10] < old:
            del P[mid]
    for w in sorted(N)[:-CAL_WEEKS]:
        del N[w]
    if st.get("w") != wk:                            # haftada bir
        S = defaultdict(lambda: [0, 0.0, 0])
        for d in N.values():
            for c, r in d.items():
                for i in range(3):
                    S[c][i] += r[i]
        F, was = {}, st.get("f") or {}
        for c in set(S) | {f"{k}|{i}" for k, v in prior.items() for i in range(3)}:
            k, i = c.split("|")
            f0 = (prior.get(k) or (1, 1, 1))[int(i)]
            n, sp, h = S[c] if c in S else (0, 0.0, 0)
            f = f0
            if n >= CAL_MIN and sp > 0:
                a = CAL_K * sp / n
                f = (h + a * f0) / (sp + a)
                b = was.get(c, f0)
                f = min(max(f, b - CAL_STEP), b + CAL_STEP)
            f = round(min(1.0, max(CAL_LO, f)), 3)
            if f < 0.995:
                F[c] = f
        st["f"], st["w"], st["t"] = F, wk, now.strftime("%Y-%m-%d")
    return st


def cal_add(st, m, probs, odds):
    """Maca kadar en son hesap saklanir. probs: {secenek: olasilik}, odds: {secenek: gercek oran}."""
    ks = {k: [round(p, 3), round(odds[k], 2)] for k, p in probs.items() if odds.get(k) and 1.1 <= odds[k] <= 4}
    if ks:
        st["p"][m["id"]] = {"d": m["d"], "k": ks}


# ---- oran hareketi ---------------------------------------------------------------------------
MV_GRP = {"1": "ms", "X": "ms", "2": "ms", "O2.5": "ou25", "U2.5": "ou25", "KGV": "kg", "KGY": "kg"}


def moves(st, matches, now, keep_days=3):
    """Ilk yayinlanan gercek oranlari saklar ve maca yazar: m["mv"] = {"t": {grup: zaman}, "o": {secenek: ilk oran}}.
    Kaynak site degisirse (or. DraftKings -> bet365) o grubun baslangici sifirlanir: farkli sitelerin orani karsilastirilmaz."""
    ts = now.strftime("%Y-%m-%dT%H:%MZ")
    for m in matches:
        r = st.setdefault(m["id"], {"d": m["d"], "g": {}})
        r["d"] = m["d"]
        for g in ("ms", "ou25", "kg"):
            src = (m.get("ss") or {}).get(g, "model")
            ks = [k for k, v in MV_GRP.items() if v == g]
            if src == "model" or not all(m["o"].get(k) for k in ks):
                r["g"].pop(g, None)
                continue
            b = r["g"].get(g)
            if not b or b["s"] != src:
                r["g"][g] = {"s": src, "t": ts, "o": {k: m["o"][k] for k in ks}}
        ch = {g: b for g, b in r["g"].items() if any(abs(b["o"][k] - m["o"][k]) >= 0.01 for k in b["o"])}
        if ch:
            m["mv"] = {"t": {g: b["t"] for g, b in ch.items()}, "o": {k: v for b in ch.values() for k, v in b["o"].items()}}
    old = (now - timedelta(days=keep_days)).strftime("%Y-%m-%d")
    for k in [k for k, v in st.items() if v["d"][:10] < old]:
        del st[k]
    return st


# ---- korner ve kart (ESPN gunluk listesi) ----------------------------------------------------
CK_N, CK_MINN = 12, 5                  # takimin son 12 maci; en az 5 mac yoksa gosterilmez
CK_LIM = (8.5, 9.5, 10.5)
CD_LIM = (3.5, 4.5, 5.5)


def ck_of(c, hid, aid):
    """ESPN musabaka kaydindan [ev korner, dep korner, ev sari, dep sari, ev kirmizi, dep kirmizi]; veri yoksa []."""
    st = {}
    for x in c.get("competitors") or []:
        st[x.get("homeAway")] = {s.get("name"): s.get("displayValue") for s in x.get("statistics") or []}
    h, a = st.get("home") or {}, st.get("away") or {}
    v = [_int(h.get("wonCorners")), _int(a.get("wonCorners"))]
    if "wonCorners" not in h or sum(v) + _int(h.get("foulsCommitted")) + _int(a.get("foulsCommitted")) == 0:
        return []
    y, r = {hid: 0, aid: 0}, {hid: 0, aid: 0}
    for d in c.get("details") or []:
        t = str((d.get("team") or {}).get("id") or "")
        if t in y:
            if d.get("redCard"):
                r[t] += 1
            elif d.get("yellowCard"):
                y[t] += 1
    return v + [y[hid], y[aid], r[hid], r[aid]]


def nb_over(mu, var, line):
    """Toplam > line olasiligi: ortalama mu, varyans var (>= mu: negatif binom; degilse Poisson)."""
    n, p0 = int(line) + 1, 0.0
    if var <= mu * 1.02:
        q = math.exp(-mu)
        for i in range(n):
            p0 += q
            q *= mu / (i + 1)
    else:
        r = mu * mu / (var - mu)
        q = (r / (r + mu)) ** r
        for i in range(n):
            p0 += q
            q *= (i + r) / (i + 1) * mu / (r + mu)
    return 1 - p0


def ck_league(evs):
    """Lig ortalamalari: korner (ev, dep, toplamin varyansi) ve sari kart (ev, dep, varyans)."""
    L = [e["ck"] for e in evs if e.get("ck")]
    if len(L) < 30:
        return None
    out = []
    for i in (0, 2):
        t = [c[i] + c[i + 1] for c in L]
        mu = sum(t) / len(t)
        out.append((sum(c[i] for c in L) / len(L), sum(c[i + 1] for c in L) / len(L), sum((x - mu) ** 2 for x in t) / len(t)))
    return out


def ck_match(by_team, lg, hid, aid, K=(8, 12)):
    """Iki takimin korner / kart ortalamalari ve beklenen toplamlar. lg: ck_league sonucu. Takim ortalamasi lig ortalamasina cekilir."""
    if not lg:
        return None
    def avg(tid, i):
        f = a = n = 0
        for g in [g for g in by_team.get(tid) or [] if g.get("ck")][-CK_N:]:
            h = g["h"]["id"] == tid
            f += g["ck"][i if h else i + 1]
            a += g["ck"][i + 1 if h else i]
            n += 1
        return f, a, n
    out = {}
    for nm, i, k, lim in (("c", 0, K[0], CK_LIM), ("y", 2, K[1], CD_LIM)):
        mh, ma, var = lg[i // 2]
        m1, tot = (mh + ma) / 2, mh + ma
        (hf, ha, hn), (af, aa, an) = avg(hid, i), avg(aid, i)
        if min(hn, an) < CK_MINN or m1 <= 0:
            return None
        s = lambda v, n: (v + k * m1) / (n + k) / m1      # 1 = lig ortalamasi
        eh, ea = mh * (s(hf, hn) + s(aa, an)) / 2, ma * (s(af, an) + s(ha, hn)) / 2
        mu = eh + ea
        out[nm] = {"h": [round(hf / hn, 1), round(ha / hn, 1), hn], "a": [round(af / an, 1), round(aa / an, 1), an],
                   "e": [round(eh, 1), round(ea, 1)], "l": round(tot, 1),
                   "o": [round(nb_over(mu, var * mu / tot, x), 2) for x in lim]}
    return out


# ---- hakem -----------------------------------------------------------------------------------
RF_HOURS, RF_MIN = 40, 5


def referees(matches, read, write, now, cdir):
    """Yakin maclarin hakemi ve son maclarindaki kart ortalamasi: m["rf"] = {"n": ad, "m": mac, "y": sari, "r": kirmizi}."""
    want = [m for m in matches if m.get("nc") and now - timedelta(hours=1) < m["_dt"] < now + timedelta(hours=RF_HOURS)]

    def one(m):
        path = os.path.join(cdir, "rf", f"{m['nc']}.json")
        c = read(path)
        if c and (c.get("n") or time.time() - c.get("ts", 0) < 3 * 3600):
            return m, c
        d = _ns(m["nc"], "Referee")
        if d is None:
            return m, c or {}
        r, n, y, k = {"ts": time.time()}, 0, 0, 0
        if d.get("N"):
            r["n"] = d["N"]
            blk = next((b for b in d.get("ML") or [] if b.get("TFT") == 2), None) or {}
            for g in [g for t in blk.get("TT") or [] for x in t.get("TMS") or [] for g in x.get("ML") or []]:
                hi = g.get("HI") or []
                if not hi and sum(_int(s.get("HTS")) + _int(s.get("ATS")) for s in g.get("SC") or []):
                    continue                         # gol var ama olay listesi bos: ayrinti yok
                n += 1
                y += sum(1 for h in hi if h.get("T") == 4)
                k += sum(1 for h in hi if h.get("T") in (2, 3))     # 2: dogrudan, 3: ikinci saridan
            if n >= RF_MIN:
                r.update(m=n, y=round(y / n, 1), r=round(k / n, 2))
        write(path, r)
        return m, r
    k = 0
    with ThreadPoolExecutor(4) as ex:
        for m, r in ex.map(one, want):
            if r.get("n"):
                m["rf"] = {x: r[x] for x in ("n", "m", "y", "r") if x in r}
                k += 1
    return k, len(want)


# ---- macin onemi -----------------------------------------------------------------------------
# lig: (takim sayisi, sezon mac sayisi, ust sira yeri [Avrupa / yukselme], dogrudan dusen). Bolunen (play-off'lu) ligler yok.
ZONE = {"eng.1": (20, 38, 5, 3), "eng.2": (24, 46, 2, 3), "eng.3": (24, 46, 2, 4), "eng.4": (24, 46, 3, 2),
        "esp.1": (20, 38, 5, 3), "esp.2": (22, 42, 2, 4), "ger.1": (18, 34, 4, 2), "ger.2": (18, 34, 2, 2),
        "ita.1": (20, 38, 4, 3), "fra.1": (18, 34, 3, 2), "ned.1": (18, 34, 2, 2), "por.1": (18, 34, 2, 2), "tur.1": (18, 34, 3, 3)}
DERBY = [("galatasaray", "fenerbahce"), ("galatasaray", "besiktas"), ("fenerbahce", "besiktas"), ("trabzonspor", "fenerbahce"), ("trabzonspor", "galatasaray"),
         ("arsenal", "tottenham"), ("chelsea", "tottenham"), ("arsenal", "chelsea"), ("manchester united", "manchester city"), ("manchester united", "liverpool"),
         ("liverpool", "everton"), ("newcastle", "sunderland"), ("aston villa", "birmingham"), ("brighton", "crystal palace"), ("leeds", "manchester united"),
         ("sheffield united", "sheffield wednesday"), ("west bromwich", "wolverhampton"), ("norwich", "ipswich"), ("cardiff", "swansea"), ("bristol city", "bristol rovers"),
         ("portsmouth", "southampton"), ("blackburn", "burnley"), ("middlesbrough", "sunderland"), ("millwall", "west ham"), ("derby county", "nottingham forest"),
         ("real madrid", "barcelona"), ("real madrid", "atletico madrid"), ("barcelona", "espanyol"), ("sevilla", "real betis"), ("athletic club", "real sociedad"),
         ("valencia", "levante"), ("bayern", "borussia dortmund"), ("borussia dortmund", "schalke"), ("hamburg", "werder bremen"), ("hamburg", "st pauli"),
         ("cologne", "borussia monchengladbach"), ("internazionale", "ac milan"), ("internazionale", "juventus"), ("juventus", "torino"), ("lazio", "as roma"),
         ("genoa", "sampdoria"), ("paris saint germain", "marseille"), ("lyon", "saint etienne"), ("nice", "monaco"), ("lille", "lens"),
         ("ajax", "feyenoord"), ("ajax", "psv"), ("feyenoord", "sparta rotterdam"), ("benfica", "sporting cp"), ("benfica", "fc porto"), ("fc porto", "sporting cp"),
         ("celtic", "rangers"), ("hearts", "hibernian"), ("heart of midlothian", "hibernian"), ("dundee", "dundee united"), ("club brugge", "anderlecht"), ("olympiacos", "panathinaikos"),
         ("aek athens", "olympiacos"), ("aek athens", "panathinaikos"), ("paok", "aris"), ("spartak moscow", "cska moscow"), ("spartak moscow", "zenit"),
         ("red star", "partizan"), ("dinamo zagreb", "hajduk split"), ("sparta prague", "slavia prague"), ("fcsb", "dinamo bucuresti"), ("rapid vienna", "austria vienna"),
         ("fc copenhagen", "brondby"), ("al hilal", "al nassr"), ("al ittihad", "al ahli"), ("america", "guadalajara"), ("sydney fc", "western sydney")]


def _nm(s):
    s = unicodedata.normalize("NFKD", s.replace("ı", "i").replace("ø", "o").replace("Ø", "O")).encode("ascii", "ignore").decode().lower()
    return " " + re.sub(r"[^a-z0-9]+", " ", s).strip() + " "


def is_derby(h, a):
    h, a = _nm(h), _nm(a)
    has = lambda t, x: f" {x} " in t and not (x == "dundee" and " united " in t)
    return any((has(h, x) and has(a, y)) or (has(h, y) and has(a, x)) for x, y in DERBY)


def stake(tb, lg, tid):
    """Takimin lig durumu: [kod, sira, puan farki, kalan mac] ya da None.
    ti: sampiyonluk yarisi, up: ust sira yarisi, rl: dusme tehlikesi, no: hedefi kalmadi (kesin hesap)."""
    z = ZONE.get(lg)
    if not z or not tb or len(tb) != z[0]:
        return None
    n, tot, up, rel = z
    i = next((i for i, r in enumerate(tb) if r["t"] == tid), None)
    if i is None or tb[i]["p"] < tot * 0.3 or tb[i]["p"] >= tot:
        return None
    r, left = tb[i], tot - tb[i]["p"]
    d_top = tb[0]["pts"] - r["pts"] if i else r["pts"] - tb[1]["pts"]      # lider: ikinciyle fark
    d_up = tb[up - 1]["pts"] - r["pts"]                                    # ust sira sinirina uzaklik
    d_rl = r["pts"] - tb[n - rel]["pts"]                                   # dusme hattinin en ustundeki takima fark
    close = min(3 + left * 0.35, 9)                                        # kapatilabilir fark
    if i >= n - rel or d_rl <= min(3, close):
        return ["rl", i + 1, max(0, d_rl) if i < n - rel else tb[n - rel - 1]["pts"] - r["pts"], left]
    if d_top <= close and i < 5 and (i or left):
        return ["ti", i + 1, d_top, left]
    if i < up or d_up <= min(6, close):
        return ["up", i + 1, max(0, d_up), left]
    if d_up > 3 * left and d_rl > 3 * (tot - tb[n - rel]["p"]):
        return ["no", i + 1, 0, left]
    return None


EURO = ("uefa.champions", "uefa.europa", "uefa.europa.conf")


def importance(m, h, a, table, sched):
    """m["im"] = {"h": durum, "a": durum, "db": 1, "eh"/"ea": [gun, kupa]}. sched: {takim: [(zaman, lig)]} - bultendeki sonraki maclar."""
    im = {}
    if is_derby(h, a):
        im["db"] = 1
    for s, tid in (("h", m["h"]), ("a", m["a"])):
        x = stake(table, m["lg"], tid)
        if x:
            im[s] = x
        if m["lg"] not in EURO:
            nx = next(((d, lg) for d, lg in sorted(sched.get(tid) or []) if d > m["_dt"]), None)
            if nx and nx[1] in EURO and nx[0] - m["_dt"] <= timedelta(days=4, hours=6):
                im["e" + s] = [max(1, round((nx[0] - m["_dt"]).total_seconds() / 86400)), nx[1]]
    return im


# ---- kadro son kontrol -----------------------------------------------------------------------
LU_BEFORE, LU_AFTER = 90 * 60, 10 * 60       # baslamaya 90 dakika kala bakmaya baslar


def lu_players(side):
    return [{"i": x.get("PID"), "n": (x.get("PNM") or "").strip(), "s": _int(x.get("SXI")), "g": _int(x.get("GFT")),
             "a": _int(x.get("AFT")), "x": bool(x.get("STR")), "p": x.get("PST") or ""} for x in (side or {}).get("LUP") or []]


def lu_key(L):
    """Duzenli oynayanlar: takimin en cok ilk 11'e cikaninin en az %60'i kadar baslayan (en az 5 mac). k: 2 = gol katkisi yuksek."""
    top = max([x["s"] for x in L] + [0])
    if top < 5:
        return []
    K = [x for x in L if x["s"] >= max(5, 0.6 * top)]
    best = sorted([x for x in L if x["g"] + x["a"] >= 4 and x["s"] >= 0.4 * top], key=lambda x: -(x["g"] * 1.5 + x["a"]))[:2]
    ids = {x["i"] for x in best}
    return [[x["i"], x["n"], x["s"], x["g"], x["a"], 2 if x["i"] in ids else 1] for x in K + [b for b in best if b not in K]]


def lu_plan(matches, old, now, hours=30):
    """Kadro aciklanmadan once takimlarin duzenli oynayanlari: {mac_id: {"h": [...], "a": [...]}} (data/lu.json)."""
    out = {}
    want = [m for m in matches if m.get("nc") and now < m["_dt"] < now + timedelta(hours=hours)]
    todo = [m for m in want if m["id"] not in (old or {})]
    for m in want:
        if m["id"] in (old or {}):
            out[m["id"]] = old[m["id"]]
    with ThreadPoolExecutor(4) as ex:
        for m, d in ex.map(lambda m: (m, _ns(m["nc"], "Lineups")), todo):
            if not d or d.get("ISML"):               # aciklanmis: tam kadro artik gorunmez
                continue
            h, a = lu_key(lu_players(d.get("HT"))), lu_key(lu_players(d.get("AT")))
            if h or a:
                out[m["id"]] = {"h": h, "a": a}
    return out


def lu_check(matches, plan, old, now):
    """Baslamak uzere olan maclarin aciklanan kadrosu: {mac_id: {"t": zaman, "h": [[ad, durum, basladigi, gol, asist, onem]], "a": ...}}.
    durum: b = yedek, o = kadroda yok. Kadro bir kez aciklaninca saklanir."""
    out = {}
    for m in matches:
        s = (m["_dt"] - now).total_seconds()
        if m["id"] in (old or {}) and s > -3 * 3600:
            out[m["id"]] = old[m["id"]]
    want = [m for m in matches if m.get("nc") and m["id"] not in out and -LU_AFTER < (m["_dt"] - now).total_seconds() < LU_BEFORE]
    with ThreadPoolExecutor(4) as ex:
        for m, d in ex.map(lambda m: (m, _ns(m["nc"], "Lineups")), want):
            if not d or not d.get("ISML"):
                continue
            r, ok = {"t": now.strftime("%Y-%m-%dT%H:%MZ")}, 0
            for s, tk in (("h", "HT"), ("a", "AT")):
                L = lu_players(d.get(tk))
                if sum(x["x"] for x in L) != 11:
                    continue
                ok += 1
                key = ((plan or {}).get(m["id"]) or {}).get(s) or lu_key(L)
                st = {x["i"]: x["x"] for x in L}
                r[s] = sorted([[k[1], "b" if k[0] in st else "o", k[2], k[3], k[4], k[5]] for k in key if not st.get(k[0])],
                              key=lambda x: (-x[5], -x[2]))
            if ok:
                out[m["id"]] = r
    return out
