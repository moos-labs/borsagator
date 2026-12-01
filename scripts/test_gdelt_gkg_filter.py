#!/usr/bin/env python3
"""Tests for scripts/gdelt_gkg_filter.py (INS-DATA-002 item 2, G3 pilot).
Standalone, stdlib only, synthetic 27-column GKG rows, no network."""
import contextlib
import csv
import io
import importlib.util
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import zipfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKS = {"pass": 0, "fail": 0}


def check(name, ok, detail=""):
    CHECKS["pass" if ok else "fail"] += 1
    if not ok:
        print("FAIL %s %s" % (name, detail))


def load(name, fn):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(ROOT, "scripts", fn))
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


G = load("gkg_t", "gdelt_gkg_filter.py")

ALIASES_CSV = os.path.join(ROOT, "evaluation", "gdelt_alias_table.csv")


def gkg_line(rec="20240515000000-T1075", date="20240515000000",
             source="dostor.org", url="https://www.dostor.org/1",
             orgs="Telecom Egypt,123", themes="ECON_STOCKMARKET",
             locs="", tone="1.27,2.22,0.95,3.17,1.5,0.5,400", ncols=27):
    """27-column layout, both streams: id 0, date 1, source-collection-id 2,
    source 3, url 4, themes 7, locations 10, orgs 14, tone 15."""
    cols = [""] * ncols
    if ncols == 27:
        cols[0], cols[1], cols[2] = rec, date, "1"
        cols[3], cols[4] = source, url
        cols[7], cols[10], cols[14], cols[15] = themes, locs, orgs, tone
    return "\t".join(cols)


def loaded():
    return G.load_aliases(ALIASES_CSV)


def test_alias_table_loads():
    items, blocks, reqs, pre = loaded()
    tickers = {t for _, ts in items for t in ts}
    check("38 tickers", len(tickers) == 38, str(len(tickers)))
    check("every alias nonempty", all(a.strip() for a, _ in items))
    check("prefilter hits normalized line",
          pre(G.norm("x Telecom Egypt y")) and not pre(G.norm("x Vodafone y")))
    check("blocks lowercase-normalized",
          all(b == b.lower() for bs in blocks.values() for b in bs))
    check("requires lowercase-normalized",
          all(q == q.lower() for qs in reqs.values() for q in qs))
    check("PHDC block present",
          "club palm hills" in blocks.get("PHDC", set()), str(blocks.get("PHDC")))
    check("require map keyed by alias",
          reqs.get("e finance") == {"egypt"}
          and reqs.get("sodic") == {"egypt", "development"}
          and reqs.get("mm group") == {"egypt"}, str(reqs))


def test_match_orgs_real():
    items, blocks, reqs, _ = loaded()
    bt = G.match_orgs("Telecom Egypt,10;Vodafone Egypt,55", items, blocks, reqs)
    check("ETEL matched", set(bt) == {"ETEL"}, str(bt))
    check("entry captured", bt["ETEL"] == {"Telecom Egypt"}, str(bt))
    bt = G.match_orgs("Talaat Moustafa Group Holdings,3", items, blocks, reqs)
    check("TMGH via alt", set(bt) == {"TMGH"}, str(bt))
    bt = G.match_orgs("Commercial International Bank,7", items, blocks, reqs)
    check("COMI via bank alias", set(bt) == {"COMI"}, str(bt))
    bt = G.match_orgs("المصرية للاتصالات,9", items, blocks, reqs)
    check("ETEL via verified arabic", set(bt) == {"ETEL"}, str(bt))
    bt = G.match_orgs("Telecom Egypt,1;Talaat Moustafa Group,2", items, blocks, reqs)
    check("multi-issuer pairing exact",
          bt.get("ETEL") == {"Telecom Egypt"}
          and bt.get("TMGH") == {"Talaat Moustafa Group"}, str(bt))


def test_match_orgs_blocks_and_noise():
    items, blocks, reqs, _ = loaded()
    check("Club Palm Hills blocked for PHDC",
          G.match_orgs("Club Palm Hills,20", items, blocks, reqs) == {})
    bt = G.match_orgs("Palm Hills Developments,20", items, blocks, reqs)
    check("Palm Hills Developments matches PHDC", set(bt) == {"PHDC"}, str(bt))
    check("no COMI on bare 'Commercial International'",
          G.match_orgs("Negotiations Commercial International,4", items, blocks, reqs) == {})
    check("Telecom Egypt Confidence blocked for ETEL",
          G.match_orgs("Telecom Egypt Confidence,4", items, blocks, reqs) == {})
    check("Egyptian Exchange (the bourse) matches nothing",
          G.match_orgs("Egyptian Exchange,4", items, blocks, reqs) == {})


def test_pilot_six_fixes():
    """The six false-hit patterns from docs/gdelt-gkg-pilot-2024-05.md."""
    items, blocks, reqs, _ = loaded()
    m = lambda orgs: G.match_orgs(orgs, items, blocks, reqs)
    # 1. EFIH: generic 'E Finance' needs Egypt context; full names stand alone
    check("EFIH bare 'E Finance' dropped", m("E Finance,3") == {})
    check("EFIH bare 'eFinance' dropped", m("eFinance,3") == {})
    check("EFIH 'E-Finance Egypt' kept", set(m("E-Finance Egypt,3")) == {"EFIH"})
    check("EFIH full-name variant without context",
          set(m("E-Finance for Digital and Financial Investments SAE,3")) == {"EFIH"})
    check("EFIH canonical (typo) full name without context",
          set(m("E-Finance For Digital and Financial Investements SAE,3")) == {"EFIH"})
    # 2. PHDC: squash-club phrases blocked
    check("PHDC 'Palm Hills Club' blocked", m("Palm Hills Club,3") == {})
    check("PHDC 'Palm Hills Sports Club' blocked", m("Palm Hills Sports Club,3") == {})
    check("PHDC 'Academy Palm Hills' blocked", m("Academy Palm Hills,3") == {})
    check("PHDC developer still matches",
          set(m("Palm Hills Development Company,3")) == {"PHDC"})
    # 3. SAUD: Egypt variants only
    check("SAUD 'Al Baraka Bank Pakistan' dropped", m("Al Baraka Bank Pakistan,3") == {})
    check("SAUD 'Al Baraka Bank Tunisia' dropped", m("Al Baraka Bank Tunisia,3") == {})
    check("SAUD bare 'Al Baraka Bank' dropped", m("Al Baraka Bank,3") == {})
    check("SAUD 'Al Baraka Group' dropped", m("Al Baraka Group,3") == {})
    check("SAUD 'Al Baraka Bank Egypt' kept", set(m("Al Baraka Bank Egypt,3")) == {"SAUD"})
    check("SAUD 'Al Baraka Egypt' kept", set(m("Al Baraka Egypt,3")) == {"SAUD"})
    # 4. CIRA: Philadelphia building blocked
    check("CIRA 'Cira Center' blocked", m("Cira Center,3") == {})
    check("CIRA 'Cira Centre' blocked", m("Cira Centre,3") == {})
    check("CIRA Education kept", set(m("CIRA Education,3")) == {"CIRA"})
    # 5. OCDI: bare 'Sodic' (soil term) needs Egypt/development context
    check("OCDI bare 'Sodic' dropped", m("Sodic,3") == {})
    check("OCDI 'SODIC Egypt' kept", set(m("SODIC Egypt,3")) == {"OCDI"})
    check("OCDI full name without context",
          set(m("Six of October Development and Investment,3")) == {"OCDI"})
    # 6. MTIE: 'MM Group' needs Egypt context; long aliases stand alone
    check("MTIE bare 'MM Group' dropped", m("MM Group,3") == {})
    check("MTIE 'MM Group Egypt' kept", set(m("MM Group Egypt,3")) == {"MTIE"})
    check("MTIE long alias without context",
          set(m("MM Group for Industry and International Trade,3")) == {"MTIE"})
    # require-fail falls through to a shorter alias of another ticker
    bt = m("E Finance,1;Telecom Egypt,2")
    check("require-fail does not eat sibling entries",
          set(bt) == {"ETEL"}, str(bt))


def test_process_blob():
    items, blocks, reqs, pre = loaded()
    lines = "\n".join([
        gkg_line(rec="R1", orgs="Telecom Egypt,10"),
        gkg_line(rec="R2", orgs="Club Palm Hills,5", source="example.com",
                 url="https://example.com/a"),
        gkg_line(rec="R3", orgs="", source="almasryalyoum.com",
                 url="https://www.almasryalyoum.com/news/details/1"),
        gkg_line(rec="R4", orgs="Unrelated Corp,1", source="example.net",
                 url="https://example.net/b"),
        gkg_line(rec="R6", orgs="Telecom Egypt,1;Talaat Moustafa Group,2",
                 source="reuters.com", url="https://www.reuters.com/x"),
        "too\tfew\ttelecom egypt",  # hits the prefilter, then malformed
    ])
    rows, mrows, bad = G.process_blob("20240515000000.gkg.csv.zip", "english",
                               lines.encode(), items, blocks, reqs, pre)
    by_id = {r["gkg_record_id"]: r for r in rows}
    check("R1 alias+both", by_id["R1"]["reason"] == "both"
          and by_id["R1"]["tickers"] == ["ETEL"], str(by_id.get("R1")))
    check("R1 source/url from 27-col positions",
          by_id["R1"]["source"] == "dostor.org"
          and by_id["R1"]["url"] == "https://www.dostor.org/1")
    check("R2 blocked -> dropped", "R2" not in by_id)
    check("R3 eg_domain only, no tickers", by_id["R3"]["reason"] == "eg_domain"
          and by_id["R3"]["tickers"] == [], str(by_id.get("R3")))
    check("R4 noise dropped", "R4" not in by_id)
    check("non-27-col line counted malformed", bad == 1, str(bad))
    check("R6 matched_by_ticker paired",
          by_id["R6"]["matched_by_ticker"] == {
              "ETEL": ["Telecom Egypt"], "TMGH": ["Talaat Moustafa Group"]},
          str(by_id.get("R6")))
    check("tone parsed", by_id["R1"]["tone"] == "1.27"
          and by_id["R1"]["word_count"] == "400")
    check("blob without needles yields nothing",
          G.process_blob("f", "english", gkg_line(
              rec="Z", orgs="Nope,1", source="x.io",
              url="https://x.io/").encode(), items, blocks, reqs, pre) == ([], [], 0))


THEMES_CSV = os.path.join(ROOT, "evaluation", "gdelt_macro_themes.csv")


def test_macro_filter():
    t2f, countries, names, feats, sha = G.load_themes(THEMES_CSV)
    check("macro lookup: verified token present",
          t2f.get("ECON_INFLATION") == "monetary_fx")
    check("macro lookup: fabricated name absent", "ECON_INTERESTRATES" not in t2f)
    check("macro lookup: EPU_POLICY is feature-only",
          "EPU_POLICY" in feats and "EPU_POLICY" not in t2f)
    check("macro lookup: WB_696 is feature-only",
          "WB_696_PUBLIC_SECTOR_MANAGEMENT" in feats
          and "WB_696_PUBLIC_SECTOR_MANAGEMENT" not in t2f)
    check("macro lookup: too-broad bucket excluded", "GENERAL_HEALTH" not in t2f)
    check("macro lookup: geo parsed",
          "EG" in countries and "MU" in countries and "suez" in names)
    check("macro lookup: sha", len(sha) == 64)
    items, blocks, reqs, _ = loaded()
    needles = ([G.norm(t) for t in t2f] + [G.norm(n) for n in names])
    pre = G.load_aliases(ALIASES_CSV, extra_needles=needles)[3]
    macro = (t2f, countries, names, feats)

    def blob(lines):
        return G.process_blob("f", "english", "\n".join(lines).encode(),
                              items, blocks, reqs, pre, macro=macro,
                              do_company=True, do_macro=True)

    loc_eg = "2#Cairo#EG#EG#31.25#30.05#EG"
    loc_us = "2#Washington#US#US#38.9#-77.03#US"
    loc_mu = "2#Muscat#MU#MU#23.6#58.5#MU"
    loc_suez_nocc = "2#Suez Canal#XX#XX#30.5#32.3#XX"
    rows, mrows, bad = blob([
        gkg_line(rec="M1", orgs="Nope,1", source="example.com",
                 url="https://example.com/1", themes="ECON_INFLATION;EPU_POLICY",
                 locs=loc_eg),
        gkg_line(rec="M2", orgs="Nope,1", source="example.com",
                 url="https://example.com/2", themes="ECON_INFLATION", locs=loc_us),
        gkg_line(rec="M3", orgs="Nope,1", source="example.com",
                 url="https://example.com/3", themes="ECON_INFLATION", locs=""),
        gkg_line(rec="M4", orgs="Nope,1", source="example.com",
                 url="https://example.com/4", themes="UNRELATED_TOKEN", locs=loc_eg),
        gkg_line(rec="M5", orgs="Nope,1", source="example.com",
                 url="https://example.com/5", themes="MARITIME", locs=loc_suez_nocc),
        gkg_line(rec="M6", orgs="Nope,1", source="example.com",
                 url="https://example.com/6", themes="ECON_OILPRICE", locs=loc_mu),
        gkg_line(rec="M7", orgs="Nope,1", source="example.com",
                 url="https://example.com/7", themes="EPU_POLICY", locs=loc_eg),
    ])
    by_id = {r["gkg_record_id"]: r for r in mrows}
    check("macro theme+EG captured", "M1" in by_id
          and by_id["M1"]["themes"] == ["ECON_INFLATION"]
          and by_id["M1"]["families"] == ["monetary_fx"]
          and by_id["M1"]["features"] == ["EPU_POLICY"], str(by_id.get("M1")))
    check("macro theme+US dropped", "M2" not in by_id)
    check("macro theme, no geo dropped", "M3" not in by_id)
    check("macro EG-only (no theme) dropped", "M4" not in by_id)
    check("macro suez name-rule captured", "M5" in by_id, str(by_id.get("M5")))
    # 1045 review F1: "Suez Canal#XX" is a core water body with no country
    check("F1 Suez Canal with XX country sets geo_core",
          by_id["M5"]["geo_core"] == 1, str(by_id.get("M5")))
    _, mrows_tw, _ = blob([gkg_line(
        rec="M5T", orgs="Nope,1", source="example.com",
        url="https://example.com/5t", themes="MARITIME",
        locs="2#Suez Township, Illinois#US#USIL#40.1#-89.2#1")])
    check("F1 US Suez namesake still not core",
          all(r["geo_core"] == 0 for r in mrows_tw), str(mrows_tw))
    check("macro FIPS MU captured", "M6" in by_id, str(by_id.get("M6")))
    check("macro feature token never a row filter", "M7" not in by_id)
    check("macro captured rows keep company channel independent",
          all(r["gkg_record_id"] not in {x["gkg_record_id"] for x in rows}
              for r in mrows))
    # F3: Egypt listed after five non-core locations still sets geo_core
    five = ";".join("2#Place%d#MU#MU#1.0#1.0#MU" % i for i in range(5))
    rows_f3, mrows_f3, _ = G.process_blob(
        "f", "english", gkg_line(rec="F3A", orgs="Nope,1", source="example.com",
                                 url="https://example.com/f3a",
                                 themes="ECON_INFLATION",
                                 locs=five + ";" + loc_eg).encode(),
        items, blocks, reqs, pre, macro=macro, do_company=True, do_macro=True)
    check("F3 core location after five non-core still flags geo_core",
          len(mrows_f3) == 1 and len(mrows_f3[0]["geo"]) == 5
          and mrows_f3[0]["geo_core"] == 1, str(mrows_f3))
    # F-1045d-2: a namesake outside Egypt is not core
    rows_ar, mrows_ar, _ = G.process_blob(
        "f", "english", gkg_line(rec="AR1", orgs="Nope,1", source="example.com",
                                 url="https://example.com/ar1",
                                 themes="ECON_INFLATION",
                                 locs="3#Egypt, Arkansas, United States#US#USAR#35.8#-91.3#0;"
                                      + loc_mu + ";" + loc_eg.replace("EG", "MU")).encode(),
        items, blocks, reqs, pre, macro=macro, do_company=True, do_macro=True)
    # F-1045f-4: all() passes on an empty capture, so require the namesake
    # record itself before reading its flag
    ar1 = [r for r in mrows_ar if r["gkg_record_id"] == "AR1"]
    check("Egypt, Arkansas (US) namesake record captured exactly once",
          len(ar1) == 1, str(mrows_ar))
    check("Egypt, Arkansas (US) does not set geo_core",
          len(ar1) == 1 and ar1[0]["geo_core"] == 0, str(ar1))
    # ARCH-1045-1: a core-name namesake carrying a non-Egypt country code is
    # not retained in the exported geo list, so the carried negative is the
    # only geo signal the row exports
    loc_suez_us = "3#Suez Township, Illinois, United States#US#USIL#38.6#-89.1#0"
    _, mrows_us, _ = blob([
        gkg_line(rec="US1", orgs="Nope,1", source="example.com",
                 url="https://example.com/us1", themes="ECON_INFLATION",
                 locs=loc_suez_us + ";" + loc_mu)])
    check("Suez Township, Illinois (US) not retained in exported geo list",
          len(mrows_us) == 1 and mrows_us[0]["geo_core"] == 0
          and mrows_us[0]["geo"] == ["Muscat"], str(mrows_us))
    # a core-name water body carries no country (GDELT writes XX) and stays
    _, mrows_xx, _ = blob([
        gkg_line(rec="XX1", orgs="Nope,1", source="example.com",
                 url="https://example.com/xx1", themes="MARITIME",
                 locs=loc_suez_nocc)])
    check("Suez name-rule water body (XX) still captured",
          len(mrows_xx) == 1 and mrows_xx[0]["geo"] == ["Suez Canal"],
          str(mrows_xx))
    check("F3 non-core record has geo_core 0",
          by_id["M6"]["geo_core"] == 0, str(by_id.get("M6")))
    rows_off, mrows_off, _ = G.process_blob(
        "f", "english", gkg_line(rec="M8", orgs="Nope,1", source="example.com",
                                 url="https://example.com/8",
                                 themes="ECON_INFLATION", locs=loc_eg).encode(),
        items, blocks, reqs, pre)
    check("macro off -> no macro rows", mrows_off == [] and rows_off == [])
    # done-but-not-macro_done: company channel skipped, macro still captured
    rows_c, mrows_c, _ = G.process_blob(
        "f", "english", gkg_line(rec="M9", orgs="Telecom Egypt,9",
                                 themes="ECON_INFLATION", locs=loc_eg).encode(),
        items, blocks, reqs, pre, macro=macro,
        do_company=False, do_macro=True)
    check("done-but-not-macro_done selection",
          rows_c == [] and len(mrows_c) == 1
          and mrows_c[0]["gkg_record_id"] == "M9", str((rows_c, mrows_c)))


def test_list_files_and_range():
    with tempfile.TemporaryDirectory() as d:
        mp = os.path.join(d, "masterfilelist.txt")
        with open(mp, "w") as f:
            f.write("100 md5a https://data.gdeltproject.org/gdeltv2/20240515090000.gkg.csv.zip\n")
            f.write("100 md5b https://data.gdeltproject.org/gdeltv2/20240515091500.gkg.csv.zip\n")
            f.write("100 md5c https://data.gdeltproject.org/gdeltv2/20240601000000.gkg.csv.zip\n")
            f.write("100 md5d https://data.gdeltproject.org/gdeltv2/20240515090000.events.csv.zip\n")
        files = G.list_files([(mp, "english")], "20240501000000", "20240531235959")
        check("only in-range gkg files", [u.rsplit('/',1)[-1] for u, _ in files] ==
              ["20240515090000.gkg.csv.zip", "20240515091500.gkg.csv.zip"], str(files))
        check("stream tag", all(s == "english" for _, s in files))


def test_fetch_guards():
    try:
        G.fetch("https://example.com/evil.zip")
        check("non-GDELT host refused", False)
    except ValueError as e:
        check("non-GDELT host refused", "refusing" in str(e), str(e))
    try:
        G.fetch("ftp://data.gdeltproject.org/x.zip")
        check("non-HTTPS scheme refused", False)
    except ValueError as e:
        check("non-HTTPS scheme refused", "scheme" in str(e), str(e))


def _args(st, out):
    class A:
        pass
    a = A()
    a.aliases, a.state, a.out = ALIASES_CSV, st, out
    a.start, a.end = "20240501000000", "20240531235959"
    a.master, a.master_translation, a.workers, a.budget_seconds = None, None, 1, 0
    return a


def _empty_master(d):
    mp = os.path.join(d, "masterfilelist.txt")
    with open(mp, "w") as f:  # one out-of-range file: nothing to fetch
        f.write("100 md5a https://data.gdeltproject.org/gdeltv2/20200115090000.gkg.csv.zip\n")
    return mp


def test_config_binding():
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "state"), os.path.join(d, "out")
        os.makedirs(st)
        json.dump({"aliases_sha256": "x", "start": "2019", "end": "2020",
                   "out": out}, open(os.path.join(st, "config.json"), "w"))
        try:
            G.run_fetch(_args(st, out))
            check("config mismatch refuses", False)
        except SystemExit as e:
            check("config mismatch refuses", "mismatch" in str(e)
                  and "fresh --out" in str(e), str(e))
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "state"), os.path.join(d, "out")
        os.makedirs(st)
        with open(os.path.join(st, "config.json"), "w") as f:
            f.write('{"aliases_sha256": "x", "sta')  # interrupted write
        try:
            G.run_fetch(_args(st, out))
            check("unreadable config refuses cleanly", False)
        except SystemExit as e:
            check("unreadable config refuses cleanly", "unreadable" in str(e), str(e))
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "state"), os.path.join(d, "out")
        os.makedirs(st)
        os.makedirs(out)
        with open(os.path.join(out, "matches.jsonl"), "w") as f:
            f.write('{"gkg_record_id": "OLD"}\n')  # stale rows, no config
        try:
            G.run_fetch(_args(st, out))
            check("fresh bind with stale matches refuses", False)
        except SystemExit as e:
            check("fresh bind with stale matches refuses",
                  "fresh --out" in str(e), str(e))


def test_config_atomic_and_restart():
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "state"), os.path.join(d, "out")
        a = _args(st, out)
        a.master = _empty_master(d)
        G.run_fetch(a)  # fresh bind, nothing in range to fetch
        check("config written", os.path.exists(os.path.join(st, "config.json")))
        check("no temp file left behind",
              not os.path.exists(os.path.join(st, "config.json.tmp")))
        cfg = json.load(open(os.path.join(st, "config.json")))
        check("config content", cfg["start"] == "20240501000000"
              and cfg["end"] == "20240531235959"
              and cfg["out"] == os.path.abspath(out), str(cfg))
        # normal restart: unchanged config + existing matches must proceed
        with open(os.path.join(out, "matches.jsonl"), "a") as f:
            f.write('{"gkg_record_id": "KEPT"}\n')
        G.run_fetch(_args(st, out))
        check("normal restart proceeds, output preserved",
              os.path.getsize(os.path.join(out, "matches.jsonl")) > 0)
        check("restart wrote no second config tmp",
              not os.path.exists(os.path.join(st, "config.json.tmp")))


def test_restart_and_finalize():
    items, blocks, reqs, pre = loaded()
    with tempfile.TemporaryDirectory() as out:
        blob = gkg_line(rec="R1", orgs="Telecom Egypt,10").encode()
        zpath = os.path.join(out, "z.zip")
        with zipfile.ZipFile(zpath, "w") as z:
            z.writestr("20240515000000.gkg.csv", blob.decode())
        with zipfile.ZipFile(zpath) as z:
            rows, _, _ = G.process_blob("f", "english", z.read(z.namelist()[0]),
                                     items, blocks, reqs, pre)
        # duplicate lines (reprocess after crash) dedupe in finalize;
        # a truncated line (interrupted append) is skipped, not fatal
        with open(os.path.join(out, "matches.jsonl"), "w") as f:
            for r in rows + rows:
                f.write(json.dumps(r) + "\n")
            f.write('{"gkg_record_id": "BROKEN", "u')

        class A:
            pass
        a = A()
        a.out = out
        G.run_finalize(a)
        summary = list(csv.reader(open(_pub(out, "alias_hit_summary.csv"))))
        check("summary header", summary[0] == ["ticker", "org_entry", "rows",
                                               "ticker_distinct_days"])
        check("dedupe on finalize", summary[1][2] == "1", str(summary[1]))
        check("final output written",
              os.path.exists(_pub(out, "matches.parquet"))
              or os.path.exists(_pub(out, "matches.csv")))


def test_crash_recovery_tail():
    items, blocks, reqs, pre = loaded()
    blob = gkg_line(rec="R1", orgs="Telecom Egypt,10")
    # a record whose text has a 2-byte char; the crash cuts it in half
    good = {"gkg_record_id": "KEEP", "url": "u1", "date": "20240515000000",
            "stream": "english", "source": "s", "tickers": ["T"],
            "matched_org_entries": ["x"], "reason": "r", "tone": "0",
            "positive": "0", "negative": "0", "word_count": "1",
            "themes": "caf\u00e9"}
    line = (json.dumps(good, ensure_ascii=False) + "\n").encode("utf-8")
    partial = json.dumps(dict(good, gkg_record_id="CUT"),
                         ensure_ascii=False).encode("utf-8")
    cut_at = partial.index("\u00e9".encode("utf-8")) + 1  # mid-character
    partial = partial[:cut_at]
    with tempfile.TemporaryDirectory() as d:
        # (a) truncate helper: byte-safe, keeps complete lines only
        m = os.path.join(d, "m.jsonl")
        with open(m, "wb") as f:
            f.write(line + partial)
        removed = G.truncate_incomplete_tail(m)
        check("tail removed, bytes reported", removed == len(partial),
              str(removed))
        check("complete line kept", open(m, "rb").read() == line)
        check("complete file untouched", G.truncate_incomplete_tail(m) == 0
              and open(m, "rb").read() == line)
        e = os.path.join(d, "e.jsonl")
        open(e, "wb").write(partial)
        check("only a partial line leaves an empty file",
              G.truncate_incomplete_tail(e) == len(partial)
              and os.path.getsize(e) == 0)
        check("missing file is a no-op",
              G.truncate_incomplete_tail(os.path.join(d, "none")) == 0)
        # (b) finalize survives a split UTF-8 tail and exports
        out = os.path.join(d, "out")
        os.makedirs(out)
        with open(os.path.join(out, "matches.jsonl"), "wb") as f:
            f.write(line + partial)

        class A:
            pass
        a = A()
        a.out = out
        G.run_finalize(a)
        rows = list(csv.reader(open(_pub(out, "matches.csv"))))\
            if os.path.exists(_pub(out, "matches.csv")) else None
        summ = list(csv.reader(open(_pub(out, "alias_hit_summary.csv"))))
        check("finalize exports despite split UTF-8 tail",
              len(summ) == 2 and summ[1][2] == "1", str(summ))
        # (c) run_fetch truncates before appending: the replayed record
        # is not glued to the prefix and both survive finalize
        st, out2 = os.path.join(d, "st"), os.path.join(d, "out2")
        os.makedirs(out2)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("20240515000000.gkg.csv", blob)
        raw = buf.getvalue()
        orig = (G.list_files, G.fetch)
        G.list_files = lambda specs, s0, e0: [
            ("http://x/20240515000000.gkg.csv.zip", "english")]
        G.fetch = lambda url, timeout=90: raw

        class R:
            pass
        r = R()
        r.state, r.out, r.start, r.end = st, out2, "20240515", "20240515"
        r.aliases, r.master, r.master_translation = ALIASES_CSV, "m", None
        r.workers, r.budget_seconds = 1, 0
        try:
            # first run binds the config with nothing to do, then the
            # crash leaves a complete line plus a split-char partial
            G.list_files = lambda specs, s0, e0: []
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_fetch(r)
            open(os.path.join(out2, "matches.jsonl"), "wb").write(
                line + partial)
            G.list_files = lambda specs, s0, e0: [
                ("http://x/20240515000000.gkg.csv.zip", "english")]
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_fetch(r)
        finally:
            G.list_files, G.fetch = orig
        data = open(os.path.join(out2, "matches.jsonl"), "rb").read()
        lines = data.split(b"\n")
        check("every line parses after resume, none glued",
              data.endswith(b"\n") and all(
                  json.loads(x.decode("utf-8")) for x in lines if x),
              str(lines)[:200])
        check("replayed record present, cut record gone",
              b'"KEEP"' in data and b'"CUT"' not in data
              and data.count(b"R1") >= 1)


def _maxrss_kb(raw, platform):
    """ru_maxrss is bytes on macOS and KiB on Linux/BSD."""
    return raw // 1024 if platform == "darwin" else raw


def test_maxrss_units_normalized():
    """INS-FIX-1049f F4: a compliant ~129 MiB child passes on both OSes."""
    kib = 129 * 1024
    check("linux ru_maxrss stays KiB", _maxrss_kb(kib, "linux") == kib)
    check("macOS ru_maxrss bytes become KiB",
          _maxrss_kb(kib * 1024, "darwin") == kib)
    check("compliant macOS child is under the 250 MiB ceiling",
          _maxrss_kb(kib * 1024, "darwin") <= 250 * 1024
          and kib * 1024 > 250 * 1024)  # raw bytes would have failed


def test_finalize_bounded_memory():
    """INS-FIX-1049: --finalize streams input and output with bounded memory.

    Synthetic large shard (~300k lines, ~10%% duplicate keys, truncated
    tail). The finalizer runs in a child process; its peak RSS must stay
    under MAX_KB. The pre-fix in-memory finalizer holds every parsed row
    plus a flat copy and blows far past it on this shard. Output is
    checked against streaming-computed expected values."""
    import subprocess
    N = 300000
    MAX_KB = 250 * 1024  # 250 MB peak RSS ceiling for the child
    MN = 400000  # macro fixture lines
    # _stk closes the parquet readers before the temp dir is removed
    with tempfile.TemporaryDirectory() as out, contextlib.ExitStack() as _stk:
        exp_counts, exp_days, exp_pair_days = {}, {}, {}
        seen, n_lines = set(), 0
        with open(os.path.join(out, "matches.jsonl"), "w", encoding="utf-8") as f:
            for i in range(N):
                rid = "R%d" % (i % (N * 9 // 10))  # ~10% duplicate keys
                t = "T%02d" % (i % 7)
                e = "Org Entry %d" % (i % 53)
                # day-of-month rides the org-entry residue (i % 53), so the
                # entries of one ticker cover different day sets: ticker-wide
                # distinct days (column 4) must then differ from per-pair
                # days, which is what makes this fixture discriminating
                # (INS-FIX-1049b).
                date = "2022%02d%02d%02d0000" % (i % 12 + 1,
                                                 (i % 53) % 28 + 1, i % 24)
                r = {"file": "20220101000000.gkg.csv", "stream": "english",
                     "gkg_record_id": rid,
                     "date": date, "source": "src%d.example.org" % (i % 11),
                     "url": "https://s.example.org/a/%s" % rid,
                     "tickers": [t], "matched_org_entries": [e],
                     "reason": "alias", "tone": "1.0", "positive": "2.0",
                     "negative": "0.5", "word_count": "400",
                     "themes": "ECON_STOCKMARKET"}
                f.write(json.dumps(r) + "\n")
                n_lines += 1
                if rid not in seen:
                    seen.add(rid)
                    exp_counts[(t, e)] = exp_counts.get((t, e), 0) + 1
                    exp_days.setdefault(t, set()).add(date[:8])
                    exp_pair_days.setdefault((t, e), set()).add(date[:8])
            f.write('{"gkg_record_id": "BROKEN", "u')  # truncated tail
        # macro channel streams too (macro-heavy fixture)
        exp_tcounts, exp_tdays = {}, {}
        mseen = set()
        with open(os.path.join(out, "macro_matches.jsonl"), "w", encoding="utf-8") as f:
            # macro-heavy: 400k lines / 360k unique keys (larger than the
            # company fixture) so a macro channel that retains every row
            # blows the RSS ceiling (INS-FIX-1049d)
            for i in range(MN):
                rid = "M%d" % (i % (MN * 9 // 10))
                th = "ECON_THEME_%d" % (i % 9)
                date = "2022%02d15000000" % (i % 12 + 1)
                r = {"file": "m.gkg.csv", "stream": "english",
                     "gkg_record_id": rid, "date": date,
                     "source": "s", "url": "https://m.example.org/%s" % rid,
                     "themes": [th], "families": ["ECON"],
                     "theme_families": {th: "ECON"}, "features": [],
                     "geo": ["EG"], "tone": "0", "positive": "0",
                     "negative": "0", "word_count": "1"}
                f.write(json.dumps(r) + "\n")
                if rid not in mseen:
                    mseen.add(rid)
                    exp_tcounts[th] = exp_tcounts.get(th, 0) + 1
                    exp_tdays.setdefault(th, set()).add(date[:8])
        # The child reports the RAW ru_maxrss plus its platform; units are
        # normalized in the parent (INS-FIX-1049f F4). resource is POSIX
        # only, so a missing module reports "unavailable" instead of
        # crashing the child.
        prog = (
            "import os, runpy, sys\n"
            "out, root = sys.argv[1], sys.argv[2]\n"
            "sys.argv = ['gdelt_gkg_filter.py', '--finalize', '--out', out]\n"
            "runpy.run_path(os.path.join(root, 'scripts',"
            " 'gdelt_gkg_filter.py'), run_name='__main__')\n"
            "try:\n"
            "    for l in open('/proc/self/status'):\n"
            "        if l.startswith('VmHWM:'):\n"
            "            print('PEAK_HWM_KB=%s' % l.split()[1], file=sys.stderr)\n"
            "except OSError:\n"
            "    pass\n"
            "try:\n"
            "    import resource\n"
            "    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
            "    print('PEAK_RSS_RAW=%d PLATFORM=%s' % (raw, sys.platform),"
            " file=sys.stderr)\n"
            "except ImportError:\n"
            "    print('PEAK_RSS_RAW=unavailable', file=sys.stderr)\n")
        child = subprocess.run([sys.executable, "-c", prog, out, ROOT],
                               capture_output=True, text=True, timeout=600)
        check("finalize child exits clean", child.returncode == 0,
              child.stderr[-500:])
        peak = 0
        hwm = 0
        rss_seen = False
        for ln in child.stderr.splitlines():
            if ln.startswith("PEAK_HWM_KB="):
                # The child's own high-water mark. ru_maxrss is inherited
                # across fork/exec on Linux, so it reads this test process's
                # peak (~275 MB from building the fixtures), not the
                # finalizer's (INS-FIX-1049g).
                hwm = int(ln.split("=")[1])
            if ln.startswith("PEAK_RSS_RAW="):
                rss_seen = True
                m = re.match(r"PEAK_RSS_RAW=(\d+) PLATFORM=(\S+)", ln)
                if m:
                    peak = _maxrss_kb(int(m.group(1)), m.group(2))
        check("finalize child reported peak RSS or marked it unavailable", rss_seen)
        if hwm:
            peak = hwm
        if peak:  # no resource module (non-POSIX): skip the ceiling check
            check("finalize peak RSS bounded on large shard",
                  0 < peak <= MAX_KB,
                  "peak=%d KB limit=%d KB" % (peak, MAX_KB))
        # correctness: dedupe, sorted order, corrupt tail skipped. --finalize
        # writes Parquet when optional pyarrow is installed, otherwise CSV.
        columns = ["gkg_record_id", "date", "stream", "source", "url",
                   "tickers", "matched_org_entries", "reason", "tone",
                   "positive", "negative", "word_count", "themes"]
        parquet_path = _pub(out, "matches.parquet")
        csv_path = _pub(out, "matches.csv")
        if os.path.exists(parquet_path):
            import pyarrow.parquet as pq
            parquet = pq.ParquetFile(parquet_path)
            _stk.callback(parquet.close)
            check("matches header", parquet.schema_arrow.names == columns)
            output_rows = (row for batch in parquet.iter_batches(batch_size=10000)
                           for row in batch.to_pylist())
            def output_key(row):
                return (row["date"], row["gkg_record_id"])
        else:
            def csv_output_rows(path):
                with open(path, newline="", encoding="utf-8") as f:
                    rd = csv.reader(f)
                    check("matches header", next(rd) == columns)
                    yield from rd
            output_rows = csv_output_rows(csv_path)
            def output_key(row):
                return (row[1], row[0])
        prev, n_out, sorted_ok = None, 0, True
        out_ids = set()
        for row in output_rows:
            k = output_key(row)
            if prev is not None and prev > k:
                sorted_ok = False
            prev, n_out = k, n_out + 1
            out_ids.add((k[1], row["url"] if isinstance(row, dict) else row[4]))
        check("sorted by (date, gkg_record_id)", sorted_ok)
        check("dedupe row count", n_out == len(seen),
              "%d != %d" % (n_out, len(seen)))
        # count + sortedness cannot see an omitted key replaced by a repeat
        # (INS-FIX-1049f F5): the exported key set must equal the expected
        exp_pairs = {(r, "https://s.example.org/a/%s" % r) for r in seen}
        check("exported (rid, url) set equals expected set", out_ids == exp_pairs,
              "missing=%d extra=%d" % (len(exp_pairs - out_ids), len(out_ids - exp_pairs)))
        # macro matches export: read and validate like the company export
        mcolumns = ["gkg_record_id", "date", "stream", "source", "url", "themes",
                    "families", "features", "geo", "geo_core", "tone", "positive",
                    "negative", "word_count"]
        mp = _pub(out, "macro_matches.parquet")
        if os.path.exists(mp):
            import pyarrow.parquet as pq
            mpf = pq.ParquetFile(mp)
            _stk.callback(mpf.close)
            check("macro matches header", mpf.schema_arrow.names == mcolumns)
            mrows = (r for b in mpf.iter_batches(batch_size=10000) for r in b.to_pylist())
            mkey = lambda r: (r["date"], r["gkg_record_id"], r["url"])
        else:
            def _mcsv(path):
                with open(path, newline="", encoding="utf-8") as mf:
                    rd = csv.reader(mf)
                    check("macro matches header", next(rd) == mcolumns)
                    yield from rd
            mrows = _mcsv(_pub(out, "macro_matches.csv"))
            mkey = lambda r: (r[1], r[0], r[4])
        mprev, mn_out, msorted, mout = None, 0, True, set()
        for r in mrows:
            k = mkey(r)
            if mprev is not None and mprev > k:
                msorted = False
            mprev, mn_out = k, mn_out + 1
            mout.add((k[1], k[2]))
        check("macro matches sorted by (date, gkg_record_id)", msorted)
        check("macro matches row count", mn_out == len(mseen),
              "%d != %d" % (mn_out, len(mseen)))
        exp_mpairs = {(r, "https://m.example.org/%s" % r) for r in mseen}
        check("macro exported (rid, url) set equals expected set", mout == exp_mpairs,
              "missing=%d extra=%d" % (len(exp_mpairs - mout), len(mout - exp_mpairs)))
        summ = list(csv.reader(open(_pub(out, "alias_hit_summary.csv"))))
        check("alias summary size", len(summ) - 1 == len(exp_counts),
              "%d != %d" % (len(summ) - 1, len(exp_counts)))
        ok = all(row[0] and exp_counts.get((row[0], row[1])) == int(row[2])
                 and len(exp_days[row[0]]) == int(row[3]) for row in summ[1:])
        check("alias summary counts and days", ok, str(summ[1:4]))
        check("alias summary keys equal expected set (no omitted or repeated row)",
              _keys_equal([(row[0], row[1]) for row in summ[1:]], set(exp_counts)),
              str(summ[1:4]))
        # the fixture must be able to tell the two semantics apart, or this
        # passes under either one by coincidence (INS-FIX-1049b)
        check("fixture distinguishes ticker-wide from per-pair days",
              all(len(exp_days[t]) > len(d) for (t, _), d in exp_pair_days.items()),
              "ticker=%s pair=%s" % (sorted(len(v) for v in exp_days.values())[:1],
                                     sorted(len(v) for v in exp_pair_days.values())[:1]))
        check("alias summary column 4 is ticker-wide, not per-pair",
              all(int(row[3]) == len(exp_days[row[0]]) for row in summ[1:])
              and any(int(row[3]) != len(exp_pair_days[(row[0], row[1])])
                      for row in summ[1:]), str(summ[1:4]))
        msumm = list(csv.reader(open(_pub(out, "macro_theme_summary.csv"))))
        mok = all(exp_tcounts.get(row[0]) == int(row[2])
                  and row[1] == "ECON"
                  and len(exp_tdays[row[0]]) == int(row[3])
                  for row in msumm[1:])
        check("macro theme summary", len(msumm) - 1 == len(exp_tcounts) and mok,
              str(msumm[1:4]))
        check("macro theme summary keys equal expected set",
              _keys_equal([row[0] for row in msumm[1:]], set(exp_tcounts)),
              str(msumm[1:4]))


def test_alias_summary_ticker_wide_days():
    """INS-FIX-1049b: alias_hit_summary.csv column 4 is the TICKER's distinct
    day count (len(days[t]) in the pre-streaming code), repeated on every
    entry row of that ticker -- not the per-(ticker, entry) count the first
    streaming rewrite wrote while keeping the old header.

    Fixture: one ticker with two entries on disjoint day pairs (ticker-wide
    4, per-pair 2) plus a single-entry ticker (1)."""
    def rec(rid, ticker, entry, date):
        return {"gkg_record_id": rid, "url": "https://u.example.org/%s" % rid,
                "date": date, "stream": "english", "source": "s",
                "tickers": [ticker], "matched_org_entries": [entry],
                "reason": "alias", "tone": "0", "positive": "0",
                "negative": "0", "word_count": "1", "themes": "T"}
    rows = [rec("A1", "AAA", "Alpha", "20240515000000"),
            rec("A2", "AAA", "Alpha", "20240516000000"),
            rec("A3", "AAA", "Beta", "20240517000000"),
            rec("A4", "AAA", "Beta", "20240518000000"),
            rec("B1", "BBB", "Gamma", "20240515000000")]
    with tempfile.TemporaryDirectory() as out:
        with open(os.path.join(out, "matches.jsonl"), "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

        class A:
            pass
        a = A()
        a.out = out
        G.run_finalize(a)
        summ = list(csv.reader(open(_pub(out, "alias_hit_summary.csv"))))
        check("ticker-wide days header", summ[0] == ["ticker", "org_entry",
                                                     "rows", "ticker_distinct_days"])
        body = {(r[0], r[1]): (int(r[2]), int(r[3])) for r in summ[1:]}
        check("ticker-wide days on every entry of a ticker",
              body.get(("AAA", "Alpha")) == (2, 4)
              and body.get(("AAA", "Beta")) == (2, 4), str(body))
        check("ticker-wide days on a single-entry ticker",
              body.get(("BBB", "Gamma")) == (1, 1), str(body))
        check("column 4 is not the per-pair day count",
              body.get(("AAA", "Alpha"), (0, 0))[1] != 2, str(body))


def test_finalize_db_scratch_cleanup():
    """INS-FIX-1049d: the scratch DB must not outlive a failed init, and a
    stale .finalize-* left by a killed run is swept at the next start."""
    import sqlite3
    with tempfile.TemporaryDirectory() as out:
        real = G.sqlite3.connect

        def boom(*a, **k):
            raise sqlite3.OperationalError("init failed")
        G.sqlite3.connect = boom
        try:
            raised = False
            try:
                G._finalize_db(out)
            except sqlite3.OperationalError:
                raised = True
        finally:
            G.sqlite3.connect = real
        check("finalize db init failure propagates", raised)
        check("finalize db init failure leaves no scratch file",
              [n for n in os.listdir(out) if n.startswith(".finalize-")] == [])
        stale = os.path.join(out, ".finalize-stale.db")
        with open(stale, "wb") as f:
            f.write(b"x")
        keep = os.path.join(out, "keep.txt")
        with open(keep, "w") as f:
            f.write("k")
        db, dbpath = G._finalize_db(out)
        db.close()
        check("stale finalize scratch swept", not os.path.exists(stale))
        check("unrelated file kept", os.path.exists(keep))
        os.unlink(dbpath)


def _fin_rows(out):
    r = {"gkg_record_id": "R1", "url": "https://u.example.org/1",
         "date": "20240515000000", "stream": "english", "source": "s",
         "tickers": ["AAA"], "matched_org_entries": ["Alpha"],
         "reason": "alias", "tone": "0", "positive": "0",
         "negative": "0", "word_count": "1", "themes": "T"}
    with open(os.path.join(out, "matches.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps(r) + "\n")


def test_finalize_lock_and_unlink_guard():
    """INS-FIX-1049e D1: a second finalizer on the same --out refuses to run
    (and does not sweep the first one's scratch db); the final scratch unlink
    tolerates the db already being gone."""
    class A:
        pass
    a = A()
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        a.out = out
        fd = G._finalize_lock(out)
        live = os.path.join(out, ".finalize-live.db")
        with open(live, "wb") as f:
            f.write(b"x")
        if G.fcntl is not None:  # no fcntl: no mutual exclusion by design
            raised = False
            try:
                G.run_finalize(a)
            except RuntimeError:
                raised = True
            check("second finalizer refused while lock held", raised)
            check("live scratch db not swept by refused finalizer", os.path.exists(live))
        os.close(fd)
        os.unlink(live)
        G.run_finalize(a)
        check("finalize runs after lock released",
              os.path.exists(_pub(out, "alias_hit_summary.csv")))
    # Windows cannot unlink an open sqlite db: probe is POSIX only
    with tempfile.TemporaryDirectory() as out:
        if os.name == "nt":
            return
        _fin_rows(out)
        a.out = out
        real = G._write_rows_into

        def steal(*args, **kw):
            res = real(*args, **kw)
            for n in os.listdir(out):  # another finalizer deleted our db
                if n.startswith(".finalize-") and n.endswith(".db"):
                    os.unlink(os.path.join(out, n))
            return res
        G._write_rows_into = steal
        try:
            err = None
            try:
                G.run_finalize(a)
            except Exception as e:  # FileNotFoundError before the fix
                err = e
        finally:
            G._write_rows_into = real
        check("finalize survives scratch db deleted underneath it", err is None, repr(err))
        check("outputs written despite stolen db",
              os.path.exists(_pub(out, "alias_hit_summary.csv")))


def _matches_name():
    """The matches file the finalizer really writes: parquet with pyarrow,
    else csv (INS-FIX-1049f F6)."""
    try:
        import pyarrow  # noqa: F401
        import pyarrow.parquet  # noqa: F401
        return "matches.parquet"
    except ImportError:
        return "matches.csv"


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def test_finalize_cleanup_survives_listdir_failure():
    """INS-FIX-1049f F3: an unreadable output dir at cleanup time must not
    skip scratch cleanup or mask the original error."""
    class A:
        pass
    a = A()
    modes = [True, False] if G.fcntl is not None else [False]  # INS-FIX-1051 F6
    for locked in modes:
        tag = "locked" if locked else "unlocked"
        saved_fcntl = G.fcntl
        try:
            if not locked:
                G.fcntl = None
            with tempfile.TemporaryDirectory() as out:
                _fin_rows(out)
                a.out = out
                real = G._write_rows_into
                real_listdir = os.listdir

                def boom_after(*args, **kw):
                    real(*args, **kw)
                    raise OSError("disk full")

                def denied(*args, **kw):
                    raise PermissionError("denied")
                G._write_rows_into = boom_after
                os.listdir = denied
                err = None
                try:
                    try:
                        with contextlib.redirect_stderr(io.StringIO()):
                            G.run_finalize(a)
                    except BaseException as e:
                        err = e
                finally:
                    G._write_rows_into = real
                    os.listdir = real_listdir
                # the core reports a raising builder as a failed publish
                # (PublishError carrying the builder's own error), and the
                # listdir failure never masks it
                check("original error not masked by listdir failure " + tag,
                      err is not None and not isinstance(err, PermissionError)
                      and "disk full" in str(err), repr(err))
                left = [n for n in os.listdir(out) if n.startswith(".finalize-")
                        and n != ".finalize.lock"]
                check("scratch db and stage removed despite listdir failure " + tag,
                      left == [], str(left))
        finally:
            G.fcntl = saved_fcntl


def test_row_group_cap():
    """INS-FIX-1049f F1: row groups are capped so retained parquet metadata
    does not grow with shard size."""
    check("small shard uses the minimum group size",
          G._row_group_rows(0) == G.MIN_GROUP_ROWS
          and G._row_group_rows(50000) == G.MIN_GROUP_ROWS)
    check("group size grows to hold group count at the cap",
          30_000_000 // G._row_group_rows(30_000_000) <= G.MAX_ROW_GROUPS)
    check("group size never exceeds the batch ceiling",
          G._row_group_rows(10**12) == G.MAX_GROUP_ROWS)
    # INS-FIX-1049g: a small group keeps the finalizer's own peak RSS under
    # the 250 MB cap (228.7 MB measured at 2000 rows, 264.6 MB at 10000),
    # and F1 still holds: 2000-row groups need <= MAX_ROW_GROUPS groups for
    # up to MAX_ROW_GROUPS * MIN_GROUP_ROWS (4M) rows.
    check("min row-group size pinned at 2000 rows (peak RSS cap)",
          G.MIN_GROUP_ROWS == 2000, "MIN_GROUP_ROWS=%r" % G.MIN_GROUP_ROWS)
    check("test-volume shards stay far under the group cap at that size",
          -(-400_000 // G._row_group_rows(400_000)) <= G.MAX_ROW_GROUPS
          and -(-4_000_000 // G._row_group_rows(4_000_000)) <= G.MAX_ROW_GROUPS)
    if _matches_name() != "matches.parquet":
        return
    import pyarrow.parquet as pq
    saved = (G.MIN_GROUP_ROWS, G.MAX_GROUP_ROWS, G.MAX_ROW_GROUPS)
    G.MIN_GROUP_ROWS, G.MAX_GROUP_ROWS, G.MAX_ROW_GROUPS = 1, 100, 3
    try:
        class A:
            pass
        a = A()
        with tempfile.TemporaryDirectory() as out:
            with open(os.path.join(out, "matches.jsonl"), "w") as f:
                for i in range(10):
                    f.write(json.dumps({
                        "gkg_record_id": "R%d" % i, "url": "u%d" % i,
                        "date": "20240515000000", "stream": "english",
                        "source": "s", "tickers": ["AAA"],
                        "matched_org_entries": ["Alpha"], "reason": "alias",
                        "tone": "0", "positive": "0", "negative": "0",
                        "word_count": "1", "themes": "T"}) + "\n")
            a.out = out
            G.run_finalize(a)
            pf = pq.ParquetFile(_pub(out, "matches.parquet"))
            try:
                check("parquet row groups within the cap",
                      pf.metadata.num_rows == 10 and pf.num_row_groups <= 3,
                      "groups=%d" % pf.num_row_groups)
            finally:
                pf.close()
    finally:
        G.MIN_GROUP_ROWS, G.MAX_GROUP_ROWS, G.MAX_ROW_GROUPS = saved


def _keys_equal(keys, expected):
    """Summary keys must be exactly the expected set, each once: an omitted
    valid row replaced by a repeated one has the right count but fails here
    (INS-FIX-1051 F5)."""
    return len(keys) == len(set(keys)) and set(keys) == set(expected)


def _try_symlink(src, dst):
    """os.symlink, or False where the platform denies it (INS-FIX-1051 F6)."""
    try:
        os.symlink(src, dst)
        return True
    except (OSError, NotImplementedError, AttributeError):
        return False


def test_summary_key_helper_catches_replaced_row():
    check("key helper accepts exact set", _keys_equal(["a", "b"], {"a", "b"}))
    check("key helper rejects omitted row replaced by repeat",
          not _keys_equal(["a", "a"], {"a", "b"}))
    check("key helper rejects extra key", not _keys_equal(["a", "b", "c"], {"a", "b"}))


def test_finalize_without_fcntl_does_not_sweep_peers():
    """INS-FIX-1049f A2: with no advisory lock, warn, skip the scratch/stage
    sweep and never delete a live peer's DB or stage file."""
    class A:
        pass
    a = A()
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        a.out = out
        live_db = os.path.join(out, ".finalize-peer.db")
        with open(live_db, "wb") as f:
            f.write(b"x")
        saved = G.fcntl
        G.fcntl = None
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                G.run_finalize(a)
        finally:
            G.fcntl = saved
        check("no-fcntl finalize warns", "no mutual exclusion" in err.getvalue())
        check("peer scratch db survives no-fcntl finalize", os.path.exists(live_db))
        check("no-fcntl finalize still publishes",
              os.path.isfile(_pub(out, "alias_hit_summary.csv")))
        # a peer's leftover staging file is neither opened nor swept: this
        # build publishes whole generations, so nothing stages beside a report
        peer_stage = os.path.join(out, ".finalize-stage-alias_hit_summary.csv")
        with open(peer_stage, "w") as f:
            f.write("PEER")
        G.fcntl = None
        try:
            raised = None
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                try:
                    G.run_finalize(a)
                except BaseException as e:  # noqa: BLE001
                    raised = e
        finally:
            G.fcntl = saved
        check("unlocked finalizer publishes beside a peer staging file",
              raised is None, repr(raised))
        check("peer staging file left intact", open(peer_stage).read() == "PEER")


def _two_reports(out, mode):
    paths = [os.path.join(out, _matches_name()), _pub(out, "alias_hit_summary.csv")]
    for p in paths:
        with open(p, "w") as f:
            f.write("OLD")
        os.chmod(p, mode)
    return paths


def _stage_pairs(out, paths, text="NEW"):
    pairs = []
    for p in paths:
        st = os.path.join(out, ".finalize-stage-" + os.path.basename(p))
        with open(st, "w") as f:
            f.write(text)
        pairs.append((st, os.path.basename(p)))
    return pairs


def _sigkill_mid_switch(nolink):
    """INS-FIX-1051 A1: backups are marked retained at creation, so a SIGKILL
    mid-switch leaves a recoverable pair that no later run deletes or
    overwrites."""
    import signal
    import subprocess
    if os.name == "nt":
        return
    with tempfile.TemporaryDirectory() as out:
        paths = _two_reports(out, 0o644)
        _stage_pairs(out, paths)
        code = (
            "import importlib.util, os, signal, sys\n"
            "spec = importlib.util.spec_from_file_location('g', %r)\n"
            "G = importlib.util.module_from_spec(spec); spec.loader.exec_module(G)\n"
            "out = %r\n"
            "pairs = [(os.path.join(out, '.finalize-stage-' + n), n) for n in %r]\n"
            "real = os.replace; n = [0]\n"
            + ("def nolink(*a, **k): raise OSError('no hard links')\n"
               "os.link = nolink\n" if nolink else "") +
            "def kill(a, b, *x, **k):\n"
            "    if '.finalize-stage-' in os.path.basename(str(a)):\n"
            "        n[0] += 1\n"
            "        if n[0] == 2: os.kill(os.getpid(), signal.SIGKILL)\n"
            "    return real(a, b, *x, **k)\n"
            "os.replace = kill\n"
            "G._publish_staged(out, pairs)\n"
        ) % (os.path.join(ROOT, "scripts", "gdelt_gkg_filter.py"), out,
             [os.path.basename(p) for p in paths])
        r = subprocess.run([sys.executable, "-c", code])
        check("child was SIGKILLed", r.returncode == -signal.SIGKILL, str(r.returncode))
        baks = [os.path.join(out, ".finalize-bak-" + os.path.basename(p)) for p in paths]
        check("backups exist after SIGKILL", all(os.path.exists(b) for b in baks))
        check("backups marked retained after SIGKILL",
              all(os.path.lexists(b + G._RETAINED_SUFFIX) for b in baks))
        G._RETAINED_BACKUPS.clear()
        pairs = _stage_pairs(out, paths, "NEWER")
        try:
            G._publish_staged(out, pairs)
            refused = False
        except RuntimeError:
            refused = True
        check("later publish refuses over the marked backups", refused)
        check("backups intact after later publish",
              all(_read(b) == b"OLD" for b in baks))


def _interrupt_during_rollback(nolink):
    """INS-FIX-1051 F5: the summary rename fails after matches switched, and
    a KeyboardInterrupt lands during the restore of matches. The interrupt
    bypasses the OSError handlers, so every switched backup must be kept and
    named, never deleted by the cleanup pass."""
    with tempfile.TemporaryDirectory() as out:
        olds = {"m.csv": b"OLD-M", "s.csv": b"OLD-S"}
        pairs = []
        for n, c in olds.items():
            with open(os.path.join(out, n), "wb") as f:
                f.write(c)
            st = os.path.join(out, ".finalize-stage-" + n)
            with open(st, "wb") as f:
                f.write(b"NEW")
            pairs.append((st, n))
        real = os.replace

        def flaky(src, dst, *x, **k):
            if os.path.basename(src) == ".finalize-stage-s.csv":
                raise OSError("replace failed")  # summary rename fails
            if os.path.basename(src) == ".finalize-bak-m.csv":
                raise KeyboardInterrupt()  # interrupt during the restore
            return real(src, dst, *x, **k)
        os.replace = flaky
        real_link = os.link

        def nolink_fn(*a, **k):
            raise OSError("no hard links")
        if nolink:
            os.link = nolink_fn
        msg = None
        try:
            try:
                G._publish_staged(out, pairs)
            except RuntimeError as e:
                msg = str(e)
        finally:
            os.replace = real
            os.link = real_link
        bak_m = os.path.join(out, ".finalize-bak-m.csv")
        bak_s = os.path.join(out, ".finalize-bak-s.csv")
        check("interrupted rollback raises and names the kept backup",
              msg is not None and bak_m in msg, str(msg))
        check("backup kept after interrupt during restore",
              os.path.exists(bak_m) and _read(bak_m) == b"OLD-M")
        check("kept backup is marked retained",
              os.path.lexists(bak_m + G._RETAINED_SUFFIX))
        check("later unrestored backup also kept",
              os.path.exists(bak_s) and _read(bak_s) == b"OLD-S")
        G._RETAINED_BACKUPS.clear()


def _pair_dir(out):
    olds = {"m.csv": b"OLD-M", "s.csv": b"OLD-S"}
    pairs = []
    for n, c in olds.items():
        with open(os.path.join(out, n), "wb") as f:
            f.write(c)
        st = os.path.join(out, ".finalize-stage-" + n)
        with open(st, "wb") as f:
            f.write(b"NEW")
        pairs.append((st, n))
    return pairs


def _publish_msg(out, pairs):
    try:
        G._publish_staged(out, pairs)
        return ""
    except RuntimeError as e:
        return str(e)


def _pair_dir_stage(out):
    pairs = []
    for n in ("m.csv", "s.csv"):
        st = os.path.join(out, ".finalize-stage-" + n)
        with open(st, "wb") as f:
            f.write(b"NEWER")
        pairs.append((st, n))
    return pairs


def test_finalize_lock_opens_read_only_for_second_operator():
    """INS-FIX-1049m B: a lock file the second operator cannot write (0444
    stands in for a different uid; root-less CI cannot switch uids) must still
    be lockable, and still exclude while held."""
    if G.fcntl is None or os.name == "nt":
        return
    with tempfile.TemporaryDirectory() as out:
        lock = os.path.join(out, ".finalize.lock")
        with open(lock, "w"):
            pass
        os.chmod(lock, 0o444)
        fd = G._finalize_lock(out)
        refused = False
        try:
            G._finalize_lock(out)
        except RuntimeError:
            refused = True
        check("read-only lock file is lockable and still excludes", refused)
        os.close(fd)
        fd = G._finalize_lock(out)  # proceeds once the first releases
        os.close(fd)
    with tempfile.TemporaryDirectory() as out:
        fd = G._finalize_lock(out)
        os.close(fd)
        check("lock file created when missing",
              os.path.exists(os.path.join(out, ".finalize.lock")))


def test_help_text_memory_claim():
    """INS-FIX-1051 F1: the finalize help must not claim tens of MB."""
    check("finalize help does not claim 'tens of MB'", "tens of MB" not in (G.__doc__ or ""))


def test_geo_evidence_version_regenerates():
    """A geo-evidence upgrade alone invalidates the macro checkpoint: the
    resumed run reprocesses completed archives and the corrected replay
    replaces the stale rows at finalize (ARCH-1045-2)."""
    blob = gkg_line(rec="G9", orgs="Nope,1", source="example.com",
                    url="https://example.com/g9", themes="ECON_INFLATION",
                    locs="2#Cairo#EG#EG#31.25#30.05#EG")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("20240515000000.gkg.csv", blob)
    payload = buf.getvalue()
    name = "20240515000000.gkg.csv.zip"
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "state"), os.path.join(d, "out")
        a = _args(st, out)
        a.master = _empty_master(d)
        a.themes = THEMES_CSV
        with contextlib.redirect_stdout(io.StringIO()):
            G.run_fetch(a)  # fresh bind of both channels, nothing to fetch
        mcfg_path = os.path.join(st, "macro_config.json")
        mcfg = json.load(open(mcfg_path))
        check("macro checkpoint carries a geo evidence version",
              mcfg.get("geo_evidence_version") == G.GEO_EVIDENCE_VERSION,
              str(mcfg))
        # roll the checkpoint back to a pre-upgrade identity and pretend the
        # archive completed before geo_core existed
        del mcfg["geo_evidence_version"]
        json.dump(mcfg, open(mcfg_path, "w"))
        legacy = {"gkg_record_id": "G9", "url": "https://example.com/g9",
                  "date": "20240515000000", "stream": "english",
                  "source": "example.com", "themes": ["ECON_INFLATION"],
                  "families": ["monetary_fx"], "features": [], "geo": [],
                  "tone": "0", "positive": "0", "negative": "0",
                  "word_count": "1", "theme_families": {}}
        with open(os.path.join(out, "macro_matches.jsonl"), "w") as f:
            f.write(json.dumps(legacy) + "\n")
        open(os.path.join(st, "done.txt"), "w").write(name + "\n")
        open(os.path.join(st, "macro_done.txt"), "w").write(name + "\n")
        master = os.path.join(d, "master2.txt")
        with open(master, "w") as f:
            f.write("%d md5 https://data.gdeltproject.org/gdeltv2/%s\n"
                    % (len(payload), name))
        old_fetch = G.fetch
        G.fetch = lambda url, timeout=90: payload
        try:
            a = _args(st, out)
            a.master, a.themes = master, THEMES_CSV
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_fetch(a)
        finally:
            G.fetch = old_fetch
        check("geo evidence upgrade resumes instead of refusing",
              json.load(open(mcfg_path)).get("geo_evidence_version")
              == G.GEO_EVIDENCE_VERSION)
        mlines = open(os.path.join(out, "macro_matches.jsonl")).read().splitlines()
        check("completed archive reprocessed after geo evidence upgrade",
              len(mlines) == 2, str(len(mlines)))

        class A:
            pass
        fa = A()
        fa.out = out
        with contextlib.redirect_stdout(io.StringIO()):
            G.run_finalize(fa)
        p = _pub(out, "macro_matches.csv")
        if os.path.exists(p):
            rows = list(csv.DictReader(open(p)))
        else:
            import pyarrow.parquet as pq
            rows = pq.read_table(_pub(out, "macro_matches.parquet")).to_pylist()
        check("corrected replay replaces the stale copy on finalize",
              len(rows) == 1 and rows[0]["geo_core"] == "1", str(rows))


def test_legacy_geo_core_replay():
    """Legacy macro row without geo_core + corrected replay of the same record."""
    base = {"gkg_record_id": "G1", "url": "u1", "date": "20240515000000",
            "stream": "english", "source": "s", "themes": [], "families": [],
            "features": [], "geo": [], "tone": "0", "positive": "0",
            "negative": "0", "word_count": "1", "theme_families": {}}
    legacy = dict(base)
    fixed = dict(base, geo_core=1)

    def export(lines):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "macro_matches.jsonl"), "w") as f:
                for r in lines:
                    f.write(json.dumps(r) + "\n")
            open(os.path.join(d, "matches.jsonl"), "w").close()

            class A:
                pass
            a = A()
            a.out = d
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_finalize(a)
            p = _pub(d, "macro_matches.csv")
            if os.path.exists(p):
                return list(csv.DictReader(open(p)))
            import pyarrow.parquet as pq
            return pq.read_table(_pub(d, "macro_matches.parquet")).to_pylist()
    rows = export([legacy, fixed])
    check("legacy+corrected replay exports corrected geo_core",
          len(rows) == 1 and rows[0]["geo_core"] == "1", str(rows))
    rows = export([legacy])
    # F-1045f-5: != "0" would accept a fabricated "1"; the legacy-only row
    # must export a blank flag (the replay cases below still require "1")
    check("legacy row alone exports a blank geo_core flag",
          len(rows) == 1 and rows[0]["geo_core"] == "", str(rows))
    rows = export([fixed, legacy])
    check("corrected first copy kept over later stale copy",
          len(rows) == 1 and rows[0]["geo_core"] == "1", str(rows))


def test_replay_replaces_prior_macro_rows():
    """1045 review F2: replay of an archive replaces its prior macro rows, so
    a row that no longer qualifies is gone after finalize."""
    name = "20240515000000.gkg.csv.zip"
    blob = gkg_line(rec="K1", orgs="Nope,1", source="example.com",
                    url="https://example.com/k1", themes="ECON_INFLATION",
                    locs="2#Cairo#EG#EG#31.25#30.05#EG")
    # the replayed archive no longer qualifies (no location)
    blob2 = gkg_line(rec="K2", orgs="Nope,1", source="example.com",
                     url="https://example.com/k2", themes="ECON_INFLATION",
                     locs="")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("20240515000000.gkg.csv", blob2)
    payload = buf.getvalue()
    stale = {"file": name, "gkg_record_id": "K1", "url": "https://example.com/k1",
             "date": "20240515000000", "stream": "english", "source": "example.com",
             "themes": ["ECON_INFLATION"], "families": ["monetary_fx"],
             "features": [], "geo": ["Cairo"], "geo_core": 1, "tone": "0",
             "theme_families": {"ECON_INFLATION": "monetary_fx"},
             "positive": "0", "negative": "0", "word_count": "1"}
    other = dict(stale, file="20240516000000.gkg.csv.zip", gkg_record_id="K3",
                 url="https://example.com/k3")
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "state"), os.path.join(d, "out")
        a = _args(st, out)
        a.master = _empty_master(d)
        a.themes = THEMES_CSV
        with contextlib.redirect_stdout(io.StringIO()):
            G.run_fetch(a)
        mcfg_path = os.path.join(st, "macro_config.json")
        mcfg = json.load(open(mcfg_path))
        del mcfg["geo_evidence_version"]
        json.dump(mcfg, open(mcfg_path, "w"))
        with open(os.path.join(out, "macro_matches.jsonl"), "w") as f:
            f.write(json.dumps(stale) + "\n" + json.dumps(other) + "\n")
        open(os.path.join(st, "done.txt"), "w").write(name + "\n")
        open(os.path.join(st, "macro_done.txt"), "w").write(name + "\n")
        master = os.path.join(d, "master2.txt")
        with open(master, "w") as f:
            f.write("%d md5 https://data.gdeltproject.org/gdeltv2/%s\n"
                    % (len(payload), name))
        old_fetch = G.fetch
        G.fetch = lambda url, timeout=90: payload
        try:
            a = _args(st, out)
            a.master, a.themes = master, THEMES_CSV
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_fetch(a)
        finally:
            G.fetch = old_fetch
        ids = [json.loads(l)["gkg_record_id"] for l in
               open(os.path.join(out, "macro_matches.jsonl")).read().splitlines()]
        check("F2 replay removes the stale row of the replayed archive",
              "K1" not in ids, str(ids))
        check("F2 replay keeps rows of other archives", ids == ["K3"], str(ids))
        fa = type("A", (), {})()
        fa.out = out
        with contextlib.redirect_stdout(io.StringIO()):
            G.run_finalize(fa)
        p = _pub(out, "macro_matches.csv")
        if os.path.exists(p):
            rows = list(csv.DictReader(open(p)))
        else:
            import pyarrow.parquet as pq
            rows = pq.read_table(_pub(out, "macro_matches.parquet")).to_pylist()
        check("F2 finalize does not export the stale row",
              [r["gkg_record_id"] for r in rows] == ["K3"], str(rows))




# ------------------------------------------------- published generations
def _pub(out, name):
    """A published report: <out>/published is a symlink to the live generation."""
    return os.path.join(out, "published", name)


def _gen_dirs(out):
    return sorted(n for n in os.listdir(out) if ".gen-" in n)


def _fin_one(out):
    class A:
        pass
    a = A()
    a.out = out
    with contextlib.redirect_stdout(io.StringIO()):
        G.run_finalize(a)


def test_generation_publish_shape():
    """The published set is ONE directory generation switched by one symlink
    replace, and a restart builds a NEW generation (the old one is kept for
    readers that already resolved it; pruning stays a manual step)."""
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        _fin_one(out)
        link = os.path.join(out, "published")
        check("published is a symlink", os.path.islink(link))
        live = G.PC.resolve_dir(link)
        check("the live generation holds the whole set",
              sorted(os.listdir(live)) == sorted(["matches" + G._rows_ext(),
                                                  "alias_hit_summary.csv"]),
              str(sorted(os.listdir(live))))
        check("the summary is readable through the link",
              len(list(csv.reader(open(_pub(out, "alias_hit_summary.csv"))))) == 2)
        first = live
        _fin_one(out)
        second = G.PC.resolve_dir(link)
        check("a restart switches to a new generation", second != first)
        check("the generation a reader may hold is not deleted", os.path.isdir(first))
        check("two generations on disk after two finalizes",
              len(_gen_dirs(out)) == 2, str(_gen_dirs(out)))


def test_restart_covers_every_matches_format():
    """The generation validator checks the WHOLE published set, so a restart
    cannot key on one matches format: the set is accepted when it holds the
    format this environment writes, and refused when a published name is
    missing (parquet or csv alike)."""
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        _fin_one(out)
        _fin_one(out)  # restart on the live generation
        live = G.PC.resolve_dir(os.path.join(out, "published"))
        check("a restart publishes the format this environment writes",
              os.path.isfile(os.path.join(live, "matches" + G._rows_ext())))
    for ext in (".parquet", ".csv"):
        names = ["matches" + ext, "alias_hit_summary.csv"]
        with tempfile.TemporaryDirectory() as gen:
            if ext == ".parquet":
                with open(os.path.join(gen, "matches.parquet"), "wb") as f:
                    f.write(b"PAR1" + b"\0" * 8)
            else:
                with open(os.path.join(gen, "matches.csv"), "w") as f:
                    f.write("gkg_record_id,date\nR1,20240515000000\n")
            with open(os.path.join(gen, "alias_hit_summary.csv"), "w") as f:
                f.write("ticker,org_entry,rows,ticker_distinct_days\n")
            check("the validator accepts a complete %s set" % ext,
                  G._generation_validator(names)(gen) is True)
            for missing in names:
                os.unlink(os.path.join(gen, missing))
                raised = False
                try:
                    G._generation_validator(names)(gen)
                except RuntimeError:
                    raised = True
                check("the validator refuses a %s set missing %s" % (ext, missing), raised)
                if missing.endswith(".parquet"):
                    with open(os.path.join(gen, missing), "wb") as f:
                        f.write(b"PAR1" + b"\0" * 8)
                else:
                    with open(os.path.join(gen, missing), "w") as f:
                        f.write("ticker,org_entry,rows,ticker_distinct_days\n")


def test_legacy_pair_state_is_ignored_and_never_deleted():
    """The pre-migration pair state (recovery backups, .switched/.retained
    markers, a .copying temp) is neither read nor cleared nor deleted by the
    migrated finalize: there is no restart check left to get the
    remove-or-restore decision wrong, and a backup that may be the only copy
    of a report stays exactly where it is."""
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        m = "matches" + G._rows_ext()
        legacy = [".finalize-bak-" + m,
                  ".finalize-bak-" + m + ".switched",
                  ".finalize-bak-" + m + ".retained",
                  ".finalize-bak-" + m + ".copying",
                  ".finalize-bak-alias_hit_summary.csv",
                  ".finalize-bak-alias_hit_summary.csv.switched"]
        for n in legacy:
            with open(os.path.join(out, n), "w") as f:
                f.write("OLD")
        _fin_one(out)
        check("the finalize publishes over legacy pair state",
              os.path.islink(os.path.join(out, "published")))
        check("legacy backups and markers are left untouched",
              all(os.path.exists(os.path.join(out, n)) for n in legacy),
              str([n for n in legacy if not os.path.exists(os.path.join(out, n))]))
        check("no backup/marker machinery is left in the module",
              not any(hasattr(G, n) for n in (
                  "_publish_staged", "_write_marker", "_mark_retained",
                  "_preserve_access", "_open_stage", "_copy_private",
                  "_SWITCHED_SUFFIX", "_RETAINED_SUFFIX", "_COPYING_SUFFIX")))


def test_switch_is_one_replace_with_nothing_to_recover():
    """The commit point is ONE symlink replace, so there is no window in which
    a rename has landed but its marker has not: a crash after the switch leaves
    the new generation live and complete, a crash before it leaves the old one
    live and no partial generation behind."""
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        _fin_one(out)
        link = os.path.join(out, "published")
        old = G.PC.resolve_dir(link)
        hook = G.PC._hook
        try:
            def after(name):
                if name == "fsync_dir":  # the switch has already landed
                    raise KeyboardInterrupt("kill after the switch")
            G.PC._hook = after
            raised = False
            try:
                _fin_one(out)
            except KeyboardInterrupt:
                raised = True
            finally:
                G.PC._hook = hook
            check("a crash right after the switch surfaces", raised)
            now = G.PC.resolve_dir(link)
            check("the generation that switched is live", now != old)
            check("the live generation is complete",
                  sorted(os.listdir(now)) == sorted(os.listdir(old)), str(os.listdir(now)))
            check("the previous generation is intact",
                  sorted(os.listdir(old)) == sorted(os.listdir(now)))

            def before(name):
                if name == "replace":  # the switch has not happened yet
                    raise KeyboardInterrupt("kill before the switch")
            G.PC._hook = before
            raised = False
            try:
                _fin_one(out)
            except KeyboardInterrupt:
                raised = True
            finally:
                G.PC._hook = hook
            check("a crash before the switch surfaces", raised)
            check("a crash before the switch keeps the same generation live",
                  G.PC.resolve_dir(link) == now)
            check("an unfinished generation is removed, not left inert",
                  len(_gen_dirs(out)) == 2, str(_gen_dirs(out)))
        finally:
            G.PC._hook = hook


def test_failed_build_keeps_the_old_generation():
    """A build that fails mid-way publishes nothing: the old generation stays
    live and the unfinished generation directory is removed."""
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        _fin_one(out)
        link = os.path.join(out, "published")
        old = G.PC.resolve_dir(link)
        real = G._write_rows_into

        def boom(*a, **k):
            raise OSError("disk full")
        G._write_rows_into = boom
        try:
            raised = None
            try:
                _fin_one(out)
            except BaseException as e:  # noqa: BLE001
                raised = e
        finally:
            G._write_rows_into = real
        check("a failed build surfaces as a failed publish",
              raised is not None and "disk full" in str(raised), repr(raised))
        check("the old generation is still live", G.PC.resolve_dir(link) == old)
        check("no partial generation is left behind",
              len(_gen_dirs(out)) == 1, str(_gen_dirs(out)))


def test_published_mode_never_widened():
    """A republished report keeps the mode it had, and nothing copies file
    metadata wholesale: shutil.copystat is never called (copystat is how a
    report picks up another file's group and mode in one step, which is how a
    report becomes readable by a group it was never readable by). The mode
    check needs POSIX bits and is skipped where the platform has none."""
    if os.name == "nt":
        check("published mode check skipped: no POSIX mode bits here", True)
        return
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        _fin_one(out)
        live = G.PC.resolve_dir(os.path.join(out, "published"))
        for n in os.listdir(live):
            os.chmod(os.path.join(live, n), 0o640)
        real = shutil.copystat
        calls = []

        def spy(*a, **k):
            calls.append(a)
            return real(*a, **k)
        shutil.copystat = spy
        try:
            _fin_one(out)
        finally:
            shutil.copystat = real
        new = G.PC.resolve_dir(os.path.join(out, "published"))
        modes = {n: oct(os.stat(os.path.join(new, n)).st_mode & 0o777)
                 for n in os.listdir(new)}
        check("a restricted report stays restricted after a republish",
              all(m == oct(0o640) for m in modes.values()), str(modes))
        check("no file metadata is copied wholesale (copystat never called)", calls == [])


def test_no_acl_path_in_the_finalize():
    """The migrated finalize never reads or writes an access ACL: the core does
    not copy one, so an ACL error can neither be swallowed nor widen access.
    Every xattr call raises here and the publish still completes."""
    if not (hasattr(os, "getxattr") and hasattr(os, "setxattr")):
        check("no ACL path: this platform has no xattrs to deny", True)
        return
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        real_get, real_set = os.getxattr, os.setxattr

        def denied(*a, **k):
            raise OSError("xattr denied")
        os.getxattr, os.setxattr = denied, denied
        try:
            _fin_one(out)
        finally:
            os.getxattr, os.setxattr = real_get, real_set
        check("the finalize publishes with every xattr call denied",
              os.path.islink(os.path.join(out, "published")))


def main():
    for fn in (test_alias_summary_ticker_wide_days, test_crash_recovery_tail, test_alias_table_loads, test_match_orgs_real,
               test_match_orgs_blocks_and_noise, test_pilot_six_fixes,
               test_process_blob, test_macro_filter, test_list_files_and_range,
               test_fetch_guards, test_config_binding,
               test_config_atomic_and_restart, test_restart_and_finalize,
               test_finalize_bounded_memory,
               test_finalize_db_scratch_cleanup,
               test_generation_publish_shape,
               test_restart_covers_every_matches_format,
               test_legacy_pair_state_is_ignored_and_never_deleted,
               test_switch_is_one_replace_with_nothing_to_recover,
               test_failed_build_keeps_the_old_generation,
               test_published_mode_never_widened,
               test_no_acl_path_in_the_finalize,

               test_finalize_lock_and_unlink_guard,
               test_maxrss_units_normalized,
               test_finalize_cleanup_survives_listdir_failure,
               test_row_group_cap,
               test_finalize_without_fcntl_does_not_sweep_peers,
               test_help_text_memory_claim,
               test_summary_key_helper_catches_replaced_row,
               test_finalize_lock_opens_read_only_for_second_operator,
               test_geo_evidence_version_regenerates,
               test_legacy_geo_core_replay,
               test_replay_replaces_prior_macro_rows):
        fn()
    print("test_gdelt_gkg_filter: %d passed, %d failed"
          % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
