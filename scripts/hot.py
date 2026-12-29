#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Analiz365 - Top 10 sayfasi: en cok oynanan / en cok bahis alan / en cok para yatirilan maclar (15 dakikada bir).

Yalnizca henuz baslamamis, onumuzdeki 48 saatin maclari. Listeler ve kaynaklari:
  play   en cok oynanan futbol maclari       iddaa.com resmi oynanma yuzdesi (secenek: iddaa.com + Bilyoner)
  bask   en cok oynanan basketbol maclari    iddaa.com resmi oynanma yuzdesi
  pick   en cok oynanan tercihler            Nesine populer kuponlari (kisi sayisi)
  cnt    en cok bahis alan maclar            Polymarket, mac sonucu pazarlarindaki alis islemi adedi
  money  en cok para yatirilan maclar        Polymarket, mac sonucuna yatirilan para ($, alislar; sitenin "volume" alani dolar degil pay sayisidir)
  hour   son 1 saatte en cok para yatirilan  Polymarket, son 60 dakikanin alislari ($)
  big    en yuksek tek bahisler              Polymarket, tek islemde yatirilan para ($)
  pm     (liste degil) mac sayfasindaki piyasa ihtimalleri: Polymarket 1-X-2 fiyatlari, sitedeki tum maclar
  exch   bahis borsasi                       Smarkets, mac sonucu pazarinin hacmi (£; 1, X ve 2 birlikte)

- publish(): sonuclandirma zinciri her turda (~8 dk) cagirir; yeni ceyrek saate girildiyse listeleri yenileyip Supabase
  Storage'daki herkese acik "live/hot.json" dosyasina yazar.
- write_local(): yedek kopya (data/hot.json); "Bulten guncelle" her calismada yazar.
Bir kaynak okunamazsa o listenin eski hali (kendi saatiyle) en fazla 3 saat korunur.
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zlib
from collections import defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extra           # noqa: E402
import live            # noqa: E402
import update as U     # noqa: E402

OUT = os.path.join(U.ROOT, "data", "hot.json")
N = 10
STEP = 15 * 60                         # yenileme araligi (sn)
PM = "https://data-api.polymarket.com/v2/trades?limit=1000"
iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def get(url):
    for i in range(2):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": U.FM_UA, "Accept": "application/json",
                                                       "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=25) as r:
                raw = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    raw = U.gzip.decompress(raw)
            return json.loads(raw.decode("utf-8"))
        except Exception:
            if i:
                raise
            time.sleep(2)


class Site:
    """Sitedeki maclar: dis kaynaktaki maci kimligi, takimlari ve gercek oraniyla eslestirir."""

    def __init__(self):
        D = live.load_data()
        self.by, self.nc, self.fb, self.bb = {}, {}, [], []
        BT = (D.get("bb") or {}).get("teams") or {}
        for ms, T, lst in ((D["matches"], D["teams"], self.fb), ((D.get("bb") or {}).get("matches") or [], BT, self.bb)):
            for m in ms:
                m["hn"], m["an"] = T[m["h"]]["n"], T[m["a"]]["n"]
                self.by[m["id"]] = m
                if m.get("nc"):
                    self.nc[str(m["nc"])] = m
                lst.append({"t": U.pdate(m["d"]).timestamp(), "h": m["hn"], "a": m["an"], "o": m["id"]})

    def find(self, t, h, a, bb=False):
        dt = datetime.fromtimestamp(t, timezone.utc)
        e = U.nes_find(self.bb if bb else self.fb, dt, [h], [a], full=True)
        if not e and bb:                              # ABD yazimi: deplasman once
            e = U.nes_find(self.bb, dt, [a], [h], full=True)
        return self.by[e["o"]] if e else None

    def row(self, m, t, h, a, bb, **kw):
        """Listenin bir satiri; sitede olmayan mac yalnizca adlariyla yazilir."""
        r = {"s": "bb" if bb else "fb", "d": iso(t), "hn": h, "an": a}
        if m:
            r.update(id=m["id"], h=m["h"], a=m["a"], hn=m["hn"], an=m["an"], d=m["d"])
            o = U.cur_odd(m, kw["k"]) if kw.get("k") else None
            if o:
                r["o"] = round(o, 2)
        r.update({k: v for k, v in kw.items() if v is not None})
        return r


def rec_odd(e, k):
    """Nesine / iddaa kaydindan secenegin orani."""
    o = e.get("o") or {}
    if k[:2] == "HF":
        v = (o.get("hf") or [None] * 9)[U.HF_KEYS.index(k[2:])]
    elif k in ("IY1", "IYX", "IY2"):
        v = (o.get("iy") or [None] * 3)[("1", "X", "2").index(k[2:])]
    else:
        v = (o.get("iyk") or {}).get(k) if k[:2] == "IY" else o.get(k)
    return round(v, 2) if v and v > 1.01 else None


def turkey(S, lo, hi):
    """play, bask, pick"""
    out = {}
    fb = {str(e["c"]): e for e in U.nesine_load()["fb"] if lo < e["t"] <= hi}
    rows = []
    for c, e in sorted(fb.items(), key=lambda x: -(x[1].get("pc") or 0))[:N]:
        if e.get("pc"):
            pk = e.get("pk") or {}
            k = max(pk, key=pk.get) if pk else None
            r = S.row(S.nc.get(c) or S.find(e["t"], e["h"], e["a"]), e["t"], e["h"], e["a"], False, k=k, v=round(e["pc"], 1))
            o = rec_odd(e, k) if k else None
            if o:
                r.setdefault("o", o)
            rows.append(r)
    out["play"] = rows
    NP = U.nes_popular()
    rows = []
    for key, x in sorted(NP["pick"].items(), key=lambda x: -x[1]["n"]):
        c, k = key.split("|", 1)
        e = fb.get(c)
        if e and x["n"]:
            r = S.row(S.nc.get(c) or S.find(e["t"], e["h"], e["a"]), e["t"], e["h"], e["a"], False, k=k, v=x["n"])
            if x.get("o"):
                r.setdefault("o", x["o"])
            rows.append(r)
            if len(rows) >= N:
                break
    out["pick"] = rows
    rows = []
    try:
        pe = U.iddaa_get("played-event-percentage?sportType=2") or {}
        po = U.iddaa_get("outcome-play-percentages?sportType=2") or {}
        ev = {str(e.get("i")): e for e in (U.iddaa_get("events?st=2&type=0&version=0") or {}).get("events") or []}
        for c, p in sorted(pe.items(), key=lambda x: -x[1]):
            e = ev.get(c)
            if not e or not p or not lo < (e.get("d") or 0) <= hi or not e.get("hn") or not e.get("an"):
                continue
            k = o = None
            for m in e.get("m") or []:
                if m.get("st") == 2:                  # mac sonucu (uzatmalar dahil)
                    w = {n: v for n, v in (po.get(c, {}).get(str(m.get("i"))) or {}).items() if v}
                    od = {str(x.get("no")): x.get("wodd") or x.get("odd") or 0 for x in m.get("o") or []}
                    if w and min(od.values(), default=0) > 1.01:    # bir taraf bahse kapaliysa yuzde yaniltir
                        k = max(w, key=w.get)
                        o = od.get(k)
                    break
            t, h, a = e["d"], U.fx(e["hn"]), U.fx(e["an"])
            r = S.row(S.find(t, h, a, True), t, h, a, True, k=k if k in ("1", "2") else None, v=round(p, 1))
            if o and k:
                r.setdefault("o", o)
            rows.append(r)
            if len(rows) >= N:
                break
    except Exception as ex:
        print("   top10: basketbol oynanma yuzdeleri okunamadi:", ex)
    out["bask"] = rows
    return out


def trades(conds, extra="", since=0, pages=15):
    """Pazarlarin islemleri (yeniden eskiye). since: bu andan eskiye inilmez."""
    cur, base = None, PM + extra + "&condition=" + ",".join(conds)
    for _ in range(pages):
        d = get(base + ("&cursor=" + urllib.parse.quote(cur) if cur else ""))
        for x in d.get("data") or []:
            if x["timestamp"] < since:
                return
            yield x
        cur = (d.get("pagination") or {}).get("next_cursor")
        if not cur:
            return


_ev = {}


def events(tag, off):
    """Polymarket olaylarinin bir sayfasi (hacme gore; ayni calismada bir kez indirilir)."""
    if (tag, off) not in _ev:
        _ev[tag, off] = get(f"{U.GAMMA}&tag_slug={tag}&offset={off}&end_date_min={iso(time.time())[:-1]}:00Z") or []
    return _ev[tag, off]


def market(S, pages=25):
    """Sitedeki maclarin piyasa ihtimalleri: {mac: [1, X, 2, az islem mi]} (yuzde; basketbolda X yok).
    Alis ve satis teklifinin ortasi alinir; teklif arasi genisse ya da toplam %100'den uzaksa mac atlanir."""
    out, now = {}, time.time()

    def mid(m):
        a, b = m.get("bestBid"), m.get("bestAsk")
        return (a + b) / 2 if a and b and 0 < a < b < 1 and b - a <= 0.08 else None

    for tag, bb in (("soccer", False), ("basketball", True)):
        for off in range(0, pages * 100, 100):
            try:
                rows = events(tag, off)
            except Exception as ex:
                print(f"   piyasa: {tag} {off} okunamadi:", ex, flush=True)
                break
            for e in rows:
                nm = re.split(r" vs\.? ", e.get("title") or "")
                mk = [m for m in e.get("markets") or [] if m.get("sportsMarketType") == "moneyline"]
                if len(nm) != 2 or " - " in nm[1] or len(mk) != (1 if bb else 3) or not e.get("startTime"):
                    continue
                t = U.pdate(e["startTime"][:16] + "Z").timestamp()
                s = S.find(t, nm[0], nm[1], bb) if t > now else None
                if not s or s["id"] in out:
                    continue
                side = lambda n: "1" if U.name_sim(n, s["hn"]) >= U.name_sim(n, s["an"]) else "2"
                p = {}
                if bb:
                    v, o = mid(mk[0]), json.loads(mk[0].get("outcomes") or "[]")
                    if v and len(o) == 2 and side(o[0]) != side(o[1]):
                        p = {side(o[0]): v, side(o[1]): 1 - v}
                else:
                    for m in mk:
                        g = m.get("groupItemTitle") or ""
                        p["X" if g.startswith("Draw") else side(g)] = mid(m)
                ks = ("1", "2") if bb else ("1", "X", "2")
                if any(not p.get(k) for k in ks) or not 0.92 <= sum(p.values()) <= 1.08:
                    continue
                w = sum(p.values())
                few = sum(float(m.get("volume") or 0) for m in mk) < 1000
                out[s["id"]] = [round(100 * p[k] / w, 1) if k in ks else None for k in ("1", "X", "2")] + [1 if few else 0]
            if len(rows) < 100:
                break
    return out


def world(S, lo, hi):
    """money, cnt, hour, big (Polymarket: futbol + basketbol)"""
    ms = []
    for tag, bb in (("soccer", False), ("basketball", True)):
        for off in (0, 100, 200):
            rows = events(tag, off)
            for e in rows:
                nm = re.split(r" vs\.? ", e.get("title") or "")
                if len(nm) != 2 or " - " in nm[1] or not e.get("startTime"):
                    continue
                t = U.pdate(e["startTime"][:16] + "Z").timestamp()
                mk = [m for m in e.get("markets") or [] if m.get("sportsMarketType") == "moneyline" and m.get("conditionId")]
                vol = sum(float(m.get("volume") or 0) for m in mk)
                if mk and vol > 0 and lo < t <= hi:
                    ms.append({"t": t, "h": nm[0], "a": nm[1], "bb": bb, "vol": vol, "mk": mk,
                               "m": S.find(t, nm[0], nm[1], bb)})
            if len(rows) < 100:
                break
    if not ms:
        return {}
    ms.sort(key=lambda x: -x["vol"])
    info = {}                                         # pazar -> (mac, evet secenegi, hayir secenegi)
    for m in ms:
        hn, an = (m["m"]["hn"], m["m"]["an"]) if m["m"] else (m["h"], m["a"])
        m["side"] = lambda n, hn=hn, an=an: "1" if U.name_sim(n, hn) >= U.name_sim(n, an) else "2"
        for x in m["mk"]:
            g = x.get("groupItemTitle") or ""
            k = None if m["bb"] else "X" if g.startswith("Draw") else m["side"](g)
            info[x["conditionId"]] = (m, k, {"1": "X2", "X": "12", "2": "1X"}.get(k))

    def key(x):
        m, yes, no = info[x["condition_id"]]
        return m["side"](x["outcome"]) if m["bb"] else yes if x["outcome"] == "Yes" else no

    row = lambda m, **kw: S.row(m["m"], m["t"], m["h"], m["a"], m["bb"], **kw)
    out = {}
    # bahis adedi ve secenek paylari: en yuksek hacimli maclarin tum islemleri
    for m in ms[:22]:
        n = buys = usd = sz = 0
        amt = defaultdict(float)
        for x in trades([x["conditionId"] for x in m["mk"]]):
            n += 1
            sz += x["size"]
            if x["side"] != "BUY":                    # satis: yatirilan paranin geri cekilmesi
                continue
            buys += 1
            usd += x["size"] * x["price"]
            k = key(x)
            if k in ("1", "X", "2"):
                amt[k] += x["size"] * x["price"]
        m["n"], m["more"] = buys, n >= 15000
        m["usd"] = usd * max(1, m["vol"] / sz) if m["more"] else usd     # islemlerin hepsi okunamadiysa orantilanir
        if sum(amt.values()):
            m["k"] = max(amt, key=amt.get)
            m["sh"] = round(100 * amt[m["k"]] / sum(amt.values()))
    out["money"] = [row(m, k=m.get("k"), sh=m.get("sh"), v=int(m["usd"]))
                    for m in sorted((m for m in ms if m.get("usd", 0) >= 1), key=lambda m: -m["usd"])[:N]]
    out["cnt"] = [row(m, k=m.get("k"), sh=m.get("sh"), v=m["n"], more=1 if m["more"] else None)
                  for m in sorted((m for m in ms if m.get("n")), key=lambda m: -m["n"])[:N]]
    conds = list(info)
    hr, hk, big = defaultdict(float), defaultdict(lambda: defaultdict(float)), []
    since = time.time() - 3600
    for i in range(0, len(conds), 20):
        part = conds[i:i + 20]
        for x in trades(part, "&side=BUY", since=since):
            m = info[x["condition_id"]][0]
            v = x["size"] * x["price"]
            hr[id(m)] += v
            if key(x) in ("1", "X", "2"):
                hk[id(m)][key(x)] += v
        for x in trades(part, "&side=BUY&filter_type=CASH&filter_amount=500", pages=3):
            big.append((x["size"] * x["price"], x))
    out["hour"] = [row(m, k=max(hk[id(m)], key=hk[id(m)].get) if hk[id(m)] else None, v=int(hr[id(m)]))
                   for m in sorted((m for m in ms if hr[id(m)] >= 1), key=lambda m: -hr[id(m)])[:N]]
    out["big"] = [row(info[x["condition_id"]][0], k=key(x), v=int(v), at=iso(x["timestamp"]))
                  for v, x in sorted(big, key=lambda b: -b[0])[:N]]
    return out


def exchange(S, lo, hi):
    rows = []
    for e in sorted((e for e in U.money_volumes() if e["cur"] == "£" and lo < e["t"] <= hi), key=lambda e: -e["o"])[:N]:
        rows.append(S.row(S.find(e["t"], e["h"], e["a"]), e["t"], e["h"], e["a"], False, v=int(e["o"])))
    return {"exch": rows}


def build(old=None):
    """Tum listeler: {"t": zaman, "l": {liste: {"t": zaman, "r": [satir]}}}. Satirda pr: bir saat onceki sira.
    dv / dm: miktarin son dm dakikadaki degisimi (en fazla bir saat).
    q: son bir saatin siralamalari ve miktarlari [[zaman, {liste: [satir ozeti]}, {liste: [miktar]}]]."""
    S, now = Site(), time.time()
    lo, hi = now + 120, now + 48 * 3600
    stamp = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    got = {}
    for f in (turkey, world, exchange):
        try:
            got.update(f(S, lo, hi))
        except Exception as ex:
            print(f"   top10: {f.__name__} okunamadi:", ex, flush=True)
    ol = (old or {}).get("l") or {}
    # ayni mac (ve tercih listelerinde ayni secenek) bir saat once kacinciydi
    hist = [x for x in (old or {}).get("q") or [] if now - x[0] < 3600 + STEP / 2]
    base, snap, vals = hist[0][1] if hist else {}, {}, {}
    was = next((x for x in hist if len(x) > 2), None)
    rk = lambda n, r: zlib.crc32(repr((n, r["hn"], r["an"], r["d"][:10]) + ((r.get("k"),) if n == "pick" else (r.get("k"), r.get("at"), r["v"]) if n == "big" else ())).encode("utf-8"))
    out = {}
    for n in ("play", "bask", "pick", "cnt", "money", "hour", "big", "exch"):
        prev = ol.get(n) or {}
        if got.get(n):
            pos = {x: i + 1 for i, x in enumerate(base.get(n) or [])}
            snap[n], vals[n] = [rk(n, r) for r in got[n]], [r["v"] for r in got[n]]
            if was and n not in ("hour", "big"):
                ov = dict(zip(was[1].get(n) or [], was[2].get(n) or []))
                for r, x in zip(got[n], snap[n]):
                    if x in ov:
                        r["dv"], r["dm"] = round(r["v"] - ov[x], 1), round((now - was[0]) / 60)
            for r in got[n]:
                if pos:
                    r["pr"] = pos.get(rk(n, r), 0)    # 0: listeye yeni girdi
            out[n] = {"t": stamp, "r": got[n]}
        elif prev.get("r") and now - U.pdate(prev["t"]).timestamp() < 3 * 3600:
            left = [r for r in prev["r"] if U.pdate(r["d"]).timestamp() > now]
            if left:
                out[n] = {"t": prev["t"], "r": left}
    pm = (old or {}).get("pm") or {}
    try:
        r = market(S)
        if r:
            pm = {"t": stamp, "r": r}
    except Exception as ex:
        print("   piyasa ihtimalleri okunamadi:", ex, flush=True)
    if pm.get("t") and now - U.pdate(pm["t"]).timestamp() > 3 * 3600:
        pm = {}
    print(f"   piyasa ihtimali: {len(pm.get('r') or {})} mac", flush=True)
    print("   top10: " + ", ".join(f"{n} {len(v['r'])}" for n, v in out.items()), flush=True)
    lu = (old or {}).get("lu") or {}                  # aciklanan kadrolarda ilk 11'de olmayan duzenli oyuncular
    try:
        for m in S.fb:
            S.by[m["o"]]["_dt"] = datetime.fromtimestamp(m["t"], timezone.utc)
        lu = extra.lu_check([S.by[m["o"]] for m in S.fb], U.cache_read(os.path.join(U.ROOT, "data", "lu.json")),
                            lu, datetime.fromtimestamp(now, timezone.utc))
    except Exception as ex:
        print("   kadrolar okunamadi:", ex, flush=True)
    print(f"   aciklanan kadro: {len(lu)} mac", flush=True)
    return {"t": stamp, "l": out, "pm": pm, "lu": lu, "q": hist + [[int(now), snap, vals]]}


def publish(url, key):
    """Yeni ceyrek saate girildiyse listeleri yeniler ve Supabase Storage'a yazar."""
    url, key = "".join((url or "").split()).rstrip("/"), "".join((key or "").split())
    if not url or not key:
        return
    now = datetime.now(timezone.utc)
    old = live.get(f"{url}/storage/v1/object/public/live/hot.json?t={int(now.timestamp())}")
    if old and old.get("t") and U.pdate(old["t"]).timestamp() // STEP == now.timestamp() // STEP:
        return
    U.NES_TTL[:] = [5 * 60, 5 * 60]
    d = build(old)
    if not d["l"]:
        return
    h = {"apikey": key, "User-Agent": "analiz365-live/1.0 (python-urllib)", "Content-Type": "application/json",
         "x-upsert": "true", "cache-control": "max-age=60"}
    if key.startswith("eyJ"):
        h["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url + "/storage/v1/object/live/hot.json", method="POST", headers=h,
                                 data=json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    with urllib.request.urlopen(req, timeout=30) as r:
        print("top10: Supabase'e yazildi", r.status, flush=True)


def write_local():
    d = build(U.cache_read(OUT))
    if d["l"]:
        U.cache_write(OUT, d)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        write_local()
    except Exception as ex:
        print("top10 atlandi:", ex)
    sys.exit(0)
