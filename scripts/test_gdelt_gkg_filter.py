#!/usr/bin/env python3
"""Tests for scripts/gdelt_gkg_filter.py (INS-DATA-002 item 2, G3 pilot).
Standalone, stdlib only, synthetic 27-column GKG rows, no network."""
import contextlib
import csv
import io
import importlib.util
import inspect
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import tracemalloc
import zipfile
import urllib.error
import urllib.request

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


def test_959ay_f1_docstring_rebind():
    doc = " ".join(G.__doc__.split())
    check("959ay F1: the rebind instructions name a fresh --state and --out together and macro_config.json",
          "FRESH --state directory when both channels" in doc and "macro_config.json" in doc and "--state and --out together" in doc, doc[:200])
    check("959ay F1: the separate company-only in-place rebuild procedure is kept",
          "rebuilding only the company channel in place" in doc and "also delete matches.jsonl to reuse the out dir" in doc)


def test_959ay_f2_stream_label():
    base = "https://data.gdeltproject.org/gdeltv2/"
    with tempfile.TemporaryDirectory() as d:
        m = os.path.join(d, "m.txt")
        with open(m, "w") as f:
            f.write("1 m %s20240515090000.translation.gkg.csv.zip\n1 m %s20240515091500.gkg.csv.zip\n" % (base, base))
        sk = []
        files = G.list_files([(m, "english")], "20240501000000", "20240531235959", sk)
        check("959ay F2: a translation archive passed as the english master is skipped, never filed as english",
              files == [(base + "20240515091500.gkg.csv.zip", "english")] and sk == ["20240515090000.translation.gkg.csv.zip"], str((files, sk)))
        sk = []
        files = G.list_files([(m, "translation")], "20240501000000", "20240531235959", sk)
        check("959ay F2: as the translation master, only the translation archive is kept and the english one skipped",
              files == [(base + "20240515090000.translation.gkg.csv.zip", "translation")] and sk == ["20240515091500.gkg.csv.zip"], str((files, sk)))


def test_959t_filter_f1_f2():
    """959t F1: a malformed URL sharing a basename with a valid entry in the
    other stream is skipped, the valid entry is kept. F2: non-string file
    identities never raise and are kept; string orphans are dropped."""
    good = "https://data.gdeltproject.org/gdeltv2/20240515090000.gkg.csv.zip"
    bad = "http://[bad/20240515090000.gkg.csv.zip"
    with tempfile.TemporaryDirectory() as d:
        en, tr = os.path.join(d, "en.txt"), os.path.join(d, "tr.txt")
        open(en, "w").write("1 m " + good + "\n")
        open(tr, "w").write("1 m " + bad + "\n")
        sk = []
        files = G.list_files([(en, "english"), (tr, "english")],
                             "20240501000000", "20240531235959", sk)
        check("959t F1: valid entry kept, malformed skipped",
              files == [(good, "english")] and sk == ["20240515090000.gkg.csv.zip"], str(files) + str(sk))
        # 959ay F2: the same plain basename listed under the translation stream contradicts its stream: it is
        # skipped (counted), the english entry is kept, nothing is refused (the old cross-stream refusal is
        # unreachable once every entry's basename fixes its stream)
        open(tr, "w").write("1 m " + good + "\n")
        sk2 = []
        f2 = G.list_files([(en, "english"), (tr, "translation")],
                          "20240501000000", "20240531235959", sk2)
        check("959t F1: a plain basename under the translation stream is skipped, the english entry kept",
              f2 == [(good, "english")] and sk2 == ["20240515090000.gkg.csv.zip"], str((f2, sk2)))
        p = os.path.join(d, "m.jsonl")
        rows = [{"file": "a"}, {"file": []}, {"file": {"x": 1}}, {"file": "gone"}, {"file": 5}]
        open(p, "w").write("".join(json.dumps(r) + "\n" for r in rows))
        n = G.reconcile_orphan_rows(p, {"a"})
        kept = [json.loads(l) for l in open(p)]
        check("959t F2: non-string kept, only string orphan dropped, no TypeError",
              n == 1 and kept == [r for r in rows if r["file"] != "gone"], str(n) + str(kept))


def test_959u_f1_host_scheme_before_registration():
    """959u F1: fetch()'s host and scheme checks run before the basename is
    registered, so a rejected entry never aborts the run against a valid
    entry sharing its basename, and it counts as skipped."""
    base = "20240515090000.gkg.csv.zip"
    good = "https://data.gdeltproject.org/gdeltv2/" + base
    cases = {
        "foreign host": "https://evil.example.org/gdeltv2/" + base,
        "ftp scheme": "ftp://data.gdeltproject.org/gdeltv2/" + base,
        "no host": "/gdeltv2/" + base,
    }
    with tempfile.TemporaryDirectory() as d:
        en, tr = os.path.join(d, "en.txt"), os.path.join(d, "tr.txt")
        for name, bad in cases.items():
            for order in ("valid first", "valid second"):
                a, b = (good, bad) if order == "valid first" else (bad, good)
                open(en, "w").write("1 m " + a + "\n")
                open(tr, "w").write("1 m " + b + "\n")
                sk = []
                try:
                    files = G.list_files([(en, "english"), (tr, "english")],
                                         "20240501000000", "20240531235959", sk)
                except SystemExit as e:
                    check("959u F1: %s, %s: no abort" % (name, order), False, str(e))
                    continue
                stream = "english"
                check("959u F1: %s, %s: valid kept, rejected skipped" % (name, order),
                      files == [(good, stream)] and sk == [base], str(files) + str(sk))
        # skipped=None must not crash on a rejected entry
        open(en, "w").write("1 m " + cases["foreign host"] + "\n")
        open(tr, "w").write("")
        check("959u F1: skipped=None tolerated",
              G.list_files([(en, "english")], "20240501000000", "20240531235959") == [])
        # http on the allowed host is still upgraded and deduped
        open(en, "w").write("1 m http://data.gdeltproject.org/gdeltv2/" + base + "\n1 m " + good + "\n")
        files = G.list_files([(en, "english")], "20240501000000", "20240531235959", [])
        check("959u F1: allowed-host http and https dedup to one entry", len(files) == 1, str(files))
        # 959ay F2: a usable URL for the same plain basename under the translation stream is skipped, not refused
        open(en, "w").write("1 m " + good + "\n")
        open(tr, "w").write("1 m http://data.gdeltproject.org/gdeltv2/" + base + "\n")
        sk3 = []
        f3 = G.list_files([(en, "english"), (tr, "translation")], "20240501000000", "20240531235959", sk3)
        check("959u F1: the same plain basename under the translation stream is skipped, english kept",
              f3 == [(good, "english")] and sk3 == [base], str((f3, sk3)))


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
              and cfg["out"] == os.path.realpath(out), str(cfg))   # 959ab I: the filter canonicalises --out with realpath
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


def test_959ao_1_ledger_has_marks_terminated_only():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "done.txt")
        check("959ao-1: a missing ledger has no marks", G._ledger_has_marks(p) is False)
        open(p, "wb").write(b"20240514000000.gkg.cs")
        check("959ao-1: an unterminated fragment is not a mark", G._ledger_has_marks(p) is False)
        open(p, "wb").write(b"20240514000000.gkg.csv.zip\n20240515000000.gkg.cs")
        check("959ao-1: a complete record before a fragment still refuses (True)", G._ledger_has_marks(p) is True)
        open(p, "wb").write(b"20240514000000.gkg.csv.zip\n")
        check("959ao-1: a complete record is a mark", G._ledger_has_marks(p) is True)
        open(p, "wb").write(b"\n  \n")
        check("959ao-1: blank terminated lines are not marks", G._ledger_has_marks(p) is False)
        try:
            G._ledger_has_marks(d); err = False
        except OSError:
            err = True
        check("959ao-1: a non-missing read error (a directory) still propagates", err)


def test_crash_recovery_tail():
    items, blocks, reqs, pre = loaded()
    blob = gkg_line(rec="R1", orgs="Telecom Egypt,10")
    # a record whose text has a 2-byte char; the crash cuts it in half
    good = {"gkg_record_id": "KEEP", "url": "u1", "date": "20240515000000",
            "file": "20240514000000.gkg.csv.zip",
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
        # 959ap-body1: a transient exists()/getsize() failure must not skip the repair,
        # and an I/O error other than FileNotFoundError must propagate untouched.
        t = os.path.join(d, "t.jsonl")
        open(t, "wb").write(line + partial)
        o_ex, o_gs = os.path.exists, os.path.getsize
        def _boom(*_a, **_k):
            raise OSError("transient stat failure (test)")
        os.path.exists = lambda p_: False        # what a failed stat() looks like
        os.path.getsize = _boom
        try:
            removed_t = G.truncate_incomplete_tail(t)
        finally:
            os.path.exists, os.path.getsize = o_ex, o_gs
        check("959ap-body1: tail repaired although exists()/getsize() would have failed",
              removed_t == len(partial) and open(t, "rb").read() == line, str(removed_t))
        open(t, "wb").write(line + partial)
        o_fs = os.fstat
        def _fs_boom(fd):
            raise OSError("transient fstat failure (test)")
        os.fstat = _fs_boom
        raised = None
        try:
            G.truncate_incomplete_tail(t)
        except OSError as ex:
            raised = ex
        finally:
            os.fstat = o_fs
        check("959ap-body1: a non-FileNotFoundError I/O error propagates and the file is untouched",
              raised is not None and open(t, "rb").read() == line + partial, str(raised))
        o_open = open
        import builtins as _bi
        def _perm_open(path_, *aa, **kk):
            if path_ == t:
                raise PermissionError("denied (test)")
            return o_open(path_, *aa, **kk)
        _bi.open = _perm_open
        raised2 = None
        try:
            G.truncate_incomplete_tail(t)
        except PermissionError as ex:
            raised2 = ex
        finally:
            _bi.open = o_open
        check("959ap-body1: an open failure other than FileNotFoundError propagates (not a no-op)",
              raised2 is not None)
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
        G.list_files = lambda specs, s0, e0, skipped=None: [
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
            G.list_files = lambda specs, s0, e0, skipped=None: []
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_fetch(r)
            open(os.path.join(out2, "matches.jsonl"), "wb").write(
                line + partial)
            # 959af-11: KEEP belongs to a DIFFERENT, already-done archive
            with open(os.path.join(st, "done.txt"), "a") as _df:
                _df.write("20240514000000.gkg.csv.zip\n")
            # 959an-1: list BOTH archives, the done one and the unfinished one, and
            # record what is fetched: only the unfinished archive may be requested.
            G.list_files = lambda specs, s0, e0, skipped=None: [
                ("http://x/20240514000000.gkg.csv.zip", "english"),
                ("http://x/20240515000000.gkg.csv.zip", "english")]
            _fetched = []

            def _rec_fetch(url, timeout=90):
                _fetched.append(url)
                return raw
            G.fetch = _rec_fetch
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
        check("959an-1: the done archive is listed but never fetched; only the unfinished one is",
              _fetched == ["http://x/20240515000000.gkg.csv.zip"], str(_fetched))
        _rows = [json.loads(x.decode("utf-8")) for x in lines if x]
        check("959af-11: exactly one KEEP row (its done archive is not replayed) and exactly one R1 row",
              [r_["gkg_record_id"] for r_ in _rows].count("KEEP") == 1
              and [r_["gkg_record_id"] for r_ in _rows].count("R1") == 1, str(_rows)[:300])


def test_959af_1_slow_first_archive_does_not_block_later_ones():
    """A slow first archive must not delay the done markers of later archives
    that already finished (completion order, not submission order)."""
    import threading
    import time as _time
    items, blocks, reqs, pre = loaded()
    names = ["2024051500%02d00.gkg.csv.zip" % k for k in range(3)]
    def raw_for(nm):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(nm[:-4], gkg_line(rec="R" + nm[10:12], orgs="Telecom Egypt,10"))
        return buf.getvalue()
    raws = {nm: raw_for(nm) for nm in names}
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        seen = {}
        def fake(url, timeout=90):
            nm = url.rsplit("/", 1)[1]
            if nm == names[0]:
                t0 = _time.monotonic()
                while _time.monotonic() - t0 < 5:
                    try:
                        dn = open(os.path.join(st, "done.txt")).read().split()
                    except OSError:
                        dn = []
                    if names[1] in dn and names[2] in dn:
                        seen["later_done_first"] = True
                        break
                    _time.sleep(0.02)
            return raws[nm]
        orig = (G.list_files, G.fetch)
        G.list_files = lambda specs, s0, e0, skipped=None: [("http://x/" + n, "english") for n in names]
        G.fetch = fake
        class R:
            pass
        r = R()
        r.state, r.out, r.start, r.end = st, out, "20240515", "20240515"
        r.aliases, r.master, r.master_translation = ALIASES_CSV, "m", None
        r.workers, r.budget_seconds = 3, 0
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_fetch(r)
        finally:
            G.list_files, G.fetch = orig
        check("959af-1: the later archives' done markers were written while the first was still running",
              seen.get("later_done_first") is True, str(seen))
        done = open(os.path.join(st, "done.txt")).read().split()
        check("959af-1: all three archives end done", sorted(done) == sorted(names), str(done))
    # per-archive total deadline: a trickling download is cut and stays retryable
    class _Trickle:
        n = 0
        def read(self, k=-1):
            _Trickle.n += 1
            return b"x" if _Trickle.n < 50 else b""
        def __enter__(self): return self
        def __exit__(self, *a): return False
    clock = [0.0]
    o_ua, o_mono, o_dl = G._urlopen_approved, G.time.monotonic, G.ARCHIVE_DEADLINE_S
    def ticking():
        clock[0] += 1.0
        return clock[0]
    G._urlopen_approved = lambda req, host, timeout: _Trickle()
    G.time.monotonic = ticking
    G.ARCHIVE_DEADLINE_S = 5
    err = None
    try:
        try:
            G.fetch("http://" + G.ALLOWED_HOST + "/gdeltv2/20240515000000.gkg.csv.zip")
        except TimeoutError as e:
            err = str(e)
    finally:
        G._urlopen_approved, G.time.monotonic, G.ARCHIVE_DEADLINE_S = o_ua, o_mono, o_dl
    check("959af-1: a trickling download past the per-archive deadline raises TimeoutError (retryable, not absent)",
          err is not None and "deadline" in err and _Trickle.n < 50, str((err, _Trickle.n)))


def test_unfinished_vs_absent():
    """A listed file answered with HTTP 404 is ABSENT (never makes the run
    unfinished); a transient failure is unfinished. Both stay out of
    done.txt. Fixed synthetic inputs."""
    import urllib.error
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        names = ["20240515000000", "20240515001500", "20240515003000", "20240515004500"]
        orig = (G.list_files, G.fetch)
        G.list_files = lambda specs, s0, e0, skipped=None: [
            ("http://x/%s.gkg.csv.zip" % n, "english") for n in names]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a.gkg.csv", b"")
        good = buf.getvalue()

        def fake(url, timeout=90):
            if names[1] in url:
                raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
            if names[2] in url:
                raise urllib.error.URLError("timed out")
            if names[3] in url:
                raise urllib.error.HTTPError(url, 403, "Forbidden", None, None)
            return good
        G.fetch = fake

        class R:
            pass
        r = R()
        r.state, r.out, r.start, r.end = st, out, "20240515", "20240515"
        r.aliases, r.master, r.master_translation = ALIASES_CSV, "m", None
        r.workers, r.budget_seconds = 1, 0
        buf2 = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf2):
                G.run_fetch(r)
        finally:
            G.list_files, G.fetch = orig
        o = buf2.getvalue()
        check("status line counts 2 unfinished and 1 absent",
              "gkg-filter-status unfinished=2 absent=1\n" in o, o[-200:])
        check("404 is reported as absent, not skip",
              "absent %s.gkg.csv.zip" % names[1] in o and "skip %s.gkg.csv.zip" % names[1] not in o)
        check("transient failure is reported as skip with diagnostics",
              "skip %s.gkg.csv.zip: URLError" % names[2] in o)
        done = open(os.path.join(st, "done.txt")).read().split()
        check("a non-404 HTTP error (403) is unfinished, not absent",
              "skip %s.gkg.csv.zip: HTTPError" % names[3] in o)
        check("only the served file is done", done == ["%s.gkg.csv.zip" % names[0]], str(done))


class _SteppingTime:
    """Scoped clock stub (959m F3): every time() call advances 10 s, so a
    positive budget is exhausted at the first batch check no matter what the
    real clock does (equal reads, backward steps). Other attributes delegate."""
    def __init__(self):
        self.now = 1000.0

    def time(self):
        self.now += 10.0
        return self.now

    def monotonic(self):
        return self.time()

    def __getattr__(self, name):
        return getattr(time, name)


def _run_fetch_with(st, out, names, fake, budget=0, workers=1, themes=None, stream="english", url_fmt="http://x/%s.gkg.csv.zip", real_fetch=False):
    """Run run_fetch with a fake list and fetch; returns (stdout, fetched urls)."""
    orig = (G.list_files, G.fetch, G.time)
    if budget:
        G.time = _SteppingTime()
    G.list_files = lambda specs, s0, e0, skipped=None: [
        (url_fmt % n, stream) for n in names]
    fetched = []

    def rec(url, timeout=90):
        fetched.append(url.rsplit("/", 1)[-1])
        return fake(url)
    if not real_fetch:   # 959as-5: real_fetch keeps G.fetch so a stubbed transport is exercised
        G.fetch = rec

    class R:
        pass
    r = R()
    r.state, r.out, r.start, r.end = st, out, "20240515", "20240515"
    r.aliases, r.master, r.master_translation = ALIASES_CSV, "m", None
    r.workers, r.budget_seconds = workers, budget
    r.themes = themes
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            G.run_fetch(r)
    except SystemExit as e:
        e.stdout = buf.getvalue()   # a failing run's stdout stays inspectable
        raise
    finally:
        G.list_files, G.fetch, G.time = orig
    return buf.getvalue(), fetched


def test_absent_persisted_and_skipped():
    """First batch all 404 and the budget expires: the absent identities are
    persisted in absent.txt, the next run skips them (file 9 runs), transient
    failures stay retryable, done.txt behaviour is unchanged."""
    import urllib.error
    names = ["202405150%02d000" % i for i in range(10)]
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zbuf.getvalue()
    batch = max(1 * 4, 8)
    check("batch is 8 with one worker", batch == 8)

    def fake(url):
        n = url.rsplit("/", 1)[-1][:-len(".gkg.csv.zip")]
        if n in names[:8]:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        if n == names[8]:
            raise urllib.error.URLError("timed out")
        return good
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        # run 1: tiny positive budget expires after the first batch of 8
        o1, f1 = _run_fetch_with(st, out, names, fake, budget=1e-9)
        ab = open(os.path.join(st, "absent.txt")).read().split()
        check("run 1 fetched only the first batch", len(f1) == 8, str(f1))
        # 959ag-2: as_completed() yields in completion order, not submission order
        check("all 8 absent identities persisted", sorted(ab) == sorted("%s.gkg.csv.zip" % n for n in names[:8]), str(ab))
        check("budget message printed", "budget exhausted" in o1)
        check("nothing done in run 1", not os.path.exists(os.path.join(st, "done.txt"))
              or open(os.path.join(st, "done.txt")).read() == "")
        check("status line of run 1 counts 8 absent", "gkg-filter-status unfinished=0 absent=8\n" in o1)
        # run 2: absent skipped, file 9 transient, file 10 served
        o2, f2 = _run_fetch_with(st, out, names, fake)
        check("run 2 does not re-download absent files", all(n not in f2 for n in
              ["%s.gkg.csv.zip" % x for x in names[:8]]), str(f2))
        check("run 2 reaches files 9 and 10", f2 == ["%s.gkg.csv.zip" % names[8], "%s.gkg.csv.zip" % names[9]], str(f2))
        check("run 2 status: 1 unfinished, 0 absent", "gkg-filter-status unfinished=1 absent=0\n" in o2, o2[-120:])
        check("run 2 prints absent_prev", "absent_prev=8" in o2)
        done = open(os.path.join(st, "done.txt")).read().split()
        check("only the served file is done", done == ["%s.gkg.csv.zip" % names[9]], str(done))
        ab2 = open(os.path.join(st, "absent.txt")).read().split()
        check("transient failure is not recorded absent", len(ab2) == 8 and "%s.gkg.csv.zip" % names[8] not in ab2)
        # run 3: transient file retried, still not absent
        o3, f3 = _run_fetch_with(st, out, names, fake)
        check("run 3 retries the transient file only", f3 == ["%s.gkg.csv.zip" % names[8]], str(f3))
    # a crash mid-run keeps the absent files already discovered
    class Boom(BaseException):
        pass

    def fake2(url):
        n = url.rsplit("/", 1)[-1][:-len(".gkg.csv.zip")]
        if n in names[:2]:
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        return good
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        # 959ag-3: the crash is injected in the checkpoint writer, right after
        # the SECOND absent.txt record has synced, so it cannot fire before the
        # two 404 records exist whatever order the futures complete in.
        real_fsync, hits, crashed = os.fsync, [], []
        absent_path = os.path.join(st, "absent.txt")

        def crash_fsync(fd):
            real_fsync(fd)
            s = os.fstat(fd)
            if (s.st_dev, s.st_ino) == _ident(absent_path):
                hits.append(1)
                if len(hits) == 2:
                    crashed.append(1)
                    raise Boom()
        os.fsync = crash_fsync
        try:
            _run_fetch_with(st, out, names, fake2)
        except Boom:
            pass
        finally:
            os.fsync = real_fsync
        check("the injected crash occurred after the second absent record", len(crashed) == 1 and len(hits) == 2, str(hits))
        ab = open(absent_path).read().split()
        check("absent files recorded before a mid-run crash", sorted(ab) == sorted("%s.gkg.csv.zip" % n for n in names[:2]), str(ab))
        # a crash-truncated tail line is dropped, not glued
        with open(os.path.join(st, "absent.txt"), "a") as f:
            f.write("2024051501")
        o, f4 = _run_fetch_with(st, out, names, lambda u: good)
        ab = open(os.path.join(st, "absent.txt")).read().split()
        check("incomplete absent tail truncated", "truncated" in o and all(x.endswith(".gkg.csv.zip") for x in ab), str(ab))


def test_consumed_futures_are_released():
    """959ag-1: each consumed future's entry is popped from the batch dict, and
    a 404 still records the URL of ITS listing entry."""
    import urllib.error
    names = ["202405150%02d000" % i for i in range(3)]
    seen = []
    real_ac = G.as_completed

    resumed_with_prev_present = []   # 959am-2: checked each time iteration RESUMES

    def spy(futs):
        seen.append(futs)

        def gen():
            prev = None
            for fu in real_ac(list(futs)):
                if prev is not None and prev in futs:
                    resumed_with_prev_present.append(prev)
                prev = fu
                yield fu
            if prev is not None and prev in futs:
                resumed_with_prev_present.append(prev)
        return gen()
    G.as_completed = spy

    def fake(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    try:
        with tempfile.TemporaryDirectory() as d:
            st, out = os.path.join(d, "st"), os.path.join(d, "out")
            os.makedirs(out)
            _run_fetch_with(st, out, names, fake)
            bind = open(os.path.join(st, "absent_urls.txt")).read().splitlines()
    finally:
        G.as_completed = real_ac
    check("each 404 binding pairs the name with its own listing URL",
          sorted(bind) == sorted("%s.gkg.csv.zip https://x/%s.gkg.csv.zip" % (n, n) for n in names), str(bind))
    check("one batch dict was iterated", len(seen) == 1, str(len(seen)))
    check("every consumed future was popped", seen and len(seen[0]) == 0, str(seen and len(seen[0])))
    check("959am-2: the previous future is gone from the map when iteration resumes for the next result",
          resumed_with_prev_present == [], str(len(resumed_with_prev_present)))


def _ident(path):
    """(st_dev, st_ino) of a path, or None: descriptors are matched by
    identity, never through procfs."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def test_absent_flushed_before_fsync():
    """Each absent identity is flushed (visible to the file system) before the
    fsync that follows it: a hard kill after the fsync cannot lose the line."""
    import urllib.error
    names = ["202405150%02d000" % i for i in range(3)]
    sizes = []
    real = os.fsync

    box = {}

    def spy(fd):
        st = os.fstat(fd)
        if (st.st_dev, st.st_ino) == _ident(box.get("absent")):
            sizes.append(st.st_size)
        return real(fd)

    def fake(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        box["absent"] = os.path.join(st, "absent.txt")
        os.fsync = spy
        try:
            _run_fetch_with(st, out, names, fake)
        finally:
            os.fsync = real
    line = len("202405150%02d000.gkg.csv.zip\n" % 0)
    check("one fsync per absent file with the line already flushed", sizes == [line, 2 * line, 3 * line], str(sizes))


def test_transient_failures_do_not_starve_later_files():
    """A failing prefix is retried AFTER files that were never attempted, and
    the order survives a restart (persisted in state/transient.txt)."""
    names = ["202405150%02d000" % i for i in range(20)]
    bad = set("%s.gkg.csv.zip" % n for n in names[:8])

    def fake(url):
        raise ValueError("transient")
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        _o1, f1 = _run_fetch_with(st, out, names, fake, budget=1e-9)
        check("run 1 starts in listing order", f1[:8] == ["%s.gkg.csv.zip" % n for n in names[:8]], str(f1))
        tl = open(os.path.join(st, "transient.txt")).read().split()
        check("transient failures persisted one line per failure", len(tl) == 8, str(tl))
        _o2, f2 = _run_fetch_with(st, out, names, fake, budget=1e-9)
        check("run 2 scans never-attempted files first", f2[:8] == ["%s.gkg.csv.zip" % n for n in names[8:16]], str(f2))
        check("transient files stay out of absent.txt and done.txt",
              not open(os.path.join(st, "absent.txt")).read().strip() and not open(os.path.join(st, "done.txt")).read().strip())
        _o3, f3 = _run_fetch_with(st, out, names, fake, budget=1e-9)
        check("run 3 takes the remaining fresh files before any repeat failure", f3[:4] == ["%s.gkg.csv.zip" % n for n in names[16:20]], str(f3))
        check("then the fewest-failure files (listing order inside a tier)", f3[4:8] == ["%s.gkg.csv.zip" % n for n in names[:4]], str(f3))

def test_new_directories_and_their_parents_fsynced():
    """Every directory run_fetch creates (including missing ancestors) is
    fsynced, and so is each one's parent."""
    import urllib.error
    synced = set()
    real = os.fsync

    def spy(fd):
        st = os.fstat(fd)
        synced.add((st.st_dev, st.st_ino))
        return real(fd)

    def fake(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        st, out = os.path.join(d, "a", "b", "st"), os.path.join(d, "c", "out")
        os.fsync = spy
        try:
            _run_fetch_with(st, out, ["202405150%02d000" % i for i in range(2)], fake)
        finally:
            os.fsync = real
        for p in (st, os.path.dirname(st), os.path.join(d, "a"), out, os.path.join(d, "c"), d):
            check("directory %s fsynced" % os.path.relpath(p, d), _ident(p) in synced, str(sorted(synced)))

def test_state_dir_fsynced_after_checkpoint_files_open():
    """The state and output directories are fsynced once, after done.txt,
    absent.txt and matches.jsonl exist (their directory entries are durable
    before any record), and before the first per-record fsync."""
    import urllib.error
    names = ["202405150%02d000" % i for i in range(2)]
    events = []
    real = os.fsync
    box = {}

    def spy(fd):
        # Match the descriptor to a known directory or checkpoint file by
        # (st_dev, st_ino); no procfs.
        st = os.fstat(fd)
        key = (st.st_dev, st.st_ino)
        for dpath in box.get("dirs", ()):
            if _ident(dpath) == key:
                events.append(("dir", dpath, sorted(os.listdir(dpath))))
                return real(fd)
        for fpath in box.get("files", ()):
            if _ident(fpath) == key:
                events.append(("file", os.path.basename(fpath), None))
                return real(fd)
        return real(fd)

    def fake(url):
        if names[0] in url:   # 959o N1: a transient failure so transient.txt exists at the sync
            raise ValueError("transient")
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        os.makedirs(st)  # pre-existing: new-directory syncs are tested separately
        box["dirs"] = [st, out]
        box["files"] = [os.path.join(st, n) for n in ("absent.txt", "absent_urls.txt", "done.txt", "transient.txt")] + [os.path.join(out, "matches.jsonl")]
        os.fsync = spy
        try:
            _run_fetch_with(st, out, names, fake)
        finally:
            os.fsync = real
        dirs = [e for e in events if e[0] == "dir"]
        first_file = next((i for i, e in enumerate(events) if e == ("file", "absent.txt", None)), None)
        check("an absent.txt record fsync was observed", first_file is not None, str(events))
        st_real, out_real = os.path.realpath(st), os.path.realpath(out)
        st_ev = [e for e in dirs if os.path.realpath(e[1]) == st_real]
        out_ev = [e for e in dirs if os.path.realpath(e[1]) == out_real]
    check("state dir fsynced exactly once", len(st_ev) == 1, str(events))
    check("state dir fsynced after done.txt and absent.txt exist",
          len(st_ev) == 1 and "done.txt" in st_ev[0][2] and "absent.txt" in st_ev[0][2])
    check("959o N1: transient.txt is present in the state dir at that sync",
          len(st_ev) == 1 and "transient.txt" in st_ev[0][2], str(st_ev))
    first_any = next((i for i, e in enumerate(events) if e[0] == "file"), None)
    check("959o N1: the state-dir sync precedes the FIRST record fsync of any checkpoint file",
          first_any is not None and len(st_ev) == 1 and events.index(st_ev[0]) < first_any, str(events))
    check("output dir fsynced once, after matches.jsonl exists",
          len(out_ev) == 1 and "matches.jsonl" in out_ev[0][2])
    check("directory syncs come before the first absent.txt record fsync",
          first_file is not None and all(events.index(e) < first_file for e in dirs))
    check("per-record fsyncs are kept (one absent record, one transient record)",
          sum(1 for e in events if e[0] == "file" and e[1] == "absent.txt") == 1
          and sum(1 for e in events if e[0] == "file" and e[1] == "transient.txt") == 1, str(events))
    # 959ao-3: a SUCCESSFUL archive with a matching row. The first scenario fails every
    # fixture, so an output-dir sync made only on the 404 path (just before the absent
    # record) would still pass it. Here the output dir must be synced before the
    # matches.jsonl record fsync of a written row, and the absent and transient
    # record syncs are still observed.
    names2 = ["20240515000000", "20240515010000", "20240515020000"]
    buf2 = io.BytesIO()
    with zipfile.ZipFile(buf2, "w") as z:
        z.writestr(names2[0] + ".gkg.csv", gkg_line(rec="R1", orgs="Telecom Egypt,10"))
    raw_ok = buf2.getvalue()
    events = []
    box = {}

    def fake2(url):
        if names2[0] in url:
            return raw_ok
        if names2[1] in url:
            raise ValueError("transient")
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    with tempfile.TemporaryDirectory() as d2:
        st2, out2 = os.path.join(d2, "st"), os.path.join(d2, "out")
        os.makedirs(out2)
        os.makedirs(st2)
        box["dirs"] = [st2, out2]
        box["files"] = [os.path.join(st2, n) for n in ("absent.txt", "absent_urls.txt", "done.txt", "transient.txt")] + [os.path.join(out2, "matches.jsonl")]
        os.fsync = spy
        try:
            _run_fetch_with(st2, out2, names2, fake2)
        finally:
            os.fsync = real
        out_real2 = os.path.realpath(out2)
        out_ev2 = [i for i, e in enumerate(events) if e[0] == "dir" and os.path.realpath(e[1]) == out_real2]
        m_ev = [i for i, e in enumerate(events) if e == ("file", "matches.jsonl", None)]
        a_ev = [i for i, e in enumerate(events) if e == ("file", "absent.txt", None)]
        t_ev = [i for i, e in enumerate(events) if e == ("file", "transient.txt", None)]
        rows2 = open(os.path.join(out2, "matches.jsonl"), "rb").read().count(b"R1")
    check("959ao-3: a successful archive wrote a matching row", rows2 == 1, str(rows2))
    check("959ao-3: the output dir is synced exactly once and BEFORE the matches.jsonl record sync",
          len(out_ev2) == 1 and m_ev and out_ev2[0] < m_ev[0], str(events))
    check("959ao-3: the absent and transient record syncs are still observed",
          len(a_ev) == 1 and len(t_ev) == 1, str(events))
    # 959as: a SUCCESS-ONLY run (one archive, one matching row, no 404 and no transient
    # failure), so exactly one output-dir sync is expected and it must precede the row fsync
    # whatever else the mixed run above does.
    names3 = [names2[0]]
    events = []
    box = {}
    with tempfile.TemporaryDirectory() as d3:
        st3, out3 = os.path.join(d3, "st"), os.path.join(d3, "out")
        os.makedirs(out3)
        os.makedirs(st3)
        box["dirs"] = [st3, out3]
        box["files"] = [os.path.join(st3, n) for n in ("absent.txt", "absent_urls.txt", "done.txt", "transient.txt")] + [os.path.join(out3, "matches.jsonl")]
        os.fsync = spy
        try:
            _run_fetch_with(st3, out3, names3, lambda url: raw_ok)
        finally:
            os.fsync = real
        out_real3 = os.path.realpath(out3)
        out_ev3 = [i for i, e in enumerate(events) if e[0] == "dir" and os.path.realpath(e[1]) == out_real3]
        m_ev3 = [i for i, e in enumerate(events) if e == ("file", "matches.jsonl", None)]
        rows3 = open(os.path.join(out3, "matches.jsonl"), "rb").read().count(b"R1")
    check("959as: the success-only run wrote its matching row", rows3 == 1, str(rows3))
    check("959as: success-only run: the output dir is synced exactly once and before the matches.jsonl record sync",
          len(out_ev3) == 1 and len(m_ev3) >= 1 and out_ev3[0] < m_ev3[0], str(events))
    check("959as: success-only run has no absent or transient record sync",
          not any(e[0] == "file" and e[1] in ("absent.txt", "transient.txt") for e in events), str(events))


def test_budget_marker_only_when_files_remain():
    names = ["202405150%02d000" % i for i in range(8)]
    import io, zipfile
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z:
        z.writestr("x.gkg.csv", "")
    good = zbuf.getvalue()
    for nm, nms, want in (("last batch finishes all files", names, False), ("files remain", names + ["20240515099000"], True)):
        with tempfile.TemporaryDirectory() as d:
            st, out = os.path.join(d, "st"), os.path.join(d, "out")
            os.makedirs(out)
            o, f = _run_fetch_with(st, out, nms, lambda u: good, budget=1e-9)
            check("budget marker %s" % nm, ("budget exhausted" in o) == want)

def test_959m_f1_reconcile_streams():
    """F1: a clean checkpoint is untouched; orphans are dropped by streaming
    (bounded memory), unparseable lines kept."""
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.jsonl")
        with open(p, "w") as f:
            for i in range(3):
                f.write(json.dumps({"file": "a", "n": i}) + "\n")
            f.write("not json\n")
        before, ino = open(p, "rb").read(), os.stat(p).st_ino
        n = G.reconcile_orphan_rows(p, {"a"})
        check("F1: clean checkpoint is byte-identical, same inode, no temp file", n == 0 and open(p, "rb").read() == before
              and os.stat(p).st_ino == ino and not os.path.exists(p + ".tmp"))
        n = G.reconcile_orphan_rows(p, set())
        check("F1: orphan rows dropped, unparseable line kept", n == 3 and open(p).read() == "not json\n")
        big = os.path.join(d, "big.jsonl")
        pad = "x" * 180
        with open(big, "w") as f:
            for i in range(60000):
                f.write(json.dumps({"file": "a" if i % 2 else "b", "p": pad}) + "\n")
        size = os.path.getsize(big)
        n, peak = _isolated_reconcile_peak(big, {"a"})
        check("F1: large file reconcile keeps peak memory far below the file size", n == 30000 and peak < size // 20,
              "peak %d size %d" % (peak, size))
        big2 = os.path.join(d, "big2.jsonl")
        with open(big2, "w") as f:
            for i in range(60000):
                f.write(json.dumps({"file": "a", "p": pad}) + "\n")
        n, peak = _isolated_reconcile_peak(big2, {"a"})
        check("F1: clean large file reconcile also bounded", n == 0 and peak < os.path.getsize(big2) // 20, "peak %d" % peak)


def test_checkpoint_io_failure_and_rebind_text():
    """A failed checkpoint write exits with the distinct retryable status
    (never a clean unfinished summary); config refusals name absent.txt and
    transient.txt in the rebind procedure."""
    import urllib.error
    names = ["202405150%02d000" % i for i in range(2)]
    real = os.fsync
    box = {"fail": False}
    def spy(fd):
        if box["fail"]:
            raise OSError("disk")
        return real(fd)
    def fake(url):
        box["fail"] = True
        raise urllib.error.URLError("transient")
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out); os.makedirs(st)
        os.fsync = spy
        code = text = None
        try:
            try:
                text, _ = _run_fetch_with(st, out, names, fake)
            except SystemExit as e:
                code = e.code
                text = getattr(e, "stdout", "")
        finally:
            os.fsync = real
            box["fail"] = False
        check("a failed transient-record fsync exits with the retryable checkpoint status", code == G.CHECKPOINT_IO_EXIT == 75)
        check("checkpoint failure keeps stdout: safe=1 error line, no normal status summary",
              "gkg-filter-checkpoint-error safe=1" in (text or "") and "gkg-filter-status" not in (text or ""))
        # config mismatch (different out) names the extra checkpoints
        cfg = os.path.join(st, "config.json")
        c = json.load(open(cfg)); c["start"] = "19990101000000"; json.dump(c, open(cfg, "w"))
        try:
            _run_fetch_with(st, out, names, lambda u: b"")
            msg = ""
        except SystemExit as e:
            msg = str(e.code)
            check("a configuration refusal is a message exit, not the checkpoint status", e.code != 75)
        check("rebind procedure names absent.txt and transient.txt", "absent.txt" in msg and "transient.txt" in msg)
        check("959m F2: fresh --out rebind also says to use a fresh --state", "fresh --state" in msg and "fresh --out" in msg, msg)
        src = open(G.__file__, encoding="utf-8").read()
        check("959m F2: all four refusals (company+macro, mismatch+unreadable) name a fresh --state", src.count("AND a fresh --state") == 4)
    check("module docstring rebind procedure names absent.txt, absent_urls.txt and transient.txt",
          "absent.txt + absent_urls.txt" in G.__doc__ and "transient.txt" in G.__doc__)

def test_rebind_retries_previously_absent_basename():
    """Documented rebind (delete config, done, absent, transient) makes a
    fresh master's previously-404 basename be attempted; an ordinary
    same-configuration restart keeps absent.txt and does not refetch it."""
    import urllib.error
    names = ["20240515000000"]
    def nf(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out); os.makedirs(st)
        _, f1 = _run_fetch_with(st, out, names, nf)
        _, f2 = _run_fetch_with(st, out, names, nf)
        check("same-configuration restart keeps absent.txt (not refetched)", len(f1) == 1 and f2 == [])
        for fn in ("config.json", "done.txt", "absent.txt", "transient.txt"):
            os.remove(os.path.join(st, fn))
        _, f3 = _run_fetch_with(st, out, names, nf)
        check("after the documented rebind the previously absent basename is attempted again", len(f3) == 1)

def test_959k_setup_and_close_failures():
    """Checkpoint setup and close I/O errors take the retryable exit 75."""
    names = ["202405150%02d000" % i for i in range(2)]
    # setup: the first directory fsync fails -> 75 with safe=0, never a traceback
    real = os.fsync
    def bad(fd): raise OSError("disk")
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        os.fsync = bad
        code = text = None
        try:
            try:
                _run_fetch_with(st, out, names, lambda u: b"")
            except SystemExit as e:
                code, text = e.code, getattr(e, "stdout", "")
        finally:
            os.fsync = real
        check("setup I/O failure exits 75", code == 75)
        check("setup I/O failure is safe=0 and prints no status summary",
              "gkg-filter-checkpoint-error safe=0" in text and "gkg-filter-status" not in text, text)
    # close failures: a data file close error is safe=0, a transient-only one is safe=1
    for target, want in (("done.txt", "safe=0"), ("transient.txt", "safe=1")):
        with tempfile.TemporaryDirectory() as d:
            st, out = os.path.join(d, "st"), os.path.join(d, "out")
            os.makedirs(out)
            orig_open = open
            class Bad:
                def __init__(self, f): self._f = f
                def __getattr__(self, n): return getattr(self._f, n)
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def close(self):
                    self._f.close(); raise OSError("close failed")
            def fake_open(path, *a, **k):
                f = orig_open(path, *a, **k)
                return Bad(f) if os.path.basename(str(path)) == target else f
            G.open = fake_open
            code = text = None
            try:
                try:
                    _run_fetch_with(st, out, names, lambda u: b"")
                except SystemExit as e:
                    code, text = e.code, getattr(e, "stdout", "")
            finally:
                del G.open
            check("close failure on %s exits 75 with %s" % (target, want),
                  code == 75 and ("gkg-filter-checkpoint-error " + want) in text, "%s %s" % (code, text))


def test_959l_reads_retryable_and_replay_reconciled():
    """Checkpoint READ errors are retryable (75); malformed config stays a
    message. Rows of a file with no done mark are dropped before the replay."""
    import urllib.error
    names = ["20240515000000", "20240515001500"]
    nm = ["%s.gkg.csv.zip" % n for n in names]

    def nf(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, names[:1], nf)          # creates config.json etc.
        # --- M1: a read OSError on each checkpoint file takes exit 75, safe=0
        for target in ("done.txt", "absent.txt", "transient.txt", "config.json"):
            open(os.path.join(st, target), "a").close()
            orig_open = open

            def bad_open(path, *a, _t=target, **k):
                mode = a[0] if a else k.get("mode", "r")
                if os.path.basename(str(path)) == _t and "r" == mode[:1] and "+" not in mode:
                    raise OSError("read failed")
                return orig_open(path, *a, **k)
            G.open = bad_open
            code = text = None
            try:
                try:
                    _run_fetch_with(st, out, names, nf)
                except SystemExit as e:
                    code, text = e.code, getattr(e, "stdout", "")
            finally:
                del G.open
            check("read OSError on %s exits 75 safe=0" % target,
                  code == 75 and "gkg-filter-checkpoint-error safe=0" in text, "%s %s" % (code, text))
        # malformed config is a message exit, not 75
        with open(os.path.join(st, "config.json"), "w") as f:
            f.write("{not json")
        try:
            _run_fetch_with(st, out, names, nf); code = None
        except SystemExit as e:
            code = e.code
        check("malformed config stays a message refusal", code not in (None, 75) and "unreadable" in str(code), str(code))
        os.remove(os.path.join(st, "config.json"))
        os.remove(os.path.join(st, "absent.txt"))
        # --- m4: rows without a done mark are dropped, rows with one are kept
        _run_fetch_with(st, out, names[:1], nf)          # rewrites config.json
        os.remove(os.path.join(st, "absent.txt"))
        mp = os.path.join(out, "matches.jsonl")
        with open(mp, "w") as f:
            # 959au au-2: the done file's committed row now names its stream (this legacy fixture
            # had no stream, which au-2 no longer binds silently to the listing's stream)
            f.write(json.dumps({"file": nm[0], "stream": "english", "r": 1}) + "\n")
            f.write(json.dumps({"file": nm[1], "r": 2}) + "\n")
            f.write(json.dumps({"file": nm[1], "r": 3}) + "\n")
        with open(os.path.join(st, "done.txt"), "w") as f:
            f.write(nm[0] + "\n")
        o, _ = _run_fetch_with(st, out, names, nf)
        left = [json.loads(l)["r"] for l in open(mp)]
        check("rows of the not-done file are dropped before replay, done file rows kept",
              left == [1] and "reconciled 2 rows" in o, "%s %s" % (left, o))
        check("reconcile is a no-op when every row's file is done",
              G.reconcile_orphan_rows(mp, {nm[0]}) == 0 and [json.loads(l)["r"] for l in open(mp)] == [1])


def test_959n_filter_f1_f2_f3():
    # F1: a retry finds the directory present (nothing "created") but must
    # still sync the parent that holds its entry.
    with tempfile.TemporaryDirectory() as d:
        target = os.path.join(d, "state")
        os.makedirs(target)
        seen = []
        real = G.fsync_dir
        G.fsync_dir = lambda p: (seen.append(os.path.realpath(p)), real(p))[1]
        try:
            G.makedirs_durable(target)
        finally:
            G.fsync_dir = real
        check("959n F1: existing dir on retry: the parent entry is synced",
              os.path.realpath(d) in seen, str(seen))
    # F2: both unreadable-config messages name the matches file to delete.
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "state"), os.path.join(d, "out")
        os.makedirs(st)
        with open(os.path.join(st, "config.json"), "w") as f:
            f.write('{"aliases_sha256": "x", "sta')
        try:
            G.run_fetch(_args(st, out)); msg = ""
        except SystemExit as e:
            msg = str(e)
        check("959n F2: company unreadable-config message names matches.jsonl",
              "unreadable" in msg and msg.rstrip().endswith("matches.jsonl"), msg)
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "state"), os.path.join(d, "out")
        os.makedirs(st)
        with open(os.path.join(st, "macro_config.json"), "w") as f:
            f.write('{"themes_sha256": "x", "sta')
        ma = _args(st, out)
        ma.themes = os.path.join(ROOT, "evaluation", "gdelt_macro_themes.csv")
        try:
            G.run_fetch(ma); msg = ""
        except SystemExit as e:
            msg = str(e)
        check("959n F2: macro unreadable-config message names macro_matches.jsonl",
              "macro state config unreadable" in msg and msg.rstrip().endswith("macro_matches.jsonl"), msg)
    # 959o F1: invalid UTF-8 in a saved config is a refusal message, not a traceback.
    for _name, _macro in (("config.json", False), ("macro_config.json", True)):
        with tempfile.TemporaryDirectory() as d:
            st, out = os.path.join(d, "state"), os.path.join(d, "out")
            os.makedirs(st)
            with open(os.path.join(st, _name), "wb") as f:
                f.write(b'{"k": "\xff\xfe bad"}')
            ma = _args(st, out)
            if _macro:
                ma.themes = os.path.join(ROOT, "evaluation", "gdelt_macro_themes.csv")
            try:
                G.run_fetch(ma); res = ("returned", "")
            except SystemExit as e:
                res = ("exit", e.code)
            except Exception as e:  # a traceback is the defect
                res = ("traceback", type(e).__name__)
            check("959o F1: invalid UTF-8 %s is a refusal message (not a traceback, not 75)" % _name,
                  res[0] == "exit" and isinstance(res[1], str) and "unreadable" in res[1], str(res))
    # F3: an exactly duplicated listing line is scheduled once; the same
    # archive name with two different URLs refuses.
    with tempfile.TemporaryDirectory() as d:
        mp = os.path.join(d, "m.txt")
        u1 = "https://data.gdeltproject.org/gdeltv2/20240515090000.gkg.csv.zip"
        u2 = "http://data.gdeltproject.org/gdeltv2/20240515090000.gkg.csv.zip"
        u3 = "https://data.gdeltproject.org/gdeltv2/20240515091500.gkg.csv.zip"
        with open(mp, "w") as f:
            f.write("1 a %s\n1 a %s\n1 b %s\n" % (u1, u1, u3))
        files = G.list_files([(mp, "english")], "20240501000000", "20240531235959")
        check("959n F3: a duplicated record is listed once", files == [(u1, "english"), (u3, "english")], str(files))
        with open(mp, "w") as f:
            f.write("1 a %s\n1 a %s\n" % (u1, u2))
        try:
            G.list_files([(mp, "english")], "20240501000000", "20240531235959"); msg = ""
        except SystemExit as e:
            msg = str(e)
        check("959p F9: http and https of the same archive are one effective URL, not a conflict", msg == "", msg)
        files2 = G.list_files([(mp, "english")], "20240501000000", "20240531235959")
        check("959p F9: the equivalent pair is scheduled once", files2 == [(u1, "english")], str(files2))
        u5 = "https://data.gdeltproject.org/gdeltv2/other/20240515090000.gkg.csv.zip"
        with open(mp, "w") as f:
            f.write("1 a %s\n1 a %s\n" % (u1, u5))
        try:
            G.list_files([(mp, "english")], "20240501000000", "20240531235959"); msg = ""
        except SystemExit as e:
            msg = str(e)
        check("959n F3: same name, different effective URL refuses", "twice with different URLs" in msg, msg)
        # 959p F8: a retry (nothing created) syncs EVERY ancestor
        base = os.path.join(d, "a", "b", "c")
        os.makedirs(base)
        synced = []
        real_fs = G.fsync_dir
        G.fsync_dir = lambda p: synced.append(p)
        try:
            G.makedirs_durable(base)
        finally:
            G.fsync_dir = real_fs
        want = [os.path.join(d, "a", "b"), os.path.join(d, "a"), d]
        check("959p F8: retry syncs every ancestor, not only the parent", all(w in synced for w in want), str(synced))
        # an out-of-window conflict is not scheduled, so it does not refuse
        files = G.list_files([(mp, "english")], "20240601000000", "20240631235959")
        check("959n F3: out-of-window entries are ignored", files == [], str(files))


def test_959r_filter_f2_f3():
    base = "https://data.gdeltproject.org/gdeltv2/"
    # F2 (959ay: changed): a basename fixes its stream (.translation.gkg.csv.zip is translation, else english).
    # The same plain basename listed under both streams is no longer refused: the translation entry contradicts
    # its basename and is skipped, the english one is scheduled once.
    with tempfile.TemporaryDirectory() as d:
        a, b = os.path.join(d, "a.txt"), os.path.join(d, "b.txt")
        with open(a, "w") as f:
            f.write("1 m %s20240515090000.gkg.csv.zip\n" % base)
        with open(b, "w") as f:
            f.write("1 m %sother/20240515090000.gkg.csv.zip\n" % base)
        sk = []
        files = G.list_files([(a, "english"), (b, "translation")], "20240501000000", "20240531235959", sk)
        check("959r F2: same basename listed under both streams: english kept once, translation entry skipped, no refusal",
              files == [(base + "20240515090000.gkg.csv.zip", "english")] and sk == ["20240515090000.gkg.csv.zip"], str((files, sk)))
        with open(b, "w") as f:
            f.write("1 m %s20240515090000.gkg.csv.zip\n" % base)
        sk = []
        files = G.list_files([(a, "english"), (b, "translation")], "20240501000000", "20240531235959", sk)
        check("959r F2: an identical URL under both streams: english kept, translation skipped", len(files) == 1 and files[0][1] == "english" and len(sk) == 1, str((files, sk)))
        # equivalent http/https duplicate inside ONE stream still dedups
        with open(b, "w") as f:
            f.write("1 m http://data.gdeltproject.org/gdeltv2/20240515090000.gkg.csv.zip\n")
        files = G.list_files([(a, "english"), (b, "english")], "20240501000000", "20240531235959")
        check("959r F2: equivalent urls inside one stream scheduled once", len(files) == 1, str(files))
        # distinct basenames across streams are accepted
        with open(b, "w") as f:
            f.write("1 m %s20240515091500.translation.gkg.csv.zip\n" % base)
        files = G.list_files([(a, "english"), (b, "translation")], "20240501000000", "20240531235959")
        check("959r F2: distinct basenames across streams accepted (each labelled for its stream)",
              len(files) == 2 and sorted(st for _, st in files) == ["english", "translation"], str(files))
    # F3: undecodable record is kept unchanged; valid orphans still dropped.
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "m.jsonl")
        bad = b"\xff\xfe not utf8 {\"file\": \"x\"}\n"
        with open(p, "wb") as f:
            f.write(b'{"file": "a", "v": 1}\n' + bad + b'{"file": "orph", "v": 2}\n' + b'{"file": "a", "v": 3}\n')
        n = G.reconcile_orphan_rows(p, {"a"})
        data = open(p, "rb").read()
        check("959r F3: valid orphan dropped, count 1", n == 1, str(n))
        check("959r F3: undecodable line copied unchanged", bad in data, repr(data))
        check("959r F3: other valid rows kept", data.count(b'"file": "a"') == 2 and b"orph" not in data, repr(data))
        # only undecodable + done rows: nothing to drop, file untouched
        n2 = G.reconcile_orphan_rows(p, {"a"})
        check("959r F3: second pass drops nothing and does not raise", n2 == 0)


class _BackwardWallClock:
    """959s F2: time() steps BACKWARD 1000 s per call; monotonic() advances
    10 s per call. Budget logic must read monotonic()."""
    def __init__(self):
        self.wall, self.mono = 5000.0, 0.0

    def time(self):
        self.wall -= 1000.0
        return self.wall

    def monotonic(self):
        self.mono += 10.0
        return self.mono

    def __getattr__(self, name):
        return getattr(time, name)


def test_959s_filter_f1_f2():
    import urllib.error
    # F1: a malformed entry is skipped and recorded, valid entries survive
    with tempfile.TemporaryDirectory() as d:
        mp = os.path.join(d, "m.txt")
        u1 = "https://data.gdeltproject.org/gdeltv2/20240515090000.gkg.csv.zip"
        u2 = "http://data.gdeltproject.org/gdeltv2/20240515090000.gkg.csv.zip"
        bad = "http://[bad/20240515091500.gkg.csv.zip"
        with open(mp, "w") as f:
            f.write("1 a %s\n1 a %s\n1 b %s\n" % (u1, bad, u2))
        sk = []
        files = G.list_files([(mp, "english")], "20240501000000", "20240531235959", sk)
        check("959s F1: malformed entry skipped, valid entries kept and http/https deduped",
              files == [(u1, "english")], str(files))
        check("959s F1: skipped entry recorded by basename", sk == ["20240515091500.gkg.csv.zip"], str(sk))
        files2 = G.list_files([(mp, "english")], "20240501000000", "20240531235959")
        check("959s F1: no skipped list passed: still not fatal", files2 == [(u1, "english")], str(files2))
    # F2: a wall clock stepping backward must not defeat the budget
    names = ["202405150%02d000" % i for i in range(10)]
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zbuf.getvalue()
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        orig = G.time
        G.time = _BackwardWallClock()
        try:
            o, f = _run_fetch_with(st, out, names, lambda url: good, budget=0)
            check("959s F2: no budget: all files run", len(f) == 10, str(f))
            check("959s F2: no budget, no marker", "budget exhausted" not in o)
            st2, out2 = os.path.join(d, "st2"), os.path.join(d, "out2")
            os.makedirs(out2)
            G.time = _BackwardWallClock()
            import types
            R_budget = 5
            # budget given through a direct run so the stub is not replaced
            orig_lf, orig_fetch = G.list_files, G.fetch
            G.list_files = lambda specs, s0, e0, skipped=None: [
                ("http://x/%s.gkg.csv.zip" % n, "english") for n in names]
            G.fetch = lambda url, timeout=90: good
            class R:
                pass
            r = R()
            r.state, r.out, r.start, r.end = st2, out2, "20240515", "20240515"
            r.aliases, r.master, r.master_translation = ALIASES_CSV, "m", None
            r.workers, r.budget_seconds = 1, R_budget
            buf = io.StringIO()
            try:
                with contextlib.redirect_stdout(buf):
                    G.run_fetch(r)
            finally:
                G.list_files, G.fetch = orig_lf, orig_fetch
            check("959s F2: with the wall clock stepping backward, a 5 s budget is still exhausted (monotonic elapsed) and the marker prints",
                  "budget exhausted" in buf.getvalue()
                  and "progress 10/10" not in buf.getvalue(), buf.getvalue()[-200:])
        finally:
            G.time = orig


def test_959v_offline_refuses_unresolved_listing():
    orig_lf, orig_fetch = G.list_files, G.fetch
    def run(listing, skipped_names):
        def lf(specs, s0, e0, skipped=None):
            if skipped is not None:
                skipped.extend(skipped_names)
            return listing
        G.list_files = lf
        G.fetch = lambda url, timeout=90: (_ for _ in ()).throw(AssertionError("download attempted"))
        with tempfile.TemporaryDirectory() as d:
            st, out = os.path.join(d, "st"), os.path.join(d, "out")
            os.makedirs(out)
            class R:
                pass
            r = R()
            r.state, r.out, r.start, r.end = st, out, "20240515", "20240515"
            r.aliases, r.master, r.master_translation = ALIASES_CSV, "m", None
            r.workers, r.budget_seconds, r.offline = 1, 0, True
            buf = io.StringIO()
            msg = None
            try:
                with contextlib.redirect_stdout(buf):
                    G.run_fetch(r)
            except SystemExit as e:
                msg = str(e)
            return msg, buf.getvalue()
    try:
        msg, _ = run([], ["20240515091500.gkg.csv.zip"])
        check("959v F1: offline refuses when only a malformed in-window entry is unresolved",
              msg is not None and "--offline" in msg and "20240515091500.gkg.csv.zip" in msg
              and "0 listed archive file" in msg and "1 in-window listing entry" in msg, str(msg))
        msg, _ = run([("http://data.gdeltproject.org/gdeltv2/20240515090000.gkg.csv.zip", "english")], [])
        check("959v F1: offline still refuses a file still to do", msg is not None and "1 listed archive file" in msg, str(msg))
        msg, out = run([], [])
        check("959v F1: offline with an empty or out-of-window listing does not refuse", msg is None, str((msg, out[-200:])))
    finally:
        G.list_files, G.fetch = orig_lf, orig_fetch


def test_959w_f1_malformed_in_window_master_line():
    H = "http://data.gdeltproject.org/gdeltv2/"
    def master(d, lines):
        m = os.path.join(d, "master.txt")
        with open(m, "w") as f:
            f.write("\n".join(lines) + "\n")
        return m
    with tempfile.TemporaryDirectory() as d:
        m = master(d, ["123 " + H + "20240515091500.gkg.csv.zip",
                       "123 " + H + "20230101000000.gkg.csv.zip",
                       "",
                       "garbage line without an archive",
                       "123 abc " + H + "20240515090000.gkg.csv.zip"])
        sk = []
        files = G.list_files([(m, "english")], "20240515", "20240515235959", sk)
        check("959w F1: a 2-field in-window line is reported unresolved", sk == ["20240515091500.gkg.csv.zip"], str(sk))
        check("959w F1: the valid 3-field line is still listed", [u.rsplit("/", 1)[-1] for u, _ in files] == ["20240515090000.gkg.csv.zip"], str(files))
        # 959x F2: the skipped=None call runs BEFORE master() rewrites master.txt
        # (same path as m) and reads the malformed in-window fixture itself.
        try:
            files_none = G.list_files([(m, "english")], "20240515", "20240515235959")
            raised = False
        except Exception:   # noqa: BLE001 - any raise fails the check below
            files_none, raised = None, True
        check("959x F2: skipped=None on the malformed in-window listing does not raise and returns the valid archive",
              not raised and [u.rsplit("/", 1)[-1] for u, _ in files_none] == ["20240515090000.gkg.csv.zip"],
              str(files_none))
        sk2 = []
        G.list_files([(master(d, ["123 " + H + "20230101000000.gkg.csv.zip", "", "x"]), "english")],
                     "20240515", "20240515235959", sk2)
        check("959w F1: out-of-window, blank and unrelated lines stay silent", sk2 == [], str(sk2))
        m2 = master(d, ["123 " + H + "20240515091500.gkg.csv.zip"])
        class R:
            pass
        r = R()
        r.state, r.out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(r.out)
        r.start, r.end = "20240515", "20240515"
        r.aliases, r.master, r.master_translation = ALIASES_CSV, m2, None
        r.workers, r.budget_seconds, r.offline = 1, 0, True
        buf, msg = io.StringIO(), None
        try:
            with contextlib.redirect_stdout(buf):
                G.run_fetch(r)
        except SystemExit as e:
            msg = str(e)
        check("959w F1: offline run with only a 2-field in-window master refuses, not exit 0",
              msg is not None and "--offline" in msg and "20240515091500.gkg.csv.zip" in msg, str((msg, buf.getvalue()[-200:])))


def test_959x_f1_state_dir_resolved_once():
    H = "http://data.gdeltproject.org/gdeltv2/"
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        os.makedirs(os.path.join(d, "target", "sub"))
        os.symlink(os.path.join(d, "target", "sub"), os.path.join(d, "link"))
        m = os.path.join(d, "master.txt")
        with open(m, "w") as f:
            f.write("123 " + H + "20230101000000.gkg.csv.zip\n")
        class R:
            pass
        r = R()
        # lexically <d>/st, but the OS resolves link/.. to <d>/target
        r.state = os.path.join(d, "link", "..", "st")
        r.out = os.path.join(d, "out")
        r.start, r.end = "20240515", "20240515"
        r.aliases, r.master, r.master_translation = ALIASES_CSV, m, None
        r.workers, r.budget_seconds, r.offline = 1, 0, True
        buf, code = io.StringIO(), None
        try:
            with contextlib.redirect_stdout(buf):
                G.run_fetch(r)
        except SystemExit as e:
            code = e.code
        # 959y F4: an unexpected exit (for example 75 after config.json was
        # written) must not count as success: the run has to finish normally
        # and print its status record.
        check("959y F4: the symlink run finishes without SystemExit and prints its status record",
              code is None and "gkg-filter-status" in buf.getvalue(), str((code, buf.getvalue()[-200:])))
        real = os.path.join(d, "target", "st")
        check("959x F1: the checkpoint config lands in the one resolved state directory",
              os.path.isfile(os.path.join(real, "config.json")), str(os.listdir(d)))
        check("959x F1: the lexically normalised directory is never created",
              not os.path.exists(os.path.join(d, "st")), str(os.listdir(d)))
        check("959x F1: the run bound its state to the resolved path", r.state == real, r.state)
        r2 = R()
        r2.state, r2.out = os.path.join(d, "plain-st"), os.path.join(d, "out2")
        r2.start, r2.end = "20240515", "20240515"
        r2.aliases, r2.master, r2.master_translation = ALIASES_CSV, m, None
        r2.workers, r2.budget_seconds, r2.offline = 1, 0, True
        buf2, code2 = io.StringIO(), None
        with contextlib.redirect_stdout(buf2):
            try:
                G.run_fetch(r2)
            except SystemExit as e:
                code2 = e.code
        check("959y F4: the ordinary-path run finishes without SystemExit and prints its status record",
              code2 is None and "gkg-filter-status" in buf2.getvalue(), str((code2, buf2.getvalue()[-200:])))
        check("959x F1: an ordinary path is unchanged", os.path.isfile(os.path.join(d, "plain-st", "config.json")))


def _urls_run(st, out, urls, fake, out_arg=None):
    """run_fetch with a fixed list of (url) entries; returns (stdout, fetched urls)."""
    orig = (G.list_files, G.fetch)
    G.list_files = lambda specs, s0, e0, skipped=None: [(u, "english") for u in urls]
    fetched = []

    def rec(url, timeout=90):
        fetched.append(url)
        return fake(url)
    G.fetch = rec

    class R:
        pass
    r = R()
    r.state, r.out, r.start, r.end = st, out_arg or out, "20240515", "20240515"
    r.aliases, r.master, r.master_translation = ALIASES_CSV, "m", None
    r.workers, r.budget_seconds = 1, 0
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            G.run_fetch(r)
    finally:
        G.list_files, G.fetch = orig
    return buf.getvalue(), fetched, r


def test_959y_filter_f1_f2_f3():
    import urllib.error
    H = "http://data.gdeltproject.org/gdeltv2/"
    N = "20240515091500.gkg.csv.zip"
    # F1: three fields, archive URL in field 2, junk in field 3
    with tempfile.TemporaryDirectory() as d:
        m = os.path.join(d, "master.txt")
        with open(m, "w") as f:
            f.write("123 " + H + N + " junk\n")                       # malformed, in window
            f.write("124 " + H + "20240515091600.gkg.csv.zip junk\n")  # malformed, in window
            f.write("125 " + H + "20230101000000.gkg.csv.zip junk\n")  # malformed, OUT of window
            f.write("126 d41d8cd98f00b204e9800998ecf8427e " + H + "20240515091700.gkg.csv.zip\n")  # valid
            f.write("\n127 abc " + H + "notes.txt\n")                  # blank + unrelated
        sk = []
        files = G.list_files([(m, "english")], "20240515000000", "20240515235959", sk)
        check("959y F1: a 3-field record with the archive in field 2 is unresolved (both listed)",
              sorted(sk) == ["20240515091500.gkg.csv.zip", "20240515091600.gkg.csv.zip"], str(sk))
        check("959y F1: it is not scheduled", all(not u.endswith(N) for u, _ in files), str(files))
        check("959y F1: the valid record, the out-of-window, blank and unrelated records stay valid and silent",
              [u.rsplit("/", 1)[-1] for u, _ in files] == ["20240515091700.gkg.csv.zip"], str(files))
    # F2: --out resolved
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        os.makedirs(os.path.join(d, "real_out"))
        os.symlink(os.path.join(d, "real_out"), os.path.join(d, "out_link"))
        st = os.path.join(d, "st")
        lex = os.path.join(d, "x", "..", "out_link")     # not even normalised
        os.makedirs(os.path.join(d, "x"))
        _, _, r = _urls_run(st, None, [], lambda u: b"", out_arg=lex)
        check("959y F2: run_fetch binds a.out to the resolved directory", r.out == os.path.join(d, "real_out"), r.out)
        cfg = json.load(open(os.path.join(st, "config.json")))
        check("959y F2: the saved config names the resolved out", cfg["out"] == os.path.join(d, "real_out"), str(cfg))
        # compatibility: an older config that names the lexical symlink path
        cfg["out"] = os.path.join(d, "out_link")
        json.dump(cfg, open(os.path.join(st, "config.json"), "w"))
        msg = None
        try:
            _urls_run(st, None, [], lambda u: b"", out_arg=os.path.join(d, "out_link"))
        except SystemExit as e:
            msg = str(e)
        check("959y F2: a saved config whose out resolves to the same directory is still accepted", msg is None, str(msg))
        os.makedirs(os.path.join(d, "other_out"))
        msg = None
        try:
            _urls_run(st, None, [], lambda u: b"", out_arg=os.path.join(d, "other_out"))
        except SystemExit as e:
            msg = str(e)
        check("959y F2: a genuinely different out is still refused", msg is not None and "mismatch" in msg, str(msg))
    # F3: absent bound to basename AND effective URL
    def nf(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        u1 = "https://data.gdeltproject.org/gdeltv2/" + N
        u2 = "https://data.gdeltproject.org/gdeltv2/alt/" + N
        _, f1, _ = _urls_run(st, out, [u1], nf)
        _, f2, _ = _urls_run(st, out, [u1], nf)
        check("959y F3: the same name at the same effective URL stays suppressed", f1 == [u1] and f2 == [], str((f1, f2)))
        _, f3, _ = _urls_run(st, out, ["http://data.gdeltproject.org/gdeltv2/" + N], nf)
        check("959y F3: http and https forms of the same URL are the same effective URL", f3 == [], str(f3))
        _, f4, _ = _urls_run(st, out, [u2], nf)
        check("959y F3: the same basename at a different effective URL is attempted", f4 == [u2], str(f4))
        _, f5, _ = _urls_run(st, out, [u2], nf)
        check("959y F3: and once it 404s too, that pair is suppressed", f5 == [], str(f5))
        names_txt = open(os.path.join(st, "absent.txt")).read().split()
        check("959y F3: absent.txt stays names only", names_txt == [N], str(names_txt))
        # legacy: name in absent.txt without any url binding is retried once
        os.remove(os.path.join(st, "absent_urls.txt"))
        _, f6, _ = _urls_run(st, out, [u1], nf)
        check("959y F3: a legacy name-only absent record is retried (no url binding)", f6 == [u1], str(f6))


def test_959y_f12_redirects():
    import urllib.error
    import urllib.request
    G = load("gdelt_gkg_filter_y12", "gdelt_gkg_filter.py")
    h = G._ApprovedRedirects("data.gdeltproject.org")
    rq = urllib.request.Request("https://data.gdeltproject.org/a.zip")
    def hop(u):
        try:
            h.redirect_request(rq, io.BytesIO(b""), 302, "Found", {}, u)
            return "followed"
        except urllib.error.HTTPError:
            return "refused"
    # 959ae-3: both negative hops use the SAME archive name (a.zip), so only the
    # scheme/host check can refuse them; the different-name case is separate below.
    check("959y F12: an http hop on the approved host is refused", hop("http://data.gdeltproject.org/a.zip") == "refused")
    check("959y F12: an https hop to another host is refused", hop("https://evil.example/a.zip") == "refused")
    check("959y F12: an https same-name hop on the approved host is followed", hop("https://data.gdeltproject.org/alt/a.zip") == "followed")
    check("959ad-1: an https hop to a DIFFERENT archive name on the approved host is refused", hop("https://data.gdeltproject.org/b.zip") == "refused")
    check("959ad-1: a same-name hop with a query is followed, a different name with the same query is refused",
          hop("https://data.gdeltproject.org/alt/a.zip?x=1") == "followed" and hop("https://data.gdeltproject.org/b.zip?x=1") == "refused")
    # the fetch seam: a replaced urlopen reporting a foreign final URL is refused
    class R:
        def __init__(self, u): self.u = u
        def geturl(self): return self.u
        def read(self, n=-1): return b""
        def close(self): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
    orig = G.urlopen
    try:
        G.urlopen = lambda req, timeout=None: R("https://evil.example/x")
        try:
            G.fetch("https://data.gdeltproject.org/gdeltv2/20240515091500.gkg.csv.zip", 5); out = "fetched"
        except urllib.error.HTTPError as e:
            out = "refused" if "disallowed URL" in str(e.reason) else "wrong reason: %s" % e.reason
        except Exception as e:
            out = "unrelated %s" % type(e).__name__
    finally:
        G.urlopen = orig
    check("959y F12: fetch refuses a response whose final URL is off the approved host", out == "refused", out)
    try:
        G.urlopen = lambda req, timeout=None: R("http://data.gdeltproject.org/x")
        try:
            G.fetch("https://data.gdeltproject.org/gdeltv2/20240515091500.gkg.csv.zip", 5); out = "fetched"
        except urllib.error.HTTPError as e:
            out = "refused" if "disallowed URL" in str(e.reason) else "wrong reason: %s" % e.reason
        except Exception as e:
            out = "unrelated %s" % type(e).__name__
    finally:
        G.urlopen = orig
    check("959y F12: fetch refuses a final URL downgraded to http on the approved host", out == "refused", out)
    # 959z N3: an approved HTTPS final URL through the same substituted opener is returned
    class Ok(R):
        def read(self, n=-1):
            # a real response returns EOF (b"") after the body
            if getattr(self, "_eof", False):
                return b""
            self._eof = True
            return b"BODY"
    try:
        G.urlopen = lambda req, timeout=None: Ok("https://data.gdeltproject.org/gdeltv2/alt/20240515091500.gkg.csv.zip")
        got = G.fetch("https://data.gdeltproject.org/gdeltv2/20240515091500.gkg.csv.zip", 5)
    finally:
        G.urlopen = orig
    check("959z N3: an approved HTTPS final URL returns the body", got == b"BODY", repr(got))


def test_959z_filter_n1_n2():
    import re
    import urllib.error
    N = "20240515091500.gkg.csv.zip"
    A_ = "https://data.gdeltproject.org/gdeltv2/" + N
    B_ = "https://data.gdeltproject.org/gdeltv2/alt/" + N
    def nf(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    # N1: follow the documented rebind literally (delete the files the refusal names)
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _urls_run(st, out, [A_], nf)
        cfg = os.path.join(st, "config.json")
        c = json.load(open(cfg)); c["start"] = "19990101"; json.dump(c, open(cfg, "w"))
        try:
            _urls_run(st, out, [A_], nf)
            msg = ""
        except SystemExit as e:
            msg = str(e.code)
        named = set(re.findall(r"([A-Za-z_]+\.(?:txt|json|jsonl))", msg))
        check("959z N1: the company mismatch refusal names absent_urls.txt", "absent_urls.txt" in named, msg)
        with open(cfg, "w") as f:
            f.write("{not json")
        try:
            _urls_run(st, out, [A_], nf)
            msg2 = ""
        except SystemExit as e:
            msg2 = str(e.code)
        check("959z N1: the company unreadable-config refusal names absent_urls.txt", "absent_urls.txt" in msg2, msg2)
        for fn in named:
            pth = os.path.join(st, fn)
            if fn != "matches.jsonl" and os.path.exists(pth):
                os.remove(pth)
        _, f2, _ = _urls_run(st, out, [B_], nf)
        check("959z N1: after the rebind a 404 at B is attempted and recorded", f2 == [B_], str(f2))
        _, f3, _ = _urls_run(st, out, [A_], lambda u: b"")
        check("959z N1: re-listing A after the rebind is NOT suppressed by a stale (name, A) binding", f3 == [A_], str(f3))
    src = open(G.__file__, encoding="utf-8").read()
    check("959z N1: the macro refusals and the docstring name absent_urls.txt too",
          "macro_done.txt, absent.txt, transient" not in src and "macro_done.txt, absent.txt and transient" not in src
          and src.count("macro_done.txt, macro_done.txt.unreconciled, absent.txt, absent_urls.txt") == 2 and "absent.txt + absent_urls.txt" in G.__doc__)
    # N2: one normalisation for eff_url, fetch and the absence lookup
    check("959z N2: eff_url upgrades HTTP:// and lowercases HTTPS://",
          G.eff_url("HTTP://h/x") == "https://h/x" and G.eff_url("Http://h/x") == "https://h/x"
          and G.eff_url("HTTPS://h/x") == "https://h/x" and G.eff_url("https://h/x") == "https://h/x"
          and G.eff_url("ftp://h/x") == "ftp://h/x")
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        up = "HTTP://data.gdeltproject.org/gdeltv2/" + N
        _, f1, _ = _urls_run(st, out, [up], nf)
        _, f2, _ = _urls_run(st, out, [A_], nf)
        check("959z N2: after a 404 on HTTP://, the equivalent https:// listing is suppressed", f1 == [up] and f2 == [], str((f1, f2)))
        _, f3, _ = _urls_run(st, out, [B_], nf)
        check("959z N2: a genuinely different effective URL is still retried", f3 == [B_], str(f3))
    seen = []
    orig = G.urlopen
    class R2:
        def geturl(self): return "https://data.gdeltproject.org/gdeltv2/alt/" + "20240515091500.gkg.csv.zip"
        def read(self, n=-1):
            # a real response returns EOF (b"") after the body
            if getattr(self, "_eof", False):
                return b""
            self._eof = True
            return b"X"
        def close(self): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
    try:
        G.urlopen = lambda req, timeout=None: (seen.append(req.full_url), R2())[1]
        G.fetch("HTTP://data.gdeltproject.org/gdeltv2/" + N, 5)
        G.fetch("HTTPS://data.gdeltproject.org/gdeltv2/" + N, 5)
    finally:
        G.urlopen = orig
    check("959z N2: fetch requests the normalised https URL for HTTP:// and HTTPS://",
          seen == [A_, A_], str(seen))


def test_959aa_filter_n1_n2_n3():
    H = "http://data.gdeltproject.org/gdeltv2/"
    A_, B_ = "20240515091500.gkg.csv.zip", "20240515091600.gkg.csv.zip"
    W0, W1 = "20240515000000", "20240515235959"
    # N1: [archiveURL, size, unrelatedPath] has three fields, so the old field-2-only check missed it
    with tempfile.TemporaryDirectory() as d:
        m = os.path.join(d, "master.txt")
        with open(m, "w") as f:
            f.write(H + A_ + " 123 /unrelated/path.txt\n")                       # in-window archive misplaced in field 1
            f.write("124 " + H + B_ + " /unrelated/path.txt\n")                  # in-window archive misplaced in field 2
            f.write(H + "20230101000000.gkg.csv.zip 125 /x/y.txt\n")             # out of window: stays valid and silent
            f.write("126 d41d8cd98f00b204e9800998ecf8427e " + H + "20240515091700.gkg.csv.zip\n")  # valid
            f.write("\n127 abc " + H + "notes.txt\n")                           # blank and unrelated
        sk = []
        files = G.list_files([(m, "english")], W0, W1, sk)
        check("959aa N1: an in-window archive in field 1 of a 3-field record is unresolved", A_ in sk, str(sk))
        check("959aa N1: an in-window archive in field 2 is still unresolved", B_ in sk and len(sk) == 2, str(sk))
        check("959aa N1: the valid, out-of-window, blank and unrelated records stay valid and silent",
              [G.url_name(u) for u, _ in files] == ["20240515091700.gkg.csv.zip"], str(files))
        a = type("R", (), {})()
        a.master, a.master_translation, a.start, a.end, a.offline = m, None, W0, W1, True
        a.state, a.out = os.path.join(d, "st"), os.path.join(d, "out")
        a.aliases, a.workers, a.budget_seconds = ALIASES_CSV, 1, 0
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_fetch(a)
            code = None
        except SystemExit as e:
            code = str(e.code)
        check("959aa N1: the offline gate fires for the misplaced record", code is not None and "could not be resolved" in code, str(code))
        # 959ac-3: the gate must fire BECAUSE both misplaced entries were captured
        # (not merely because something was unresolved): both names are in the message.
        check("959ac-3: the offline refusal names BOTH misplaced entries",
              code is not None and A_ in code and B_ in code, str(code))
    # N2: identity comes from the parsed path; a fragment cannot rename an archive
    with tempfile.TemporaryDirectory() as d:
        m = os.path.join(d, "master.txt")
        with open(m, "w") as f:
            f.write("123 d41d8cd98f00b204e9800998ecf8427e " + H + A_ + "#/" + B_ + "\n")   # fragment names B, path is A
            f.write("124 d41d8cd98f00b204e9800998ecf8427e " + H + B_ + "\n")               # plain URL for B
        sk = []
        files = G.list_files([(m, "english")], W0, W1, sk)
        check("959aa N2: the fragment URL is unresolved under the path identity (A), not scheduled",
              sk == [A_] and all("#" not in u for u, _ in files), str((sk, files)))
        check("959aa N2: a plain URL for B stays valid and is filed under B",
              [(u, G.url_name(u)) for u, _ in files] == [(H + B_, B_)], str(files))
    check("959aa N2: url_name uses the path, not the text after the last slash",
          G.url_name(H + A_ + "#/" + B_) == A_ and G.url_name(H + A_ + "?x=/" + B_) == A_ and G.url_name(H + A_) == A_)
    # N3: a legacy symlink binding with completed files needs explicit migration
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        real_out = os.path.join(d, "outB")
        os.makedirs(real_out)
        link = os.path.join(d, "link")
        os.symlink(real_out, link)
        marks = os.path.join(d, "done.txt")
        legacy = {"out": link, "start": "20240515000000"}
        with contextlib.redirect_stdout(io.StringIO()):
            ok_empty = G._rebind_out(legacy, marks, "state config")
        check("959aa N3: with no completed files a legacy symlink binding resolves as before",
              ok_empty == {"out": real_out, "start": "20240515000000"}, str(ok_empty))
        open(marks, "w").write("20240515090000.gkg.csv.zip\n")
        import io as _io, contextlib as _cl
        _ob = _io.StringIO()
        try:
            with _cl.redirect_stdout(_ob):
                G._rebind_out(legacy, marks, "state config")
            msg = None
        except SystemExit as e:
            msg = str(e.code)
        check("959av f164: the symlink-binding migration refusal prints the distinct migration marker on its own line",
              "gkg-filter-migration-refusal" in _ob.getvalue().split("\n"), repr(_ob.getvalue()))
        _ob2 = _io.StringIO()
        with _cl.redirect_stdout(_ob2):
            G._rebind_out({"out": real_out, "start": "x"}, marks, "state config")
        check("959av f164: a canonical binding (no refusal) prints no marker", _ob2.getvalue() == "", repr(_ob2.getvalue()))
        check("959aa N3: completed files plus a legacy symlink binding require explicit migration",
              msg is not None and "explicit migration required" in msg and real_out in msg, str(msg))
        check("959aa N3: a canonical saved out resumes unchanged even with completed files",
              G._rebind_out({"out": real_out, "start": "x"}, marks, "state config") == {"out": real_out, "start": "x"})
        try:
            G._rebind_out(legacy, marks, "macro state config")
            msg2 = None
        except SystemExit as e:
            msg2 = str(e.code)
        check("959aa N3: the macro config is refused the same way and says so", msg2 is not None and msg2.startswith("macro state config"), str(msg2))
        # end to end through run_fetch: saved config binds out via the link, --out is the real dir
        st = os.path.join(d, "st")
        os.makedirs(st)
        sha = __import__("hashlib").sha256(open(ALIASES_CSV, "rb").read()).hexdigest()
        json.dump({"aliases_sha256": sha, "start": "20240515000000", "end": "20240515999999", "out": link},
                  open(os.path.join(st, "config.json"), "w"))
        open(os.path.join(st, "done.txt"), "w").write("20240515090000.gkg.csv.zip\n")
        try:
            _run_fetch_with(st, real_out, ["20240515090000"], lambda u: b"")
            code = None
        except SystemExit as e:
            code = str(e.code)
        check("959aa N3: run_fetch refuses the symlink binding with done files and names the migration",
              code is not None and "explicit migration required" in code, str(code))
        os.remove(os.path.join(st, "done.txt"))
        try:
            _run_fetch_with(st, real_out, ["20240515090000"], lambda u: b"")
            code = None
        except SystemExit as e:
            code = str(e.code)
        check("959aa N3: with no done files the same legacy binding resumes", code is None, str(code))


def test_959ac_filter_1_2():
    # 1: the ValueError fallback strips the query and fragment
    nm = "20240515091500.gkg.csv.zip"
    check("959ac-1: url_name of an urlsplit-rejected URL drops the query", G.url_name("http://[bad/gdeltv2/" + nm + "?download=1") == nm)
    check("959ac-1: ... and the fragment", G.url_name("http://[bad/gdeltv2/" + nm + "#x") == nm)
    check("959ac-1: ... and a plain rejected URL is unchanged", G.url_name("http://[bad/gdeltv2/" + nm) == nm)
    # 2: an accepted legacy symlink binding is persisted in canonical form, both channels
    with tempfile.TemporaryDirectory() as d:
        real = os.path.realpath(d)
        m = os.path.join(real, "master.txt"); open(m, "w").write("1 aa http://data.gdeltproject.org/gdeltv2/20230101000000.gkg.csv.zip\n")
        def args(out, st):
            a = type("R", (), {})()
            a.master, a.master_translation, a.start, a.end, a.offline = m, None, "20240515000000", "20240515235959", True
            a.state, a.out = st, out
            a.aliases, a.workers, a.budget_seconds = ALIASES_CSV, 1, 0
            a.themes = THEMES_CSV   # 959ad-N2: the macro channel is bound too
            return a
        out, st = os.path.join(real, "out"), os.path.join(real, "st")
        os.makedirs(out)
        with contextlib.redirect_stdout(io.StringIO()):
            G.run_fetch(args(out, st))
        cp = os.path.join(st, "config.json")
        cfg = json.load(open(cp))
        link = os.path.join(real, "lnk"); os.symlink(out, link)
        mp = os.path.join(st, "macro_config.json")
        mcfg = json.load(open(mp))
        json.dump(dict(cfg, out=link), open(cp, "w"))
        json.dump(dict(mcfg, out=link), open(mp, "w"))
        with contextlib.redirect_stdout(io.StringIO()):
            G.run_fetch(args(out, st))
        check("959ac-2: the accepted legacy symlink binding is rewritten to the canonical out", json.load(open(cp)).get("out") == cfg["out"] != link, str(json.load(open(cp))))
        check("959ad-N2: the macro channel's legacy symlink binding is rewritten too",
              json.load(open(mp)).get("out") == mcfg["out"] != link, str(json.load(open(mp))))

def test_959ad_filter():
    import urllib.error
    # 959-1 (final-URL seam): a different archive name is a transient HTTPError, a same-name relocation passes
    N = "20240515091500.gkg.csv.zip"
    class R:
        def __init__(self, u): self.u = u
        def geturl(self): return self.u
        def read(self, n=-1):
            # a real response returns EOF (b"") after the body
            if getattr(self, "_eof", False):
                return b""
            self._eof = True
            return b"B"
        def close(self): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
    orig = G.urlopen
    try:
        G.urlopen = lambda req, timeout=None: R("https://data.gdeltproject.org/gdeltv2/20240515091600.gkg.csv.zip")
        try:
            G.fetch("https://data.gdeltproject.org/gdeltv2/" + N, 5); out = "fetched"
        except urllib.error.HTTPError as e:
            out = "refused:%s" % e.code if "different archive" in str(e.reason) else "other"
        check("959ad-1: a final URL naming another archive is refused as an HTTPError that is not 404", out == "refused:0", out)
    finally:
        G.urlopen = orig
    # 959-2: a pre-existing directory under a search-only parent does not exit 75 on its parent sync
    with tempfile.TemporaryDirectory() as d:
        existing = os.path.join(d, "a", "b"); os.makedirs(existing)
        o_fs = G.fsync_dir
        parent = os.path.dirname(existing)
        def fs_deny(path):
            if os.path.abspath(path) == parent:
                raise PermissionError("search-only")
            return o_fs(path)
        G.fsync_dir = fs_deny
        try:
            try:
                G.makedirs_durable(existing); ok = True
            except PermissionError:
                ok = False
            check("959ad-2: a pre-existing directory tolerates a denied parent sync", ok)
            new = os.path.join(d, "a", "b", "c")
            def fs_deny2(path):
                if os.path.abspath(path) == os.path.dirname(new):
                    raise PermissionError("search-only")
                return o_fs(path)
            G.fsync_dir = fs_deny2
            try:
                G.makedirs_durable(new); ok2 = True
            except PermissionError:
                ok2 = False
            check("959ad-2: a directory this job created still fails hard when its parent sync is denied", not ok2)
        finally:
            G.fsync_dir = o_fs
    # 959-N1: the offline run reaches no fetch
    with tempfile.TemporaryDirectory() as d:
        m = os.path.join(d, "master.txt")
        with open(m, "w") as f:
            f.write("1 aa http://data.gdeltproject.org/gdeltv2/20240515091700.gkg.csv.zip\n")
            f.write("2 bb http://data.gdeltproject.org/gdeltv2/20240515091500.gkg.csv.zip 3\n")
            f.write("124 http://data.gdeltproject.org/gdeltv2/20240515091600.gkg.csv.zip /unrelated/path.txt\n")
        a = type("R", (), {})()
        a.master, a.master_translation, a.start, a.end, a.offline = m, None, "20240515000000", "20240515235959", True
        a.state, a.out = os.path.join(d, "st"), os.path.join(d, "out")
        a.aliases, a.workers, a.budget_seconds = ALIASES_CSV, 1, 0
        fetched = []
        o_fetch = G.fetch
        G.fetch = lambda url, timeout=90: fetched.append(url) or b""
        try:
            exit_msg = None
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    G.run_fetch(a)
            except SystemExit as e:
                exit_msg = str(e.code)
        finally:
            G.fetch = o_fetch
        check("959ad-N1: an offline run attempts no fetch", fetched == [], str(fetched))
        check("959ae-4: the offline run exits with the --offline refusal",
              exit_msg is not None and "--offline" in exit_msg and "refusing" in exit_msg, repr(exit_msg))

def test_959ae_filter():
    G = load("gdelt_gkg_filter_ae", "gdelt_gkg_filter.py")
    # 959ae-1: a directory left by a FAILED first call is never taken as pre-provisioned
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "a"))
        new = os.path.join(d, "a", "b", "c")
        o_fs = G.fsync_dir
        def deny(path):
            if os.path.abspath(path) == os.path.join(d, "a"):
                raise PermissionError("search-only")
            return o_fs(path)
        G.fsync_dir = deny
        res = []
        try:
            for _ in range(2):
                try:
                    G.makedirs_durable(new); res.append("ok")
                except PermissionError:
                    res.append("denied")
        finally:
            G.fsync_dir = o_fs
        check("959ae-1: the first call fails and the retry fails too (not success on a left-over directory)",
              res == ["denied", "denied"], str(res))
        check("959ae-1: the failed first call left no directory behind", not os.path.exists(os.path.join(d, "a", "b")))
        G.makedirs_durable(new)
        check("959ae-1: with the parent syncable the directory is created", os.path.isdir(new))
    # 959ae-2: an unterminated partial record is not a completed mark
    with tempfile.TemporaryDirectory() as d:
        def marks(txt):
            p = os.path.join(d, "m.txt")
            open(p, "w").write(txt)
            return G._has_marks(p)
        check("959ae-2: an unterminated partial tail alone is not a mark", marks("20240515091700.gkg.cs") is False)
        check("959ae-2: a terminated record counts", marks("20240515091700.gkg.csv.zip\n") is True)
        check("959ae-2: a terminated record plus a partial tail counts", marks("a.zip\nb.z") is True)
        check("959ae-2: blank terminated lines do not count", marks("\n  \n") is False)
        check("959ae-2: an empty file is not a mark", marks("") is False)
        check("959ae-2: a missing file is not a mark", G._has_marks(os.path.join(d, "none")) is False)
        # 959as-1: a lone CR without LF is a partial record (bytes, not text-mode translation);
        # a complete CRLF record counts
        def marks_b(b):
            p = os.path.join(d, "mb.txt")
            open(p, "wb").write(b)
            return G._has_marks(p)
        check("959as-1: a basename followed by CR without LF is not a mark", marks_b(b"20240515091700.gkg.csv.zip\r") is False)
        check("959as-1: a complete CRLF record counts", marks_b(b"20240515091700.gkg.csv.zip\r\n") is True)
        check("959as-1: a CRLF record plus a final CR-only fragment counts", marks_b(b"a.zip\r\nb.zip\r") is True)
        check("959as-1: a CRLF record that is only blank is not a mark", marks_b(b"\r\n \r\n") is False)


def test_959ab_filter_a_b():
    H = "http://data.gdeltproject.org/gdeltv2/"
    W0, W1 = "20240515000000", "20240515235959"
    A_, B_ = "20240515091500.gkg.csv.zip", "20240515091600.gkg.csv.zip"
    # A: a query-suffixed in-window archive URL is unfinished work in BOTH malformed-record scans
    with tempfile.TemporaryDirectory() as d:
        m = os.path.join(d, "master.txt")
        with open(m, "w") as f:
            f.write(H + A_ + "?download=1 123\n")                            # 2 fields: URL with a query, size only
            f.write(H + B_ + "?download=1 124 /unrelated/path.txt\n")        # 3 fields: the URL is misplaced in field 1
        sk = []
        G.list_files([(m, "english")], W0, W1, sk)
        check("959ab A: the 2-field scan counts a query-suffixed URL as unfinished", A_ in sk, str(sk))
        check("959ab A: the misplaced-field scan counts a query-suffixed URL as unfinished", B_ in sk and len(sk) == 2, str(sk))
        a = type("R", (), {})()
        a.master, a.master_translation, a.start, a.end, a.offline = m, None, W0, W1, True
        a.state, a.out = os.path.join(d, "st"), os.path.join(d, "out")
        a.aliases, a.workers, a.budget_seconds = ALIASES_CSV, 1, 0
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_fetch(a)
            code = None
        except SystemExit as e:
            code = str(e.code)
        check("959ab A: the offline gate refuses instead of exiting with unfinished=0",
              code is not None and "could not be resolved" in code, str(code))
    # B: only FileNotFoundError reads as "no marks"; any other OSError propagates under ck_setup (exit 75)
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        check("959ab B: a missing marks file reads as no marks", G._has_marks(os.path.join(d, "nope.txt")) is False)
        real_open = open
        def flaky(failing):
            seen = set()
            def fake(p, *a, **k):
                b = os.path.basename(str(p))
                if b in failing and b not in seen:
                    seen.add(b)
                    raise PermissionError(13, "transient")
                return real_open(p, *a, **k)
            return fake
        marks = os.path.join(d, "m.txt")
        real_open(marks, "w").write("x.gkg.csv.zip\n")
        G.open = flaky({"m.txt"})
        try:
            G._has_marks(marks)
            err = None
        except PermissionError as e:
            err = e
        finally:
            del G.open
        check("959ab B: a transient read failure propagates from _has_marks", err is not None)
        real_out = os.path.join(d, "outB")
        os.makedirs(real_out)
        link = os.path.join(d, "link")
        os.symlink(real_out, link)
        sha = __import__("hashlib").sha256(real_open(ALIASES_CSV, "rb").read()).hexdigest()
        t_sha = G.load_themes(THEMES_CSV)[4]
        def run(st, themes, failing):
            G.open = flaky(failing)
            orig = (G.list_files, G.fetch)
            G.list_files = lambda specs, s0, e0, skipped=None: []
            r = type("R", (), {})()
            r.state, r.out, r.start, r.end = st, real_out, "20240515", "20240515"
            r.aliases, r.master, r.master_translation = ALIASES_CSV, "m", None
            r.workers, r.budget_seconds = 1, 0
            if themes:
                r.themes = THEMES_CSV
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    G.run_fetch(r)
                return None
            except SystemExit as e:
                return e.code
            finally:
                del G.open
                G.list_files, G.fetch = orig
        st = os.path.join(d, "st1")
        os.makedirs(st)
        json.dump({"aliases_sha256": sha, "start": "20240515000000", "end": "20240515999999", "out": link},
                  real_open(os.path.join(st, "config.json"), "w"))
        real_open(os.path.join(st, "done.txt"), "w").write("20240515090000.gkg.csv.zip\n")
        code = run(st, False, {"done.txt"})
        check("959ab B: a transient done.txt failure on the state channel exits 75 (retryable), not a silent rebind", code == 75, str(code))
        code = run(st, False, set())
        check("959ab B: the same state with a readable done.txt still requires explicit migration",
              isinstance(code, str) and "explicit migration required" in code, str(code))
        st2 = os.path.join(d, "st2")
        os.makedirs(st2)
        json.dump({"themes_sha256": t_sha, "start": "20240515000000", "end": "20240515999999", "out": link},
                  real_open(os.path.join(st2, "macro_config.json"), "w"))
        real_open(os.path.join(st2, "macro_done.txt"), "w").write("20240515090000.gkg.csv.zip\n")
        code = run(st2, True, {"macro_done.txt"})
        check("959ab B: a transient macro_done.txt failure on the macro channel exits 75", code == 75, str(code))
        code = run(st2, True, set())
        check("959ab B: the macro channel with a readable macro_done.txt still requires explicit migration",
              isinstance(code, str) and "explicit migration required" in code, str(code))


def test_959ah_stat_failures_and_offline_refusal():
    """959ah-1/2: a stat failure is not a missing file or an empty ledger;
    959ah-3: --offline without a master is the named refusal, not argparse 2."""
    import zipfile as _zf
    # ah-1: reconcile_orphan_rows opens the file instead of trusting exists()/getsize()
    with tempfile.TemporaryDirectory() as d:
        mp = os.path.join(d, "matches.jsonl")
        with open(mp, "w") as f:
            f.write('{"file": "a"}\n{"file": "orphan"}\n')
        real_exists = os.path.exists
        os.path.exists = lambda p_, _r=real_exists: False if p_ == mp else _r(p_)   # a stat error reads as "missing"
        try:
            n = G.reconcile_orphan_rows(mp, {"a"})
        finally:
            os.path.exists = real_exists
        check("959ah-1: a stat failure does not skip the orphan cleanup", n == 1 and open(mp).read() == '{"file": "a"}\n', str(n))
        check("959ah-1: a really missing file is zero orphans", G.reconcile_orphan_rows(os.path.join(d, "nope.jsonl"), set()) == 0)
        check("959ah-1: an empty file is zero orphans", G.reconcile_orphan_rows(os.path.join(d, "e.jsonl") if open(os.path.join(d, "e.jsonl"), "w").close() is None else "", set()) == 0)
        os.mkdir(os.path.join(d, "dir.jsonl"))
        try:
            G.reconcile_orphan_rows(os.path.join(d, "dir.jsonl"), set()); raised = False
        except OSError:
            raised = True
        check("959ah-1: another I/O error reaches the caller", raised)
    # ah-2: the done ledger is read even when exists() lies; rows of done files survive
    zbuf = io.BytesIO()
    with _zf.ZipFile(zbuf, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zbuf.getvalue()
    names = ["20240515000000"]
    for chan in ("company", "macro"):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)   # 959ai-3: the stub must compare the RESOLVED state path run_fetch uses
            st, out = os.path.join(d, "st"), os.path.join(d, "out")
            os.makedirs(out)
            _run_fetch_with(st, out, names, lambda u: good, themes=THEMES_CSV)
            nm = "%s.gkg.csv.zip" % names[0]
            mfile = "matches.jsonl" if chan == "company" else "macro_matches.jsonl"
            dfile = "done.txt" if chan == "company" else "macro_done.txt"
            with open(os.path.join(out, mfile), "w") as f:
                f.write(json.dumps({"file": nm, "k": 1}) + "\n")
            donep = os.path.join(st, dfile)
            check("959ah-2 setup (%s): the ledger lists the file" % chan, nm in open(donep).read().split())
            real_exists = os.path.exists
            fired = []
            def _lying(p_, _r=real_exists, _d=donep):
                if p_ == _d:
                    fired.append(p_)
                    return False
                return _r(p_)
            os.path.exists = _lying
            try:
                _run_fetch_with(st, out, names, lambda u: good, themes=THEMES_CSV)
            finally:
                os.path.exists = real_exists
            # 959ap-body1: truncate_incomplete_tail used to ask exists() about the ledger,
            # which is what made this stub fire. It now opens the file directly, so the
            # run must not consult exists() for the ledger at all (the earlier "stub fired"
            # check encoded the old exists()-then-getsize behaviour).
            check("959ap-body1 (%s): the tail repair no longer consults exists() for the ledger" % chan, not fired, str(fired))
            check("959ah-2 (%s): rows of a file whose marker is on disk survive a stat failure" % chan,
                  json.loads(open(os.path.join(out, mfile)).read().strip())["k"] == 1, open(os.path.join(out, mfile)).read())
    # ah-3
    argv0 = sys.argv
    sys.argv = ["gdelt_gkg_filter.py", "--offline", "--aliases", ALIASES_CSV]
    try:
        G.main(); code = None
    except SystemExit as e:
        code = e.code
    finally:
        sys.argv = argv0
    check("959ah-3: --offline without a master is the named offline refusal (a message, not exit 2)",
          isinstance(code, str) and "--offline" in code and "refusing" in code, str(code))
    sys.argv = ["gdelt_gkg_filter.py", "--aliases", ALIASES_CSV]
    try:
        G.main(); code2 = None
    except SystemExit as e:
        code2 = e.code
    finally:
        sys.argv = argv0
    check("959ah-3: live mode without a master keeps the argparse error (exit 2)", code2 == 2, str(code2))


def test_959ai_filter():
    # ---- ai-1: one deadline over every read, EOF included ----
    _reads = []
    _buffered = []
    class _Resp:
        def __init__(self, script): self.script = list(script)
        def read1(self, k=-1):
            _reads.append(1)   # 959al-2: every read the code performs is counted
            return self.script.pop(0)()
        def read(self, k=-1):
            # 959as-4: a SEPARATE method. A fetch() that went back to buffered read() would
            # hit this one (recorded) instead of read1(), so the read1 counts below fail.
            _buffered.append(1)
            return self.script.pop(0)()
        def __enter__(self): return self
        def __exit__(self, *a): return False
    clock = [0.0]
    o_ua, o_mono, o_dl = G._urlopen_approved, G.time.monotonic, G.ARCHIVE_DEADLINE_S
    G.time.monotonic = lambda: clock[0]
    G.ARCHIVE_DEADLINE_S = 10
    url = "http://" + G.ALLOWED_HOST + "/gdeltv2/20240515000000.gkg.csv.zip"
    def run(script, open_cost=0):
        def opener(req, host, timeout):
            clock[0] += open_cost
            return _Resp(script)
        G._urlopen_approved = opener
        clock[0] = 0.0
        try:
            return G.fetch(url), None
        except TimeoutError as e:
            return None, str(e)
    try:
        def adv(n, data):
            def f():
                clock[0] += n
                return data
            return f
        data, err = run([adv(1, b"abc"), adv(1, b"")])
        check("959ai-1: a download inside the deadline succeeds", data == b"abc" and err is None, str((data, err)))
        data, err = run([adv(1, b"abc"), adv(20, b"")])
        check("959ai-1: an EOF read that arrives after the deadline is a TimeoutError, not accepted data",
              data is None and err and "deadline" in err, str((data, err)))
        data, err = run([adv(1, b"abc")] + [adv(1, b"x")] * 30)
        check("959ai-1: data that keeps arriving past the deadline is cut", data is None and err and "deadline" in err, str((data, err)))
        del _reads[:]
        data, err = run([adv(1, b"abc"), adv(0, b"")], open_cost=11)
        check("959ai-1: connection setup that used the whole deadline fails before any read", data is None and err and "deadline" in err, str((data, err)))
        check("959al-2: ZERO reads happen when the open itself consumed the deadline", _reads == [], str(_reads))
        del _reads[:]
        data, err = run([adv(1, b"abc"), adv(20, b"")])
        check("959al-2: the late-EOF case still reads, then checks the deadline after the reads", len(_reads) == 2 and data is None and err and "deadline" in err, str((_reads, data, err)))
        check("959as-4: every body read used read1(); the buffered read() was never called",
              _buffered == [] and len(_reads) == 2, str((_buffered, _reads)))
        seen_to = []
        G._urlopen_approved = lambda req, host, timeout: seen_to.append(timeout) or _Resp([adv(0, b"")])
        clock[0] = 0.0
        G.fetch(url, timeout=90)
        check("959ai-1: the open is bounded by the time left, not the per-read timeout", seen_to == [10], str(seen_to))
    finally:
        G._urlopen_approved, G.time.monotonic, G.ARCHIVE_DEADLINE_S = o_ua, o_mono, o_dl
    # ---- ai-2: only FileNotFoundError is "no config" ----
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zbuf.getvalue()
    names = ["20240515000000"]
    for chan, cfgname in (("company", "config.json"), ("macro", "macro_config.json")):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            st, out = os.path.join(d, "st"), os.path.join(d, "out")
            os.makedirs(out)
            _run_fetch_with(st, out, names, lambda u: good, themes=THEMES_CSV)
            cp = os.path.join(st, cfgname)
            saved = open(cp).read()
            bad = json.loads(saved); bad["start"] = "19990101000000"
            open(cp, "w").write(json.dumps(bad))
            tampered = open(cp).read()
            real_exists = os.path.exists
            fired = []
            def _lying(p_, _r=real_exists, _c=cp):
                if p_ == _c:
                    fired.append(1)
                    return False     # what os.path.exists returns when stat fails
                return _r(p_)
            os.path.exists = _lying
            try:
                code = None
                try:
                    _run_fetch_with(st, out, names, lambda u: good, themes=THEMES_CSV)
                except SystemExit as e:
                    code = e.code
            finally:
                os.path.exists = real_exists
            check("959ai-2 (%s): a config whose stat fails is still read and its mismatch refused, never taken as a fresh bind" % chan,
                  open(cp).read() == tampered and isinstance(code, str) and "mismatch" in code
                  and open(os.path.join(st, "done.txt")).read().split() == ["%s.gkg.csv.zip" % names[0]], str(code))
            os.remove(cp)
            # 959al-1: this step used to rebind fresh with the old done marker still in
            # place (the old test encoded that bug). The channel's done ledger lists a
            # completed archive, so a fresh bind is refused and nothing is rewritten.
            dl = os.path.join(st, "done.txt" if chan == "company" else "macro_done.txt")
            ledger = open(dl).read()
            code_al1 = None
            try:
                _run_fetch_with(st, out, names, lambda u: good, themes=THEMES_CSV)
            except SystemExit as e:
                code_al1 = e.code
            check("959al-1 (%s): a missing config with completed archives in the done ledger refuses a fresh bind" % chan,
                  isinstance(code_al1, str) and "completed archives" in code_al1 and not os.path.exists(cp)
                  and open(dl).read() == ledger, str(code_al1))
            # with the ledger gone (and the matches the marker produced) it is a truly fresh channel
            # 959am-3: a fresh-bind control needs a clean checkpoint: BOTH done
            # ledgers empty (whitespace only), not just the selected channel's.
            for _lg in ("done.txt", "macro_done.txt"):
                open(os.path.join(st, _lg), "w").write("\n  \n")
            _run_fetch_with(st, out, names, lambda u: good, themes=THEMES_CSV)
            check("959ai-2 (%s): a really missing config (FileNotFoundError) with no completed archives still binds fresh" % chan,
                  os.path.exists(cp), cfgname)


def test_959aj_filter():
    import urllib.error
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    # am-4 / am-9: a 404 after a SAME-HOST, SAME-NAME relocation is a retryable
    # attempt: the first run reports one unfinished archive and no absence record.
    def moved(url):
        raise urllib.error.HTTPError("http://x/moved/a.gkg.csv.zip", 404, "Not Found", None, None)
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        stdout, _ = _run_fetch_with(st, out, ["a"], moved)
        check("959am-9: a redirected 404 leaves exactly one unfinished archive and no absence",
              "gkg-filter-status unfinished=1 absent=0" in stdout, stdout)
        check("959am-9: no permanent absence binding is written for a redirected 404",
              open(os.path.join(st, "absent.txt")).read() == ""
              and open(os.path.join(st, "absent_urls.txt")).read() == "")
        check("959am-9: the redirected 404 is a recorded transient attempt (scheduling penalty)",
              open(os.path.join(st, "transient.txt")).read().split() == ["a.gkg.csv.zip"])
        # the archive becomes available: a resume processes it
        _, fetched = _run_fetch_with(st, out, ["a"], lambda u: good)
        check("959am-4: the resume retries the listed URL and completes the archive",
              fetched == ["a.gkg.csv.zip"] and open(os.path.join(st, "done.txt")).read().split() == ["a.gkg.csv.zip"], str(fetched))
    # 959as-5: the same relocation through the REAL fetch() and the approved-redirect handler:
    # same-name HTTPS URLs on G.ALLOWED_HOST; the transport stub passes the relocation through
    # _ApprovedRedirects (which must approve it) and then returns the target's 404.
    approved = []
    def moved_transport(req, host, timeout):
        newurl = "https://%s/moved/%s" % (G.ALLOWED_HOST, req.full_url.rsplit("/", 1)[-1])
        try:
            _nr = G._ApprovedRedirects(host).redirect_request(req, None, 301, "Moved", {}, newurl)
            # 959ax ax-7: an approved hop must yield a real follow-up Request for the new URL
            if not isinstance(_nr, urllib.request.Request) or _nr.full_url != newurl:
                raise AssertionError("approved redirect did not return a Request for %s: %r" % (newurl, _nr))
            approved.append(newurl)
        except urllib.error.HTTPError as e:
            raise urllib.error.HTTPError(newurl, 599, "relocation was refused: %s" % e.msg, None, None)
        raise urllib.error.HTTPError(newurl, 404, "Not Found", None, None)
    o_ua = G._urlopen_approved
    G._urlopen_approved = moved_transport
    try:
        with tempfile.TemporaryDirectory() as d:
            st, out = os.path.join(d, "st"), os.path.join(d, "out")
            os.makedirs(out)
            ufmt = "https://" + G.ALLOWED_HOST + "/gdeltv2/%s.gkg.csv.zip"
            stdout, _ = _run_fetch_with(st, out, ["a"], None, url_fmt=ufmt, real_fetch=True)
            check("959as-5: the approved same-name HTTPS relocation was accepted by _ApprovedRedirects",
                  len(approved) == 1, str(approved))
            check("959as-5: a 404 after an approved relocation leaves one unfinished archive and no absence",
                  "gkg-filter-status unfinished=1 absent=0" in stdout
                  and open(os.path.join(st, "absent.txt")).read() == "", stdout)
            check("959as-5: and it is a recorded transient attempt",
                  open(os.path.join(st, "transient.txt")).read().split() == ["a.gkg.csv.zip"])
    finally:
        G._urlopen_approved = o_ua
    # 959ax ax-5: A -> B -> A then 404 at A: the final URL equals the listed URL but a redirect was
    # followed, so it is a retryable attempt, never a permanent absence.
    class _LoopOpener:
        def __init__(self, handler):
            self.h = handler
        def open(self, req, timeout=None):
            a_ = req.full_url
            b_ = "https://%s/moved/%s" % (G.ALLOWED_HOST, a_.rsplit("/", 1)[-1])
            r1 = self.h.redirect_request(req, None, 301, "Moved", {}, b_)
            self.h.redirect_request(r1, None, 301, "Moved", {}, a_)
            raise urllib.error.HTTPError(a_, 404, "Not Found", None, None)
    o_bo = G.build_opener
    G.build_opener = lambda *hs: _LoopOpener(hs[0])
    try:
        with tempfile.TemporaryDirectory() as d:
            st, out = os.path.join(d, "st"), os.path.join(d, "out")
            os.makedirs(out)
            ufmt = "https://" + G.ALLOWED_HOST + "/gdeltv2/%s.gkg.csv.zip"
            stdout, _ = _run_fetch_with(st, out, ["a"], None, url_fmt=ufmt, real_fetch=True)
            check("959ax ax-5: a 404 after an A-to-B-to-A redirect chain is one unfinished archive, no absence",
                  "gkg-filter-status unfinished=1 absent=0" in stdout and open(os.path.join(st, "absent.txt")).read() == "", stdout)
            check("959ax ax-5: no absence binding is written and the attempt is recorded transient",
                  open(os.path.join(st, "absent_urls.txt")).read() == ""
                  and open(os.path.join(st, "transient.txt")).read().split() == ["a.gkg.csv.zip"])
    finally:
        G.build_opener = o_bo
    # a DIRECT 404 (answered at the listed URL) stays a permanent absence binding
    def direct(url):
        raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        stdout, _ = _run_fetch_with(st, out, ["a"], direct)
        check("959am-9: a direct 404 is still an absence", "unfinished=0 absent=1" in stdout, stdout)
        check("959am-9: a direct 404 binds the name to the listed URL",
              open(os.path.join(st, "absent_urls.txt")).read().split() == ["a.gkg.csv.zip", "https://x/a.gkg.csv.zip"],
              open(os.path.join(st, "absent_urls.txt")).read())
        _, fetched = _run_fetch_with(st, out, ["a"], direct)
        check("959am-9: the direct 404 is skipped on resume", fetched == [], str(fetched))


def test_959am_stream_binding():
    # am-1: a completed basename is bound to its stream; another stream's archive
    # with the same basename must not be skipped on the first stream's done mark.
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        check("959am-1: the completion is bound to its stream",
              open(os.path.join(st, "done_streams.txt")).read().split() == ["n1.gkg.csv.zip", "english"])
        _, fetched = _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        check("959am-1: a resume with the same archive and stream still skips it", fetched == [], str(fetched))
        code = None
        try:
            _run_fetch_with(st, out, ["n1"], lambda u: good, stream="translation")
        except SystemExit as e:
            code = e.code
        check("959am-1: the same basename under another stream is refused, not skipped",
              isinstance(code, str) and "different stream" in code and "n1.gkg.csv.zip" in code, str(code))
        # legacy mark (no binding file). 959au au-2 changed this: with NO committed rows for the
        # archive nothing establishes its stream, so it is no longer bound to the listing's stream
        # (the old assertion here encoded that behaviour). Explicit migration is the way forward.
        os.remove(os.path.join(st, "done_streams.txt"))
        code = None
        _so = ""
        try:
            _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        except SystemExit as e:
            code = e.code
            _so = getattr(e, "stdout", "")
        check("959av av-11: the legacy-migration refusal prints its distinct marker on its own line",
              "gkg-filter-migration-refusal" in _so.split("\n"), repr(_so[-200:]))
        check("959au au-2: a legacy mark whose rows do not establish a stream is refused, not bound",
              isinstance(code, str) and "explicit migration" in code and "n1.gkg.csv.zip" in code
              and not os.path.exists(os.path.join(st, "done_streams.txt")), str(code))
        with open(os.path.join(st, "done_streams.txt"), "w") as _f:
            _f.write("n1.gkg.csv.zip english\n")
        _, fetched = _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        check("959am-1/au-2: after explicit migration the same checkpoint resumes under english", fetched == [])


def test_959au_2_legacy_stream_from_committed_rows():
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    name = "n1.gkg.csv.zip"
    def legacy(rows_by_file, macro_rows=(), macro_mark=True, raw_rows=b"", macro_raw=None):
        d = os.path.realpath(_mkd())
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        os.remove(os.path.join(st, "done_streams.txt"))
        with open(os.path.join(out, "matches.jsonl"), "w") as f:
            for fn, sm in rows_by_file:
                f.write(json.dumps({"file": fn, "stream": sm, "gkg_record_id": "x"}) + "\n")
            f.write("[]\nnot json\n")
        if raw_rows:
            with open(os.path.join(out, "matches.jsonl"), "ab") as f:
                f.write(raw_rows)
        if macro_rows:
            with open(os.path.join(out, "macro_matches.jsonl"), "w") as f:
                for fn, sm in macro_rows:
                    f.write(json.dumps({"file": fn, "stream": sm, "gkg_record_id": "m"}) + "\n")
            if macro_mark:     # 959av av-5: a committed macro row has its macro done mark
                with open(os.path.join(st, "macro_done.txt"), "w") as f:
                    f.write(name + "\n")
        if macro_raw is not None:
            with open(os.path.join(st, "macro_done.txt"), "wb") as f:
                f.write(macro_raw)
        return d, st, out
    _e_last = [None]
    def run(st, out, stream):
        try:
            return None, _run_fetch_with(st, out, ["n1"], lambda u: good, stream=stream)[1]
        except SystemExit as e:
            _e_last[0] = e
            return e.code, None
    # english rows + a translation listing: refused as a conflict, nothing bound
    d, st, out = legacy([(name, "english")])
    code, _ = run(st, out, "translation")
    check("959au au-2: rows establish english, a translation listing is refused",
          isinstance(code, str) and "stream english from committed rows" in code and not os.path.exists(os.path.join(st, "done_streams.txt")), str(code))
    # the same checkpoint under english resumes and is bound to english
    code, fetched = run(st, out, "english")
    check("959au au-2: a verified english checkpoint resumes under english and is bound",
          code is None and fetched == [] and open(os.path.join(st, "done_streams.txt")).read().split() == [name, "english"], str(code))
    # rows naming two streams: conflict, not silently bound
    d, st, out = legacy([(name, "english"), (name, "translation")])
    code, _ = run(st, out, "english")
    # 959ax ax-3 (existing check changed): several streams are migration-required (the migration
    # marker and the explicit-migration text), no longer the verified-mismatch refusal.
    check("959au au-2 / 959ax ax-3: rows naming several streams are migration-required, not a mismatch refusal",
          isinstance(code, str) and "explicit migration" in code and "different stream" not in code
          and "gkg-filter-migration-refusal" in getattr(_e_last[0], "stdout", ""), str(code))
    # rows of another archive establish nothing for this one
    d, st, out = legacy([("other.gkg.csv.zip", "english")])
    code, _ = run(st, out, "english")
    check("959au au-2: rows of a different archive do not establish the stream",
          isinstance(code, str) and "explicit migration" in code, str(code))
    # the macro channel's committed rows alone establish the stream too (no company rows)
    d, st, out = legacy([], macro_rows=[(name, "english")])
    code, _ = run(st, out, "translation")
    check("959au au-2: macro-only committed rows establish english, a translation listing is refused",
          isinstance(code, str) and "stream english from committed rows" in code, str(code))
    # 959av av-5 / av-2: the same macro row WITHOUT a macro done mark is not committed: explicit migration
    d, st, out = legacy([], macro_rows=[(name, "english")], macro_mark=False)
    code, _ = run(st, out, "translation")
    check("959av av-5: a macro row with no macro done mark does not establish the stream (explicit migration)",
          isinstance(code, str) and "explicit migration" in code and "committed from" not in code and "stream english from committed rows" not in code, str(code))
    code, _ = run(st, out, "english")
    check("959av av-2: the unmarked macro row does not bind the english listing either",
          isinstance(code, str) and "explicit migration" in code, str(code))
    # av-2: a macro row without its mark must not conflict with a committed company row of another stream
    d, st, out = legacy([(name, "translation")], macro_rows=[(name, "english")], macro_mark=False)
    code, _ = run(st, out, "translation")
    check("959av av-2: committed company row (translation) wins; the uncommitted macro row (english) causes no false conflict",
          code is None, str(code))
    # av-3: invalid UTF-8 record must not abort; a valid committed row elsewhere still establishes the stream
    d, st, out = legacy([], raw_rows=b'\xff\xfe{"file": "n1.gkg.csv.zip"}\n{"file": "n1.gkg.csv.zip", "stream": "eng\xffl"}\n' + (json.dumps({"file": name, "stream": "english"}) + "\n").encode())
    code, _ = run(st, out, "translation")
    # 959aw aw-1 (existing check changed): a complete invalid-UTF-8 record is now refused at resume
    # (retryable checkpoint failure, exit 75) before any stream decision, instead of being skipped
    check("959av av-3 / 959aw aw-1: a complete invalid-UTF-8 record is refused at resume with exit 75 (it was skipped before)",
          code == 75, str(code))
    # av-2: a company row with no company done mark (archive complete only in the macro channel) is not committed
    d, st, out = legacy([(name, "english")], macro_rows=[(name, "translation")])
    os.remove(os.path.join(st, "done.txt"))
    code, _ = run(st, out, "translation")
    check("959av av-2: an unmarked company row (english) does not conflict with the committed macro row (translation)",
          code is None, str(code))
    # av-4: a list- or dict-valued file must not raise TypeError
    d, st, out = legacy([], raw_rows=b'{"file": [], "stream": "english"}\n{"file": {"a": 1}, "stream": "english"}\n'
                        + (json.dumps({"file": name, "stream": "english"}) + "\n").encode())
    code, _ = run(st, out, "translation")
    check("959av av-4: unhashable file values are ignored, no TypeError, the valid row still counts",
          isinstance(code, str) and "stream english from committed rows" in code, str(code))
    # av-1: a trailing lone CR is not a completion mark; CRLF stays valid
    d, st, out = legacy([], macro_rows=[(name, "english")], macro_mark=False, macro_raw=(name + "\r").encode())
    os.remove(os.path.join(st, "done.txt"))
    code, _ = run(st, out, "translation")
    check("959av av-1: macro_done.txt ending 'N<CR>' with no LF is not a mark, so no stream is established from it",
          not (isinstance(code, str) and "stream english from committed rows" in code), str(code))
    d, st, out = legacy([], macro_rows=[(name, "english")], macro_mark=False, macro_raw=(name + "\r\n").encode())
    os.remove(os.path.join(st, "done.txt"))
    code, _ = run(st, out, "translation")
    check("959av av-1: macro_done.txt 'N<CR><LF>' is a valid mark and its macro row establishes english",
          isinstance(code, str) and "stream english from committed rows" in code, str(code))
    # 959ay F3: a final fragment cut inside a UTF-8 character is dropped before decoding (company-only resume);
    # the complete record before it stays a mark, and the file is left unchanged
    raw3 = (name + "\n").encode() + b"n2\xe2\x82"
    d, st, out = legacy([], macro_rows=[(name, "english")], macro_mark=False, macro_raw=raw3)
    os.remove(os.path.join(st, "done.txt"))
    code, _ = run(st, out, "translation")
    check("959ay F3: an incomplete macro marker cut inside a UTF-8 character does not stop the resume; the complete record still counts",
          isinstance(code, str) and "stream english from committed rows" in code and "UnicodeDecodeError" not in code, str(code))
    check("959ay F3: macro_done.txt is left unchanged", open(os.path.join(st, "macro_done.txt"), "rb").read() == raw3)
    d, st, out = legacy([], macro_rows=[(name, "english")], macro_mark=False, macro_raw=b"\xe2\x82")
    os.remove(os.path.join(st, "done.txt"))
    code, _ = run(st, out, "translation")
    check("959ay F3: a ledger holding only an undecodable fragment is no mark and does not raise (the unmarked macro row establishes no stream)",
          code is None, str(code))
    # 959ay F4: a migration-required archive together with a verified stream conflict still emits the
    # migration marker (the worker keeps the job open) and reports both; a conflict-only run keeps the generic refusal
    def two(rows):
        d2 = os.path.realpath(_mkd())
        st2, out2 = os.path.join(d2, "st"), os.path.join(d2, "out")
        os.makedirs(out2)
        _run_fetch_with(st2, out2, ["n1", "n2"], lambda u: good, stream="english")
        os.remove(os.path.join(st2, "done_streams.txt"))
        with open(os.path.join(out2, "matches.jsonl"), "w") as f:
            for fn, sm in rows:
                f.write(json.dumps({"file": fn, "stream": sm, "gkg_record_id": "x"}) + "\n")
        try:
            _run_fetch_with(st2, out2, ["n1", "n2"], lambda u: good, stream="translation")
            return None, ""
        except SystemExit as e:
            return e.code, getattr(e, "stdout", "")
    code, so = two([("n2.gkg.csv.zip", "english")])
    check("959ay F4: one unbound archive plus one verified conflict emits the migration marker on its own line",
          "gkg-filter-migration-refusal" in so.split("\n"), repr(so[-200:]))
    check("959ay F4: the refusal reports both conditions",
          isinstance(code, str) and "explicit migration" in code and "n2.gkg.csv.zip" in code and "stream english" in code and "n1.gkg.csv.zip" in code, str(code))
    code, so = two([("n1.gkg.csv.zip", "english"), ("n2.gkg.csv.zip", "english")])
    check("959ay F4: a conflict-only run keeps the generic refusal, no migration marker",
          isinstance(code, str) and "different stream" in code and "gkg-filter-migration-refusal" not in so.split("\n"), str(code) + repr(so[-200:]))
    # 959aw aw-4: a space-padded basename followed by LF is a mark with or without --themes
    for nm, raw in (("leading and trailing spaces", ("  " + name + "  \n").encode()), ("tab padding", ("\t" + name + "\t\n").encode())):
        d, st, out = legacy([], macro_rows=[(name, "english")], macro_mark=False, macro_raw=raw)
        os.remove(os.path.join(st, "done.txt"))
        code, _ = run(st, out, "translation")
        check("959aw aw-4: macro_done.txt with %s is a mark: its macro row establishes english" % nm,
              isinstance(code, str) and "stream english from committed rows" in code, str(code))
    d, st, out = legacy([], macro_rows=[(name, "english")], macro_mark=False, macro_raw=("  " + name + "  ").encode())
    os.remove(os.path.join(st, "done.txt"))
    code, _ = run(st, out, "translation")
    check("959aw aw-4: a padded record WITHOUT its LF is still an interrupted append, not a mark",
          not (isinstance(code, str) and "stream english from committed rows" in code), str(code))
    # translation rows + translation listing resumes under translation
    d, st, out = legacy([(name, "translation")])
    code, fetched = run(st, out, "translation")
    check("959au au-2: translation rows resume under translation", code is None and fetched == [], str(code))


def test_959ap_1_binding_follows_the_committing_stream():
    # ap-1: a binding with no done marker in either channel is not authoritative.
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        sp = os.path.join(st, "done_streams.txt")
        # simulate: English fsynced its binding and stopped before the done marker
        open(os.path.join(st, "done.txt"), "w").close()
        open(os.path.join(out, "matches.jsonl"), "w").close()
        check("959ap-1 setup: binding says english, no done marker", open(sp).read().split() == ["n1.gkg.csv.zip", "english"]
              and open(os.path.join(st, "done.txt")).read() == "")
        _, fetched = _run_fetch_with(st, out, ["n1"], lambda u: good, stream="translation")
        check("959ap-1: the translation run processes the archive (neither channel committed it)",
              fetched == ["n1.gkg.csv.zip"], str(fetched))
        check("959ap-1: the binding now names the committing stream (last line wins)",
              open(sp).read().split()[-2:] == ["n1.gkg.csv.zip", "translation"], open(sp).read())
        _, fetched = _run_fetch_with(st, out, ["n1"], lambda u: good, stream="translation")
        check("959ap-1: a translation resume skips its own completed archive, no refusal", fetched == [], str(fetched))
        code = None
        try:
            _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        except SystemExit as e:
            code = e.code
        check("959ap-1: an english run is refused once translation committed the archive",
              isinstance(code, str) and "different stream" in code, str(code))


def test_959aq_2_macro_ledger_guards_the_stream_without_themes():
    # aq-2: after a company-only rebuild macro_done.txt can be the only ledger marking an
    # archive complete; a themes-off run under another stream must still be refused, while
    # the company channel may rebuild from the saved stream.
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english", themes=THEMES_CSV)
        check("959aq-2 setup: the english themes run marked the archive in macro_done",
              open(os.path.join(st, "macro_done.txt")).read().split() == ["n1.gkg.csv.zip"])
        open(os.path.join(st, "done.txt"), "w").close()        # company ledger emptied (rebuild)
        open(os.path.join(out, "matches.jsonl"), "w").close()
        code = None
        try:
            _run_fetch_with(st, out, ["n1"], lambda u: good, stream="translation")
        except SystemExit as e:
            code = e.code
        check("959aq-2: a themes-off run under another stream is refused",
              isinstance(code, str) and "different stream" in code, str(code))
        _, fetched = _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        check("959aq-2: the company channel rebuilds from the saved stream (not refused, not skipped)",
              fetched == ["n1.gkg.csv.zip"], str(fetched))


def _company_line(out, rows, corrupt):
    """959aw aw-5: rows= and corrupt_lines_skipped= on the SAME company status line, anchored at the start
    of the line at rows= (the macro line begins macro_rows=, so it cannot satisfy this)."""
    import re
    return re.search(r"(?m)^rows=%d alias_rows=\d+ eg_domain_only=\d+ corrupt_lines_skipped=%d ->" % (rows, corrupt), out) is not None


def test_959aw_5_company_line_anchor():
    good = "rows=1 alias_rows=1 eg_domain_only=0 corrupt_lines_skipped=3 -> matches.csv + alias_hit_summary.csv\nmacro_rows=1 corrupt_lines_skipped=1 -> m.csv"
    dropped = "rows=0 alias_rows=0 eg_domain_only=0 corrupt_lines_skipped=3 -> matches.csv + alias_hit_summary.csv\nmacro_rows=1 corrupt_lines_skipped=1 -> m.csv"
    split = "rows=0 alias_rows=0 eg_domain_only=0 corrupt_lines_skipped=1 -> a\nmacro_rows=1 corrupt_lines_skipped=3 -> m.csv"
    check("959aw aw-5: the company line with rows=1 and the count passes", _company_line(good, 1, 3))
    check("959aw aw-5: a finalizer that dropped its only valid row (rows=0) fails although macro_rows=1 and the count 3 appear",
          not _company_line(dropped, 1, 3) and not _company_line(split, 1, 3))
    check("959aw aw-5: rows=1 from the macro line plus a count from the company line do not combine",
          not _company_line("rows=0 alias_rows=0 eg_domain_only=0 corrupt_lines_skipped=3 -> a\nmacro_rows=1 x rows=1 ", 1, 3))


def test_959aw_1_invalid_utf8_resume_policy():
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    name = "n1.gkg.csv.zip"
    def setup():
        d = os.path.realpath(_mkd())
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        os.remove(os.path.join(st, "done.txt"))     # n1 is not done: the resume would re-fetch it
        return st, out
    def resume(st, out):
        calls = []
        def fetcher(u):
            calls.append(u)
            return good
        try:
            return None, calls, _run_fetch_with(st, out, ["n1"], fetcher, stream="english")[1]
        except SystemExit as e:
            return e.code, calls, None
    # a complete record that is not UTF-8: refused BEFORE any fetch, exit 75, nothing marked done
    st, out = setup()
    with open(os.path.join(out, "matches.jsonl"), "wb") as f:
        f.write(b'{"file": "x", "v": 1}\n\xff\xfe{"file": "y"}\n')
    code, calls, _ = resume(st, out)
    check("959aw aw-1: an invalid-UTF-8 complete record refuses the resume with exit 75", code == 75, str(code))
    check("959aw aw-1: ... before any archive is fetched", calls == [], str(calls))
    check("959aw aw-1: ... and no done mark was written", not os.path.exists(os.path.join(st, "done.txt")) or open(os.path.join(st, "done.txt")).read() == "")
    # valid UTF-8 that is not JSON keeps its existing path (kept, no refusal)
    st, out = setup()
    with open(os.path.join(out, "matches.jsonl"), "wb") as f:
        f.write(b'not json\n[]\n')
    code, calls, _ = resume(st, out)
    check("959aw aw-1: valid UTF-8 malformed JSON is not refused and the resume fetches", code is None and len(calls) == 1, str((code, calls)))
    # an unterminated invalid tail is trimmed first and does not refuse (tail repair precedes the check)
    st, out = setup()
    with open(os.path.join(out, "matches.jsonl"), "wb") as f:
        f.write(b'{"file": "x"}\n\xff\xfe partial')
    code, calls, _ = resume(st, out)
    check("959aw aw-1: an unterminated invalid-UTF-8 tail is repaired by truncation, not refused", code is None, str(code))
    # the macro channel shares the policy: a themes run refuses an invalid macro record before fetching
    st, out = setup()
    _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english", themes=THEMES_CSV)
    os.remove(os.path.join(st, "done.txt")); os.remove(os.path.join(st, "macro_done.txt")) if os.path.exists(os.path.join(st, "macro_done.txt")) else None
    with open(os.path.join(out, "macro_matches.jsonl"), "wb") as f:
        f.write(b'{"file": "x"}\n\xff\n')
    calls = []
    try:
        _run_fetch_with(st, out, ["n1"], lambda u: calls.append(u) or good, stream="english", themes=THEMES_CSV)
        code = None
    except SystemExit as e:
        code = e.code
    check("959aw aw-1: an invalid-UTF-8 macro record refuses the themes resume with exit 75 before any fetch", code == 75 and calls == [], str((code, calls)))
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "macro_matches.jsonl")
        with open(p, "wb") as f:
            f.write(b'{"file": "a"}\n{"file": "b"}\xff\n')
        try:
            G.require_utf8_records(p)
            code = None
        except SystemExit as e:
            code = e.code
        check("959aw aw-1: require_utf8_records names the second line and exits 75", code == 75, str(code))
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                G.require_utf8_records(p)
        except SystemExit:
            pass
        check("959aw aw-1: the diagnostic names the file and the 1-based line",
              "InvalidUtf8Record macro_matches.jsonl line 2" in buf.getvalue() and "safe=0" in buf.getvalue(), buf.getvalue())
        check("959aw aw-1: a missing file is fine", G.require_utf8_records(os.path.join(d, "none.jsonl")) is None)


def test_959as_2_stream_binding_precedes_absence_hint():
    """as-2: a completed english archive that also has an absence record for the same URL
    is still a stream conflict for a translation-only listing (not silently skipped)."""
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        check("959as-2 setup: the english run marked n1 done",
              open(os.path.join(st, "done.txt")).read().split() == ["n1.gkg.csv.zip"])
        url = "http://x/n1.gkg.csv.zip"
        with open(os.path.join(st, "absent.txt"), "a") as f_:
            f_.write("n1.gkg.csv.zip\n")
        with open(os.path.join(st, "absent_urls.txt"), "a") as f_:
            f_.write("n1.gkg.csv.zip %s\n" % G.eff_url(url))
        code = None
        try:
            _run_fetch_with(st, out, ["n1"], lambda u: good, stream="translation")
        except SystemExit as e:
            code = e.code
        check("959as-2: the translation-only listing is refused as a stream conflict, not skipped",
              isinstance(code, str) and "different stream" in code, str(code))
        code = None
        _, fetched = _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        check("959as-2: the same-stream listing of the absent+done archive is still skipped without a fetch",
              fetched == [], str(fetched))
    # 959aw aw-2: the same completed archive with done_streams.txt LOST and an absence hint for the same URL
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        url = "http://x/n1.gkg.csv.zip"

        def lost_state(row=True):
            _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
            with open(os.path.join(out, "matches.jsonl"), "w") as f_:   # the committed english company row
                if row:
                    f_.write(json.dumps({"file": "n1.gkg.csv.zip", "stream": "english", "gkg_record_id": "x"}) + "\n")
            with open(os.path.join(st, "absent.txt"), "a") as f_:
                f_.write("n1.gkg.csv.zip\n")
            with open(os.path.join(st, "absent_urls.txt"), "a") as f_:
                f_.write("n1.gkg.csv.zip %s\n" % G.eff_url(url))
            os.remove(os.path.join(st, "done_streams.txt"))

        def go(stream):
            try:
                return None, _run_fetch_with(st, out, ["n1"], lambda u: good, stream=stream)[1]
            except SystemExit as e:
                return e.code, None
        lost_state()
        code, _ = go("translation")
        check("959aw aw-2: lost done_streams.txt + absence hint: a translation-only listing is validated against the committed english row and refused, not skipped",
              isinstance(code, str) and "stream english from committed rows" in code, str(code))
        check("959aw aw-2: the same-stream (english) listing is still skipped without a fetch and the binding is restored",
              go("english") == (None, []) and "n1.gkg.csv.zip english" in open(os.path.join(st, "done_streams.txt")).read())
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        url = "http://x/n1.gkg.csv.zip"
        lost_state(row=False)
        code, _ = go("english")
        check("959aw aw-2: lost done_streams.txt + absence hint + no committed row that establishes the stream requires migration",
              isinstance(code, str) and "explicit migration" in code, str(code))
    # as-3: the refusal tells the operator to use a fresh --state AND a fresh --out
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        try:
            _run_fetch_with(st, out, ["n1"], lambda u: good, stream="translation")
            msg = ""
        except SystemExit as e:
            msg = str(e.code)
        check("959as-3: the stream-conflict refusal names a fresh --state and a fresh --out directory",
              "fresh --state" in msg and "fresh --out" in msg, msg)


def test_959aq_finalize_parts_and_records():
    """aq-3 (part gap refused), aq-4 (null / non-record lines count as corrupt), review tests
    for part order (same dedup key in two parts: the earlier part wins) and part bytes unchanged."""
    def rec(i, tone, **kw):
        r = {"gkg_record_id": "R%d" % i, "url": "https://e.com/%d" % i, "date": "20240515000000",
             "stream": "english", "source": "e.com", "tickers": ["T"], "matched_org_entries": ["x"],
             "reason": "alias", "tone": tone, "positive": "1", "negative": "1", "word_count": "5", "themes": ""}
        r.update(kw); return r

    class A:
        pass

    def finalize(d):
        a = A(); a.out = d
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            G.run_finalize(a)
        return buf.getvalue()

    def lines(rs):
        return b"".join((json.dumps(r) + "\n").encode() for r in rs)
    with tempfile.TemporaryDirectory() as d:
        gap = os.path.join(d, "gap"); os.makedirs(gap)
        open(os.path.join(gap, "matches.jsonl.part0000"), "wb").write(lines([rec(1, "1")]))
        open(os.path.join(gap, "matches.jsonl.part0002"), "wb").write(lines([rec(2, "1")]))
        code = None
        try:
            finalize(gap)
        except SystemExit as e:
            code = e.code
        check("959aq-3: a part sequence with a gap (0000, 0002) is refused before any export",
              isinstance(code, str) and "not contiguous" in code and not os.path.exists(os.path.join(gap, "matches.csv"))
              and not os.path.exists(os.path.join(gap, "matches.parquet")), str(code))
        late = os.path.join(d, "late"); os.makedirs(late)
        open(os.path.join(late, "matches.jsonl.part0001"), "wb").write(lines([rec(1, "1")]))
        code = None
        try:
            finalize(late)
        except SystemExit as e:
            code = e.code
        check("959aq-3: parts that do not start at 0000 are refused", isinstance(code, str) and "not contiguous" in code, str(code))
        # 959ay F5: a valid company input with a macro part gap is refused BEFORE any company artifact is written
        mix = os.path.join(d, "mix"); os.makedirs(mix)
        open(os.path.join(mix, "matches.jsonl"), "wb").write(lines([rec(1, "1")]))
        open(os.path.join(mix, "macro_matches.jsonl.part0000"), "wb").write(b"")
        open(os.path.join(mix, "macro_matches.jsonl.part0002"), "wb").write(b"")
        open(os.path.join(mix, "matches.csv"), "w").write("OLD")
        open(os.path.join(mix, "alias_hit_summary.csv"), "w").write("OLD")
        code = None
        try:
            finalize(mix)
        except SystemExit as e:
            code = e.code
        check("959ay F5: a macro part gap is refused before the company export is replaced",
              isinstance(code, str) and "not contiguous" in code and "macro_matches.jsonl" in code
              and open(os.path.join(mix, "matches.csv")).read() == "OLD"
              and open(os.path.join(mix, "alias_hit_summary.csv")).read() == "OLD"
              and not os.path.exists(os.path.join(mix, "matches.parquet")), str(code))
        both = os.path.join(d, "both"); os.makedirs(both)
        open(os.path.join(both, "matches.jsonl"), "wb").write(lines([rec(1, "1")]))
        open(os.path.join(both, "macro_matches.jsonl"), "wb").write(b"")
        open(os.path.join(both, "macro_matches.jsonl.part0000"), "wb").write(b"")
        open(os.path.join(both, "matches.csv"), "w").write("OLD")
        code = None
        try:
            finalize(both)
        except SystemExit as e:
            code = e.code
        check("959ay F5: a macro file together with its parts is refused before the company export is replaced",
              isinstance(code, str) and "its parts are present" in code and open(os.path.join(both, "matches.csv")).read() == "OLD", str(code))
        solo = os.path.join(d, "solo"); os.makedirs(solo)
        open(os.path.join(solo, "matches.jsonl"), "wb").write(lines([rec(1, "1")]))
        out_solo = finalize(solo)
        check("959ay F5: company-only finalization (no macro input) is unchanged", "rows=1" in out_solo and not os.path.exists(os.path.join(solo, "macro_matches.csv")), out_solo)
        okm = os.path.join(d, "okm"); os.makedirs(okm)
        open(os.path.join(okm, "matches.jsonl"), "wb").write(lines([rec(1, "1")]))
        open(os.path.join(okm, "macro_matches.jsonl.part0000"), "wb").write(b"")
        open(os.path.join(okm, "macro_matches.jsonl.part0001"), "wb").write(b"")
        out_ok = finalize(okm)
        check("959ay F5: contiguous macro parts finalize both channels", "rows=1" in out_ok and "macro_rows=0" in out_ok, out_ok)
        # 959az F11: a manifest (count + per-part SHA-256) makes a lost trailing part, an extra part,
        # an altered part and an invalid manifest refusals; an intact split and an empty file pass.
        import hashlib as _hl
        def _split(dd, rows):
            os.makedirs(dd)
            digs = []
            for i, rw in enumerate(rows):
                open(os.path.join(dd, "matches.jsonl.part%04d" % i), "wb").write(rw)
                digs.append(_hl.sha256(rw).hexdigest())
            open(os.path.join(dd, "matches.jsonl.parts.json"), "w").write(json.dumps({"count": len(digs), "sha256": digs}))
        def _fin(dd):
            try:
                return finalize(dd), None
            except SystemExit as e:
                return None, e.code
        r0, r1 = lines([rec(1, "1")]), lines([rec(2, "2")])
        _split(os.path.join(d, "m_ok"), [r0, r1])
        o, c = _fin(os.path.join(d, "m_ok"))
        check("959az F11: an intact manifest-backed split finalizes", c is None and "rows=2" in o, str((o, c)))
        _split(os.path.join(d, "m_lost"), [r0, r1])
        os.unlink(os.path.join(d, "m_lost", "matches.jsonl.part0001"))
        o, c = _fin(os.path.join(d, "m_lost"))
        check("959az F11: a lost trailing part is refused", isinstance(c, str) and "1 of 2" in c, str((o, c)))
        _split(os.path.join(d, "m_alt"), [r0, r1])
        open(os.path.join(d, "m_alt", "matches.jsonl.part0001"), "wb").write(lines([rec(2, "X")]))
        o, c = _fin(os.path.join(d, "m_alt"))
        check("959az F11: an altered part is refused", isinstance(c, str) and "digest" in c, str((o, c)))
        _split(os.path.join(d, "m_all"), [r0])
        os.unlink(os.path.join(d, "m_all", "matches.jsonl.part0000"))
        o, c = _fin(os.path.join(d, "m_all"))
        check("959az F11: a manifest with every part gone is refused", isinstance(c, str) and "0 of 1" in c, str((o, c)))
        _split(os.path.join(d, "m_bad"), [r0])
        open(os.path.join(d, "m_bad", "matches.jsonl.parts.json"), "w").write("{nope")
        o, c = _fin(os.path.join(d, "m_bad"))
        check("959az F11: an invalid manifest is refused", isinstance(c, str) and "invalid" in c, str((o, c)))
        _split(os.path.join(d, "m_emp"), [b""])
        o, c = _fin(os.path.join(d, "m_emp"))
        check("959az F11: a legitimately empty split part is valid", c is None, str((o, c)))
        ok = os.path.join(d, "ok"); os.makedirs(ok)
        # same dedup key in two parts with different exported values: 959ar ar-1 makes the winner the
        # smaller canonical JSON ("FIRST" < "SECOND"), not the earlier part; the order test is below
        pa_, pb_ = lines([rec(1, "FIRST"), rec(2, "2")]), lines([rec(1, "SECOND")])
        open(os.path.join(ok, "matches.jsonl.part0000"), "wb").write(pa_)
        open(os.path.join(ok, "matches.jsonl.part0001"), "wb").write(pb_)
        out = finalize(ok)
        exp = _pub(ok, "matches.csv")
        if os.path.exists(exp):
            body = open(exp, encoding="utf-8").read()
        else:
            import pyarrow.parquet as pq
            body = json.dumps(pq.read_table(_pub(ok, "matches.parquet")).to_pylist())
        check("959aq-5 / 959ar ar-1: the duplicate-key winner here is FIRST (smaller canonical JSON; it was also the earlier part)", "FIRST" in body and "SECOND" not in body, body[:200])
        check("959aq-6: part bytes are identical after finalization, and the names are unchanged",
              open(os.path.join(ok, "matches.jsonl.part0000"), "rb").read() == pa_
              and open(os.path.join(ok, "matches.jsonl.part0001"), "rb").read() == pb_
              and sorted(f for f in os.listdir(ok) if ".part" in f) == ["matches.jsonl.part0000", "matches.jsonl.part0001"])
        # aq-4: complete lines that are valid JSON but not records, both channels
        bad = os.path.join(d, "bad"); os.makedirs(bad)
        junk = b"null\n[1]\n{}\n" + lines([rec(7, "7")])
        open(os.path.join(bad, "matches.jsonl"), "wb").write(junk)
        mrec = {"gkg_record_id": "M1", "url": "https://e.com/m", "date": "20240515000000", "stream": "english",
                "source": "e.com", "themes": ["T"], "families": ["F"], "features": [], "geo": [], "theme_families": {"T": "F"}, "tone": "1",
                "positive": "1", "negative": "1", "word_count": "5"}
        open(os.path.join(bad, "macro_matches.jsonl"), "wb").write(b"null\n" + (json.dumps(mrec) + "\n").encode())
        out = finalize(bad)
        check("959aq-4: null / list / empty-object lines are counted corrupt (3 company, 1 macro) and the export continues",
              _company_line(out, 1, 3), out[:300])
        # 959at at-5: the macro status line carries its own count; the company line alone
        # must not satisfy this check
        check("959at at-5: the macro status line reports macro_rows=1 corrupt_lines_skipped=1",
              "macro_rows=1 corrupt_lines_skipped=1" in out, out[:400])


def test_959ar_1_duplicate_winner_is_order_independent():
    def rec(tone):
        return {"gkg_record_id": "R1", "url": "https://e.com/1", "date": "20240515000000", "stream": "english",
                "source": "e.com", "tickers": ["T"], "matched_org_entries": ["x"], "reason": "alias",
                "tone": tone, "positive": "1", "negative": "1", "word_count": "5", "themes": ""}
    def mrec(tone):
        return {"gkg_record_id": "M1", "url": "https://e.com/m", "date": "20240515000000", "stream": "english",
                "source": "e.com", "themes": ["T"], "families": ["F"], "features": [], "geo": [],
                "theme_families": {"T": "F"}, "tone": tone, "positive": "1", "negative": "1", "word_count": "5"}
    class A:
        pass
    def export(rows_in_order, macro_in_order):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "matches.jsonl"), "wb").write(b"".join((json.dumps(r) + "\n").encode() for r in rows_in_order))
            open(os.path.join(d, "macro_matches.jsonl"), "wb").write(b"".join((json.dumps(r) + "\n").encode() for r in macro_in_order))
            a = A(); a.out = d
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_finalize(a)
            out = {}
            for fn in ("matches.csv", "macro_matches.csv"):
                pth = os.path.join(d, fn)
                out[fn] = open(pth, encoding="utf-8").read() if os.path.exists(pth) else None
            if out["matches.csv"] is None:
                import pyarrow.parquet as pq
                for fn in ("matches", "macro_matches"):
                    out[fn + ".csv"] = json.dumps(pq.read_table(_pub(d, fn + ".parquet")).to_pylist(), sort_keys=True)
            return out
    a, b = rec("-1.5"), rec("2.5")
    ma, mb = mrec("-1.5"), mrec("2.5")
    e1 = export([a, b], [ma, mb])
    e2 = export([b, a], [mb, ma])
    check("959ar ar-1: two conflicting duplicates export the same company rows in both input orders", e1["matches.csv"] == e2["matches.csv"], str((e1["matches.csv"], e2["matches.csv"]))[:300])
    check("959ar ar-1: and the same macro rows in both input orders", e1["macro_matches.csv"] == e2["macro_matches.csv"], str((e1["macro_matches.csv"], e2["macro_matches.csv"]))[:300])
    check("959ar ar-1: the winner is the smaller canonical JSON (-1.5)", "-1.5" in e1["matches.csv"] and "2.5" not in e1["matches.csv"], e1["matches.csv"][:300])
    # 959au au-13: the macro winner is checked by FIELD VALUE (CSV or Parquet rows), not by substring
    def tones(txt):
        try:
            rows_ = json.loads(txt)
            return [str(r_.get("tone")) for r_ in rows_]
        except ValueError:
            import csv as _csv
            return [str(r_.get("tone")) for r_ in _csv.DictReader(io.StringIO(txt))]
    mt1, mt2 = tones(e1["macro_matches.csv"]), tones(e2["macro_matches.csv"])
    check("959au au-13: the exported macro winner's tone is -1.5 (not 2.5) in both input orders, one row each",
          len(mt1) == 1 and len(mt2) == 1 and float(mt1[0]) == -1.5 and float(mt2[0]) == -1.5, str((mt1, mt2)))


def test_959au_1_late_404_is_retryable():
    """au-1: a direct 404 after the archive deadline is a TimeoutError (retryable) and the error
    response is closed; an in-time direct 404 stays an HTTPError 404 (eligible for absence)."""
    import urllib.error as _ue
    clock = [0.0]
    closed = []
    class _E(_ue.HTTPError):
        def close(self):
            closed.append(1)
    o_ua, o_mono, o_dl = G._urlopen_approved, G.time.monotonic, G.ARCHIVE_DEADLINE_S
    G.time.monotonic = lambda: clock[0]
    G.ARCHIVE_DEADLINE_S = 10
    url = "http://" + G.ALLOWED_HOST + "/gdeltv2/20240515000000.gkg.csv.zip"
    def run(cost, code=404):
        def opener(req, host, timeout):
            clock[0] += cost
            raise _E(req.full_url, code, "nf", None, None)
        G._urlopen_approved = opener
        clock[0] = 0.0
        del closed[:]
        try:
            G.fetch(url)
            return "returned"
        except TimeoutError:
            return "Timeout"
        except _ue.HTTPError as e:
            return "HTTP%d" % e.code
    try:
        late, late_closed = run(11), len(closed)
        inT = run(1)
        late500 = run(11, 500)
    finally:
        G._urlopen_approved, G.time.monotonic, G.ARCHIVE_DEADLINE_S = o_ua, o_mono, o_dl
    check("959au au-1: a 404 after the deadline is a TimeoutError", late == "Timeout", late)
    check("959au au-1: the error response is closed when replaced", late_closed == 1, str(late_closed))
    check("959au au-1: an in-time direct 404 stays HTTP 404", inT == "HTTP404", inT)
    check("959au au-1: a late non-404 error is unchanged", late500 == "HTTP500", late500)


def test_959au_3_fetch_refuses_part_files_without_whole():
    """au-3: --out holding matches.jsonl.partNNNN and no whole file is refused before any config is written;
    a whole-file resume is not refused by this check."""
    class A:
        pass
    def attempt(d_out, d_state, themes=None):
        a = A(); a.out = d_out; a.state = d_state; a.start = "20240515"; a.end = "20240516"
        a.aliases = os.path.join(d_out, "no-such-aliases.csv"); a.themes = themes
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                G.run_fetch(a)
            return "returned"
        except SystemExit as e:
            return str(e.code)
        except Exception as e:
            return "EXC " + type(e).__name__
    with tempfile.TemporaryDirectory() as base:
        out, st = os.path.join(base, "out"), os.path.join(base, "st")
        os.makedirs(out); os.makedirs(st)
        open(os.path.join(out, "matches.jsonl.part0000"), "w").write("{}\n")
        r = attempt(out, st)
        check("959au au-3: parts without a whole matches.jsonl are refused", "part files" in r and "fresh --out" in r, r)
        check("959au au-3: no config is written and no whole file is created",
              not os.path.exists(os.path.join(st, "config.json")) and not os.path.exists(os.path.join(out, "matches.jsonl")), str(os.listdir(st)))
        out2, st2 = os.path.join(base, "out2"), os.path.join(base, "st2")
        os.makedirs(out2); os.makedirs(st2)
        open(os.path.join(out2, "matches.jsonl"), "w").write("")
        open(os.path.join(out2, "matches.jsonl.part0000"), "w").write("{}\n")
        r2 = attempt(out2, st2)
        check("959au au-3: a whole file present is not refused by the part-file check", "part files" not in r2, r2)
        out3, st3 = os.path.join(base, "out3"), os.path.join(base, "st3")
        os.makedirs(out3); os.makedirs(st3)
        open(os.path.join(out3, "macro_matches.jsonl.part0000"), "w").write("{}\n")
        r3 = attempt(out3, st3, themes="x.csv")
        check("959au au-3: macro parts without a whole macro file are refused when themes are on", "macro_matches.jsonl part files" in r3, r3)
        r4 = attempt(out3, st3, themes=None)
        check("959au au-3: macro parts are ignored when themes are off", "part files" not in r4, r4)


def test_959at_filter():
    """at-1 (incomplete macro mark ignored with themes off), at-2 (URL breaks sort ties),
    at-3 (malformed field types are corrupt, export continues)."""
    class A:
        pass

    def crec(i, **kw):
        r = {"gkg_record_id": "R%d" % i, "url": "https://e.com/%d" % i, "date": "20240515000000",
             "stream": "english", "source": "e.com", "tickers": ["T"], "matched_org_entries": ["x"],
             "reason": "alias", "tone": "1", "positive": "1", "negative": "1", "word_count": "5", "themes": ""}
        r.update(kw); return r

    def mrec(i, **kw):
        r = {"gkg_record_id": "M%d" % i, "url": "https://e.com/m%d" % i, "date": "20240515000000",
             "stream": "english", "source": "e.com", "themes": ["T"], "families": ["F"], "features": [],
             "geo": [], "theme_families": {"T": "F"}, "tone": "1", "positive": "1", "negative": "1",
             "word_count": "5"}
        r.update(kw); return r

    def enc(rs):
        return b"".join((json.dumps(r) + "\n").encode() for r in rs)

    def finalize(d):
        a = A(); a.out = d
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            G.run_finalize(a)
        return buf.getvalue()

    def urls_in_order(d, name):
        import csv as _csv
        pth = os.path.join(d, name)
        if os.path.exists(pth):
            return [r["url"] for r in _csv.DictReader(open(pth, encoding="utf-8"))]
        import pyarrow.parquet as pq
        return [r["url"] for r in pq.read_table(_pub(d, name.replace(".csv", ".parquet"))).to_pylist()]

    # at-2: same date and gkg_record_id, different urls, written in descending url order
    with tempfile.TemporaryDirectory() as d:
        c = [crec(1, url="https://e.com/z"), crec(1, url="https://e.com/a"), crec(1, url="https://e.com/m")]
        m = [mrec(1, url="https://e.com/z"), mrec(1, url="https://e.com/a"), mrec(1, url="https://e.com/m")]
        open(os.path.join(d, "matches.jsonl"), "wb").write(enc(c))
        open(os.path.join(d, "macro_matches.jsonl"), "wb").write(enc(m))
        finalize(d)
        want = ["https://e.com/a", "https://e.com/m", "https://e.com/z"]
        check("959at at-2: company rows with equal date and id are sorted by url",
              urls_in_order(d, "matches.csv") == want, str(urls_in_order(d, "matches.csv")))
        check("959at at-2: macro rows with equal date and id are sorted by url",
              urls_in_order(d, "macro_matches.csv") == want, str(urls_in_order(d, "macro_matches.csv")))

    # at-3: each malformed field is counted corrupt on both channels and valid rows still export
    bad_company = [crec(2, url=[]), crec(3, gkg_record_id={}), crec(4, date=None), crec(5, tickers="T"),
                   crec(6, matched_org_entries=[1]), crec(7, tone=1.5), crec(8, reason=[]),
                   crec(9, matched_by_ticker={"T": 5})]
    bad_macro = [mrec(2, url=[]), mrec(3, date=7), mrec(4, families="F"), mrec(5, geo=[None]),
                 mrec(6, theme_families=[]), mrec(7, theme_families={"T": 1}), mrec(8, word_count=5)]
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d, "matches.jsonl"), "wb").write(enc(bad_company[:4] + [crec(1)] + bad_company[4:]))
        open(os.path.join(d, "macro_matches.jsonl"), "wb").write(enc(bad_macro[:3] + [mrec(1)] + bad_macro[3:]))
        try:
            out = finalize(d)
        except Exception as e:   # the defect: TypeError from a list inside a dedup key
            out = "RAISED %r" % (e,)
        check("959at at-3: company rows with a wrong field type are counted corrupt (8) and the valid row exports",
              _company_line(out, 1, 8), out[:300])
        check("959at at-3: macro rows with a wrong field type are counted corrupt (7) and the valid row exports",
              "macro_rows=1 corrupt_lines_skipped=7" in out, out[:400])

    # at-1: a macro_done.txt ending in a full basename WITHOUT a newline is an interrupted
    # append, not a completion mark, when --themes is off
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    with tempfile.TemporaryDirectory() as d:
        d = os.path.realpath(d)
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english", themes=THEMES_CSV)
        open(os.path.join(st, "done.txt"), "w").close()        # company ledger emptied (rebuild)
        open(os.path.join(out, "matches.jsonl"), "w").close()
        mp = os.path.join(st, "macro_done.txt")
        raw = open(mp, "rb").read()
        open(mp, "wb").write(raw.rstrip(b"\n"))               # same name, no LF: incomplete record
        code = None
        try:
            _, fetched = _run_fetch_with(st, out, ["n1"], lambda u: good, stream="translation")
        except SystemExit as e:
            code = e.code
            fetched = None
        check("959at at-1: an LF-less macro_done.txt tail does not refuse a translation-only run",
              code is None and fetched == ["n1.gkg.csv.zip"], str((code, fetched)))
        check("959at at-1: the themes-off run left macro_done.txt unchanged (read-only)",
              open(mp, "rb").read() == raw.rstrip(b"\n"))


def test_959am_finalize_rejoins_parts():
    """am-7: --finalize reads a run dir whose matches.jsonl / macro_matches.jsonl
    exist only as line-aligned .partNNNN files, in part-index order."""
    items, blocks, reqs, pre0 = loaded()
    t2f, countries, names, feats, _sha = G.load_themes(THEMES_CSV)
    pre = G.load_aliases(ALIASES_CSV, extra_needles=[G.norm(x) for x in t2f] + [G.norm(n) for n in names])[3]
    macro = (t2f, countries, names, feats)
    loc_eg = "2#Cairo#EG#EG#31.25#30.05#EG"
    lines = [gkg_line(rec="P%d" % i, orgs="Telecom Egypt,10", source="example.com",
                      url="https://example.com/%d" % i, themes="ECON_INFLATION", locs=loc_eg)
             for i in range(5)]
    rows, mrows, _ = G.process_blob("f", "english", "\n".join(lines).encode(), items, blocks,
                                    reqs, pre, macro=macro, do_company=True, do_macro=True)
    check("959am-7 setup: five company rows and five macro rows", len(rows) == 5 and len(mrows) == 5, str((len(rows), len(mrows))))

    class A:
        pass

    def finalize(d):
        a = A(); a.out = d
        with contextlib.redirect_stdout(io.StringIO()):
            G.run_finalize(a)
        pub = os.path.join(d, "published")   # main INS-FIX-1049: exports live in the published generation
        return {fn: open(os.path.join(pub, fn), "rb").read() for fn in sorted(os.listdir(pub))
                if fn.endswith((".csv", ".parquet"))}

    with tempfile.TemporaryDirectory() as d:
        whole, split = os.path.join(d, "whole"), os.path.join(d, "split")
        os.makedirs(whole); os.makedirs(split)
        for fn, rs in (("matches.jsonl", rows), ("macro_matches.jsonl", mrows)):
            enc = [(json.dumps(r) + "\n").encode() for r in rs]
            open(os.path.join(whole, fn), "wb").write(b"".join(enc))
            # three parts, line-aligned: 2 + 2 + 1 rows, part index order = row order
            for idx, chunk in enumerate((enc[0:2], enc[2:4], enc[4:5])):
                open(os.path.join(split, "%s.part%04d" % (fn, idx)), "wb").write(b"".join(chunk))
        out_w, out_s = finalize(whole), finalize(split)
        check("959am-7: a parts-only run dir finalizes to the same exports as the whole files (macro included)",
              out_w == out_s and any(k.startswith("macro_matches.") for k in out_s), str(sorted(out_s)))
        check("959am-7: the parts are not modified or removed",
              sorted(f for f in os.listdir(split) if ".part" in f)
              == sorted("%s.part%04d" % (fn, i) for fn in ("matches.jsonl", "macro_matches.jsonl") for i in range(3)))
        # a whole file next to its parts is ambiguous: refuse
        open(os.path.join(split, "macro_matches.jsonl"), "wb").write(b"")
        code = None
        try:
            finalize(split)
        except SystemExit as e:
            code = e.code
        check("959am-7: a whole file next to its parts is refused", isinstance(code, str) and "parts are present" in code, str(code))


def _traced_peak(fn):
    """959ax ax-6: peak extra memory of fn() above a fresh baseline. Tracing is stopped only when this
    call started it, and an already-running trace has its peak reset first, so an outer trace is neither
    ended nor polluted by earlier allocations."""
    started = not tracemalloc.is_tracing()
    if started:
        tracemalloc.start()
    else:
        tracemalloc.reset_peak()
    base = tracemalloc.get_traced_memory()[0]
    try:
        res = fn()
        peak = tracemalloc.get_traced_memory()[1] - base
    finally:
        if started:
            tracemalloc.stop()
    return res, peak


_ISO_RECONCILE = r"""
import sys, tracemalloc, json
sys.path.insert(0, sys.argv[1])
import test_gdelt_gkg_filter as T
res, peak = T._traced_peak(lambda: T.G.reconcile_orphan_rows(sys.argv[2], set(json.loads(sys.argv[3]))))
print("RESULT", res, peak)
"""


def _isolated_reconcile_peak(path, done):
    """959de F-3616: the memory measurement runs in its own process, so it never resets the
    peak (or starts/stops the trace) of the runner that is executing the suite."""
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONTRACEMALLOC", None)
    r = subprocess.run([sys.executable, "-c", _ISO_RECONCILE, here, path, json.dumps(sorted(done))],
                       capture_output=True, text=True, env=env, timeout=120)
    ln = [x for x in r.stdout.splitlines() if x.startswith("RESULT")]
    if r.returncode != 0 or not ln:
        return None, 1 << 62
    _, n, peak = ln[-1].split()
    return int(n), int(peak)


_TRACE_CONTROL = r"""
import sys, tracemalloc
sys.path.insert(0, sys.argv[2])
import test_gdelt_gkg_filter as T
if sys.argv[1] == "enabled":
    tracemalloc.start()
    keep = [bytearray(1 << 20) for _ in range(3)]   # an outer allocation present before the measurement
    _tmp = bytearray(8 << 20); del _tmp             # a large earlier peak that must not leak into the measurement
    res, peak = T._traced_peak(lambda: sum(len(bytearray(1000)) for _ in range(5)))
    print("RESULT", tracemalloc.is_tracing(), res == 5000 and peak < 200000)
else:
    assert not tracemalloc.is_tracing()
    res, peak = T._traced_peak(lambda: 1)
    print("RESULT", tracemalloc.is_tracing(), res == 1)
"""


def test_959ax_tracemalloc_helper():
    # 959ay F6: each control runs in an isolated subprocess that starts with tracing enabled or disabled, so this
    # test never stops (or starts) the runner's own trace; _traced_peak itself is unchanged.
    import subprocess
    here = os.path.dirname(os.path.abspath(__file__))
    outer_before = tracemalloc.is_tracing()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONTRACEMALLOC", None)
    out = {}
    for mode in ("enabled", "disabled"):
        r = subprocess.run([sys.executable, "-c", _TRACE_CONTROL, mode, here], capture_output=True, text=True, env=env, timeout=60)
        out[mode] = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT")]
        if r.returncode != 0:
            out[mode] = r.stderr[-300:]
    check("959ax ax-6: an outer trace is still running after the measurement (started tracing), and its outer allocations and earlier peak are excluded",
          out["enabled"] == ["RESULT True True"], str(out["enabled"]))
    check("959ax ax-6: a trace started by the helper is stopped again (started untraced)",
          out["disabled"] == ["RESULT False True"], str(out["disabled"]))
    check("959ay F6: the runner's own trace state is untouched by the test", tracemalloc.is_tracing() == outer_before)


def test_959ax_filter():
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    # ax-1: both done ledgers are parsed by ONE physical-LF parser
    check("959ax ax-1: N1\\rN2\\n is one marker", G._done_markers("N1\rN2\n") == {"N1\rN2"})
    check("959ax ax-1: LF and CRLF records stay valid, blanks dropped",
          G._done_markers("a\nb\r\n\n  \n") == {"a", "b"})
    check("959ax ax-1: terminated_only drops an unterminated tail",
          G._done_markers("a\nb", terminated_only=True) == {"a"} and G._done_markers("a\nb") == {"a", "b"})
    for chan in ("company", "macro"):
        d = os.path.realpath(_mkd())
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["a", "b"], lambda u: good, themes=THEMES_CSV)
        led = os.path.join(st, "done.txt" if chan == "company" else "macro_done.txt")
        other = os.path.join(st, "macro_done.txt" if chan == "company" else "done.txt")
        for pth in (led, other):
            open(pth, "w").write("")
        open(os.path.join(st, "done_streams.txt"), "w").write("")
        open(led, "w", newline="").write("a.gkg.csv.zip\rb.gkg.csv.zip\n")
        if chan == "company":
            open(other, "w").write("")
        _, fetched = _run_fetch_with(st, out, ["a", "b"], lambda u: good, themes=THEMES_CSV)
        check("959ax ax-1 (%s): a CR-joined line is one unknown marker, so both archives are still fetched" % chan,
              sorted(fetched) == ["a.gkg.csv.zip", "b.gkg.csv.zip"], str(fetched))
    # ax-2: a failing reopen of matches.jsonl in the legacy evidence scan exits 75 (not a traceback)
    d = os.path.realpath(_mkd())
    st, out = os.path.join(d, "st"), os.path.join(d, "out")
    os.makedirs(out)
    _run_fetch_with(st, out, ["a"], lambda u: good, stream="english")
    os.remove(os.path.join(st, "done_streams.txt"))   # legacy: done marker, no stream binding
    mp = os.path.join(out, "matches.jsonl")
    real_open = open
    seen = []
    def counting(path, mode="r", *a_, **k_):
        if str(path) == mp and "b" in mode and "r" in mode:
            seen.append(1)
        return real_open(path, mode, *a_, **k_)
    G.open = counting
    try:
        try:
            _run_fetch_with(st, out, ["a"], lambda u: good, stream="english")
        except SystemExit:
            pass
    finally:
        del G.open
    nth = len(seen)
    check("959ax ax-2 setup: the legacy scan opens matches.jsonl for reading", nth >= 1, str(nth))
    # 959az2 F4: the fault targets the legacy evidence read SPECIFICALLY (the `with open(_rp, "rb")` line inside
    # run_fetch), not "the nth matching open", and the test asserts that read was reached.
    _src, _first = inspect.getsourcelines(G.run_fetch)
    _legacy_lines = {_first + i for i, _l in enumerate(_src) if 'with open(_rp, "rb")' in _l}
    check("959az2 F4 setup: the legacy evidence read is found in run_fetch", len(_legacy_lines) == 1, str(_legacy_lines))
    hit = [0]
    def failing(path, mode="r", *a_, **k_):
        if str(path) == mp and "b" in mode and "r" in mode:
            fr = sys._getframe(1)
            if fr.f_code is G.run_fetch.__code__ and fr.f_lineno in _legacy_lines:
                hit[0] += 1
                raise OSError(5, "Input/output error")
        return real_open(path, mode, *a_, **k_)
    os.remove(os.path.join(st, "done_streams.txt")) if os.path.exists(os.path.join(st, "done_streams.txt")) else None
    G.open = failing
    code, txt = None, ""
    try:
        try:
            _run_fetch_with(st, out, ["a"], lambda u: good, stream="english")
        except SystemExit as e:
            code, txt = e.code, getattr(e, "stdout", "")
    finally:
        del G.open
    check("959az2 F4: the injected fault was actually raised on the legacy evidence read", hit[0] >= 1, str(hit))
    check("959ax ax-2: an EIO on the legacy evidence reopen exits 75 with the checkpoint diagnostic",
          code == 75 and "gkg-filter-checkpoint-error" in txt, "%s %s" % (code, txt))
    # no matches.jsonl at all stays the no-evidence path (migration refusal), not a crash
    os.remove(mp)
    try:
        _run_fetch_with(st, out, ["a"], lambda u: good, stream="english")
        code = None
    except SystemExit as e:
        code = e.code
    check("959ax ax-2: a missing matches.jsonl is still no evidence (explicit migration)",
          isinstance(code, str) and "explicit migration" in code, str(code))


def test_959az2_f1_f2_manifest_resume_and_read():
    """959az2 F1: run_fetch refuses a resume when a parts manifest exists and every part is missing, before
    any output opens. F2: the manifest is opened directly: FileNotFoundError skips validation (legacy),
    another I/O error is refused even when an exists() probe says no."""
    import unittest.mock as _um
    class A:
        pass
    with tempfile.TemporaryDirectory() as base:
        out, st = os.path.join(base, "out"), os.path.join(base, "st")
        os.makedirs(out); os.makedirs(st)
        open(os.path.join(out, "matches.jsonl.parts.json"), "w").write(json.dumps({"count": 1, "sha256": ["0" * 64]}))
        a = A(); a.out = out; a.state = st; a.start = "20240515"; a.end = "20240516"
        a.aliases = os.path.join(out, "no-such-aliases.csv"); a.themes = None
        code = None
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_fetch(a)
        except SystemExit as e:
            code = e.code
        check("959az2 F1: a manifest with every part missing refuses the resume",
              isinstance(code, str) and "none of them exist" in code, str(code))
        check("959az2 F1: refused before any config or output is written",
              not os.path.exists(os.path.join(st, "config.json")) and not os.path.exists(os.path.join(out, "matches.jsonl")),
              str(os.listdir(st)) + str(os.listdir(out)))
        d2 = os.path.join(base, "legacy"); os.makedirs(d2)
        open(os.path.join(d2, "matches.jsonl"), "wb").write(b"")
        c2 = None
        try:
            G._JoinedJsonl(os.path.join(d2, "matches.jsonl")).validate()
        except SystemExit as e:
            c2 = e.code
        check("959az2 F2: no manifest (FileNotFoundError) is legacy and passes", c2 is None, str(c2))
        d3 = os.path.join(base, "unread"); os.makedirs(d3)
        pth = os.path.join(d3, "matches.jsonl")
        open(pth + ".part0000", "wb").write(b"")
        mp = pth + ".parts.json"
        real_open = open
        def fake_open(f, *a_, **k_):
            if f == mp:
                raise PermissionError(13, "denied")
            return real_open(f, *a_, **k_)
        c3 = None
        with _um.patch("builtins.open", fake_open), _um.patch.object(G.os.path, "exists", lambda q: False if q == mp else os.path.lexists(q)):
            try:
                G._JoinedJsonl(pth).validate()
            except SystemExit as e:
                c3 = e.code
        check("959az2 F2: a non-FileNotFound read error on the manifest is refused", isinstance(c3, str) and "unreadable" in c3, str(c3))
    # 959az2 F12: an over-limit decompressed member is a failed (unfinished) file, never a done one; at the limit it passes
    def _zip(payload):
        zb = io.BytesIO()
        with zipfile.ZipFile(zb, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("a.gkg.csv", payload)
        return zb.getvalue()
    big = _zip(b"x" * 500)
    real_max = G.MAX_MEMBER_BYTES
    try:
        for limit, want_done in ((100, False), (500, True)):
            G.MAX_MEMBER_BYTES = limit
            with tempfile.TemporaryDirectory() as b2:
                st2, out2 = os.path.join(b2, "st"), os.path.join(b2, "out")
                os.makedirs(out2)
                txt, _f = _run_fetch_with(st2, out2, ["n1"], lambda u: big)
                dn = open(os.path.join(st2, "done.txt")).read() if os.path.exists(os.path.join(st2, "done.txt")) else ""
                check("959az2 F12: member of 500 bytes with limit %d -> %s" % (limit, "done" if want_done else "unfinished, not done"),
                      ("n1.gkg.csv.zip" in dn) == want_done and ("unfinished=0" in txt) == want_done, txt[-200:] + "|" + dn)
    finally:
        G.MAX_MEMBER_BYTES = real_max


def test_959ba_f1_f2_f3():
    """959ba F1: one bytes-based reader for both completion ledgers, so a complete non-UTF-8
    record is a safe=0 checkpoint diagnostic (exit 75), not a traceback. F2: the unsafe
    record reaches stdout BEFORE the pool drains in-flight archives. F3: __iter__ re-checks
    each part's digest over the bytes it streams."""
    import hashlib
    import threading
    import unittest.mock as _um
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()

    def setup():
        d = os.path.realpath(_mkd())
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        os.remove(os.path.join(st, "done.txt"))     # n1 is not done: the resume re-fetches it
        return st, out

    def resume(st, out):
        calls = []
        def fetcher(u):
            calls.append(u)
            return good
        try:
            return None, calls, _run_fetch_with(st, out, ["n1"], fetcher, stream="english")[0]
        except SystemExit as e:
            return e.code, calls, getattr(e, "stdout", "")

    # F1: a COMPLETE record that is not UTF-8 in the company done ledger
    st, out = setup()
    with open(os.path.join(st, "done.txt"), "wb") as f:
        f.write(b"n0.gkg.csv.zip\n\xff\xfe bad\n")
    code, calls, text = resume(st, out)
    check("959ba F1: a complete non-UTF-8 done record exits 75 instead of tracing back", code == 75, str(code))
    check("959ba F1: ... before any archive is fetched", calls == [], str(calls))
    check("959ba F1: ... naming done.txt with safe=0",
          "gkg-filter-checkpoint-error safe=0 setup InvalidUtf8Record done.txt line 2" in text, text[-200:])
    # F1: the macro ledger channel (company-only run reads macro_done.txt too)
    st, out = setup()
    with open(os.path.join(st, "macro_done.txt"), "wb") as f:
        f.write(b"n0.gkg.csv.zip\n\xff\n")
    code, calls, text = resume(st, out)
    check("959ba F1: the macro completion ledger refuses the same way",
          code == 75 and calls == [] and "InvalidUtf8Record macro_done.txt line 2" in text, str((code, calls)) + text[-200:])
    # F1: an unterminated non-UTF-8 tail is still dropped, not refused
    st, out = setup()
    with open(os.path.join(st, "done.txt"), "wb") as f:
        f.write(b"\xff\xfe partial")
    code, calls, text = resume(st, out)
    check("959ba F1: an unterminated non-UTF-8 tail is dropped, not refused",
          code is None and len(calls) == 1, str((code, calls)))
    # F1: valid CRLF records stay valid marks
    st, out = setup()
    with open(os.path.join(st, "done.txt"), "wb") as f:
        f.write(b"n1.gkg.csv.zip\r\n")
    code, calls, text = resume(st, out)
    check("959ba F1: CRLF completion records stay valid", code is None and calls == [], str((code, calls)))
    # F1: the reader itself
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "done.txt")
        with open(p, "wb") as f:
            f.write(b"a\r\nb\nunterminated\xff")
        check("959ba F1: the reader keeps complete LF/CRLF records and drops the tail",
              G.read_completion_ledger(p) == {"a", "b"}, str(G.read_completion_ledger(p)))
        check("959ba F1: a missing ledger is empty", G.read_completion_ledger(os.path.join(d, "none")) == set())

    # F2: the unsafe record is on stdout while an in-flight archive is still running
    class A:
        pass
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        release = threading.Event()
        # 959bb F-959-4: the F2 claim is "reported BEFORE the drain", which is only meaningful
        # while an archive is genuinely in flight. These two events prove n2 had started and had
        # not finished when the diagnostic arrived, instead of trusting that the pool ran it.
        n2_started = threading.Event()
        n2_finished = threading.Event()

        def fake(url):
            if url.rsplit("/", 1)[-1].startswith("n2"):
                n2_started.set()
                release.wait(20)   # an archive still in flight when the done-mark fsync fails
                n2_finished.set()
            else:
                # 959cc F11: the first archive proceeds only once the second worker has
                # ENTERED fake() (a bounded wait), so the injected done.txt sync failure
                # genuinely lands while the second archive is in flight; without it the
                # "second archive was still running" check could fail spuriously.
                n2_started.wait(20)
            return good

        orig = (G.list_files, G.fetch)
        G.list_files = lambda specs, s0, e0, skipped=None: [
            ("http://x/n1.gkg.csv.zip", "english"), ("http://x/n2.gkg.csv.zip", "english")]
        G.fetch = lambda url, timeout=90: fake(url)
        a = A()
        a.state, a.out, a.start, a.end = st, out, "20240515", "20240515"
        a.aliases, a.master, a.master_translation = ALIASES_CSV, "m", None
        a.workers, a.budget_seconds, a.themes = 2, 0, None
        done_ident = _ident(os.path.join(st, "done.txt"))
        real_fsync = os.fsync

        def boom_fsync(fd):
            real_fsync(fd)
            if _ident(os.path.join(st, "done.txt")) == (os.fstat(fd).st_dev, os.fstat(fd).st_ino):
                raise OSError(5, "injected done-mark fsync failure")

        buf = io.StringIO()
        result = {}

        def runner():
            os.fsync = boom_fsync
            try:
                with contextlib.redirect_stdout(buf):
                    G.run_fetch(a)
                result["code"] = None
            except SystemExit as e:
                result["code"] = e.code
            finally:
                os.fsync = real_fsync
                G.list_files, G.fetch = orig

        t = threading.Thread(target=runner)
        t.start()
        seen = False
        n2_running_at_record = False
        deadline = time.time() + 8
        while time.time() < deadline:
            if "gkg-filter-checkpoint-error safe=0 OSError" in buf.getvalue():
                seen = True
                # 959bb F-959-4: snapshot the in-flight state AT the moment the record appears
                n2_running_at_record = n2_started.is_set() and not n2_finished.is_set()
                break
            time.sleep(0.02)
        release.set()
        t.join(30)
        check("959ba F2: the unsafe record is on stdout before the pool drains in-flight archives",
              seen, buf.getvalue()[-300:])
        check("959bb F-959-4: the second archive was still running when the record arrived",
              n2_running_at_record,
              "started=%s finished=%s" % (n2_started.is_set(), n2_finished.is_set()))
        check("959ba F2: ... and the run still exits 75 with safe=0",
              result.get("code") == 75, str(result))

    # F3: a part tampered with AFTER validate() is refused while streaming
    with tempfile.TemporaryDirectory() as d:
        pth = os.path.join(d, "matches.jsonl")
        b1, b2 = b'{"a": 1}\n', b'{"b": 2}\n'
        with open(pth + ".part0000", "wb") as f:
            f.write(b1)
        with open(pth + ".part0001", "wb") as f:
            f.write(b2)
        with open(pth + ".parts.json", "w") as f:
            f.write(json.dumps({"count": 2, "sha256": [hashlib.sha256(b1).hexdigest(),
                                                       hashlib.sha256(b2).hexdigest()]}))
        j = G._JoinedJsonl(pth)
        j.validate()
        # 959bb F-959-5: the control must use the VALIDATED reader (j), not a fresh unvalidated
        # instance whose _digests is None and which therefore never re-checks the stream.
        check("959ba F3: intact parts still stream", list(j) == [b1, b2], str(list(j)))
        with open(pth + ".part0001", "wb") as f:
            f.write(b'{"b": 3}\n')   # same length, different bytes
        code = None
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                list(j)
        except SystemExit as e:
            code = e.code
        check("959ba F3: exported bytes that differ from the validated digest are refused",
              isinstance(code, str) and "recorded digest" in code, str(code))
        # legacy: no manifest, no digest to re-check (unchanged behaviour)
        with tempfile.TemporaryDirectory() as d2:
            p2 = os.path.join(d2, "matches.jsonl")
            with open(p2 + ".part0000", "wb") as f:
                f.write(b1)
            check("959ba F3: a manifest-less (legacy) layout still streams",
                  list(G._JoinedJsonl(p2)) == [b1])


def test_959bb_filter_findings():
    """959bb F-959-1: a corrupt done_streams.txt record is a safe=0 checkpoint diagnostic
    (exit 75), not a traceback. F-959-2: --finalize verifies the macro stream itself before it
    replaces any company artifact, so a part whose bytes change after validate() can no longer
    leave a half-exported output directory."""
    import hashlib
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()

    def setup():
        d = os.path.realpath(_mkd())
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        os.remove(os.path.join(st, "done.txt"))     # n1 is not done: the resume re-fetches it
        return st, out

    def resume(st, out):
        """run_fetch over the same state dir, capturing stdout and the exit code."""
        calls = []
        orig = (G.list_files, G.fetch)

        def fetcher(u):
            calls.append(u)
            return good

        G.list_files = lambda specs, s0, e0, skipped=None: [("http://x/n1.gkg.csv.zip", "english")]
        G.fetch = fetcher

        class R:
            pass

        r = R()
        r.state, r.out, r.start, r.end = st, out, "20240515", "20240515"
        r.aliases, r.master, r.master_translation = ALIASES_CSV, "m", None
        r.workers, r.budget_seconds, r.themes = 1, 0, None
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                G.run_fetch(r)
            return None, calls, buf.getvalue()
        except SystemExit as e:
            return e.code, calls, buf.getvalue()
        finally:
            G.list_files, G.fetch = orig

    # ---- F-959-1: a corrupt done_streams.txt record is safe=0 / exit 75 ----
    st, out = setup()
    with open(os.path.join(st, "done_streams.txt"), "wb") as f:
        f.write(b"a.gkg.csv.zip english\n\xff\xfe bad record\n")
    code, calls, text = resume(st, out)
    check("959bb F-959-1: a corrupt done_streams.txt record exits 75 instead of tracing back",
          code == 75, str((code, text[-300:])))
    check("959bb F-959-1: ... before any archive is fetched", calls == [], str(calls))
    check("959bb F-959-1: ... naming done_streams.txt with safe=0",
          "InvalidUtf8Record" in text and "done_streams.txt" in text and "safe=0" in text,
          text[-300:])
    # the valid records in the same ledger are still read (the reader is per record, not per file)
    # 959dd F4: the control must bind the archive resume() actually lists (n1.gkg.csv.zip) and keep its
    # done mark, so the binding is consulted: no fetch, and a discarded binding would demand migration.
    st, out = setup()
    with open(os.path.join(st, "done_streams.txt"), "wb") as f:
        f.write(b"n1.gkg.csv.zip english\n")
    with open(os.path.join(st, "done.txt"), "w") as f:
        f.write("n1.gkg.csv.zip\n")
    code, calls, text = resume(st, out)
    check("959bb F-959-1: a valid binding ledger still resumes normally", code is None, str((code, text[-200:])))
    check("959dd F4: ... the saved n1 binding is consulted: the resume fetches nothing and needs no migration",
          calls == [] and "gkg-filter-migration-refusal" not in text, str((calls, text[-200:])))

    # ---- F-959-2: a macro part altered after validate() is refused before any company write ----
    with tempfile.TemporaryDirectory() as d:
        row = {"gkg_record_id": "R1", "url": "http://x", "date": "20240515000000",
               "stream": "english", "source": "s", "tickers": [], "matched_org_entries": [],
               "reason": "eg_domain", "tone": "0.0", "positive": "1", "negative": "2",
               "word_count": "10", "themes": ""}
        with open(os.path.join(d, "matches.jsonl"), "w") as f:
            f.write(json.dumps(row) + "\n")
        pth = os.path.join(d, "macro_matches.jsonl")
        b1 = b'{"gkg_record_id": "M1"}\n'
        with open(pth + ".part0000", "wb") as f:
            f.write(b1)
        with open(pth + ".parts.json", "w") as f:
            f.write(json.dumps({"count": 1, "sha256": [hashlib.sha256(b1).hexdigest()]}))
        orig_validate = G._JoinedJsonl.validate
        orig_iter = G._JoinedJsonl.__iter__
        vcalls = {"n": 0}
        stream_reached = {"hit": False}

        def tampering_validate(self):
            orig_validate(self)
            vcalls["n"] += 1
            # 959de F-4104: validation only counts calls; the tamper happens in watching_iter,
            # after validation and before the first macro iteration, so a correct
            # implementation that validates once is still tampered with.

        def watching_iter(self):
            stream_reached["hit"] = True
            if not stream_reached.get("tampered") and self.parts:   # bytes change AFTER validate()
                stream_reached["tampered"] = True
                with open(self.parts[0], "wb") as f:
                    f.write(b'{"gkg_record_id": "M2"}\n')
            return orig_iter(self)

        class A:
            pass

        a = A()
        a.out = d
        G._JoinedJsonl.validate = tampering_validate
        G._JoinedJsonl.__iter__ = watching_iter
        code = None
        try:
            G.run_finalize(a)
        except SystemExit as e:
            code = e.code
        finally:
            G._JoinedJsonl.validate = orig_validate
            G._JoinedJsonl.__iter__ = orig_iter
        check("959bb F-959-2: a macro part altered after validate() is refused",
              isinstance(code, str) and "recorded digest" in code, str(code))
        check("959cc F12: the precheck consumed the macro stream (the refusal came from the stream reader)",
              stream_reached["hit"] and vcalls["n"] >= 1, str((stream_reached, vcalls)))
        check("959de N-1731: run_finalize validates the macro parts once (no explicit second validate)",
              vcalls["n"] == 1, str(vcalls))
        check("959bb F-959-2: ... before the company export is replaced",
              not os.path.exists(_pub(d, "matches.csv"))
              and not os.path.exists(_pub(d, "matches.parquet"))
              and not os.path.exists(_pub(d, "alias_hit_summary.csv")),
              str(sorted(os.listdir(d))))
        # control: an intact macro input still finalizes and DOES write the company export
        with open(pth + ".part0000", "wb") as f:
            f.write(b1)
        G.run_finalize(a)
        check("959bb F-959-2: an intact macro input still exports the company channel",
              os.path.exists(_pub(d, "alias_hit_summary.csv")), str(sorted(os.listdir(d))))


def test_959cc_filter_findings():
    """959cc: F1 migration-guidance recovery step, F2 retry-ledger UTF-8 policy,
    F3 member budget held through parsing, F4 manifest-only macro input refused,
    F5 module-load member-budget Condition."""
    import inspect as _i
    import hashlib

    # F1: the legacy-migration guidance names the incomplete-tail removal step
    check("959cc F1: the migration guidance removes an incomplete final record before appending",
          "incomplete final record" in G.__doc__ and "done_streams.txt" in G.__doc__,
          "module docstring")

    # F2: retry ledgers follow the complete-record UTF-8 policy
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "absent.txt")
        with open(p, "wb") as f:
            f.write(b"a\nb\xff\n")
        code, buf = None, io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                G.read_retry_ledger(p)
        except SystemExit as e:
            code = e.code
        check("959cc F2: a complete non-UTF-8 retry-ledger record is a checkpoint failure (safe=0), not a traceback",
              code == G.CHECKPOINT_IO_EXIT and "InvalidUtf8Record" in buf.getvalue()
              and "absent.txt" in buf.getvalue() and "safe=0" in buf.getvalue(),
              str((code, buf.getvalue())))
        with open(p, "wb") as f:
            f.write(b"a\nunterminated")
        check("959cc F2: complete records are kept and the unterminated tail is dropped",
              G.read_retry_ledger(p) == "a\n", repr(G.read_retry_ledger(p)))
        check("959cc F2: a missing retry ledger is empty",
              G.read_retry_ledger(os.path.join(d, "none.txt")) == "", "missing")

    # F3: the member-budget reservation covers process_blob parsing
    src_rf = _i.getsource(G.run_fetch)
    # 959dd F5: behavioural check; a process_blob stub records whether the reservation is held during the call
    zb2 = io.BytesIO()
    with zipfile.ZipFile(zb2, "w") as z:
        z.writestr("a.gkg.csv", b"x" * 4096)
    seen = []
    orig_pb = G.process_blob

    def pb_stub(*aa, **kk):
        seen.append(G._MEMBER_HELD[0])
        return [], [], 0
    G.process_blob = pb_stub
    try:
        d5 = os.path.realpath(_mkd())
        _run_fetch_with(os.path.join(d5, "st"), os.path.join(d5, "out"), ["n1"],
                        lambda u: zb2.getvalue(), stream="english")
    finally:
        G.process_blob = orig_pb
    check("959dd F5: process_blob ran and observed the member_budget reservation held (4096 bytes)",
          seen == [4096], str(seen))
    check("959dd F5: ... and the reservation is released afterwards", G._MEMBER_HELD[0] == 0, str(G._MEMBER_HELD))

    # F4: a present macro parts manifest with no parts/whole file is expected input: refused before writes
    with tempfile.TemporaryDirectory() as d:
        row = {"gkg_record_id": "R1", "url": "http://x", "date": "20240515000000",
               "stream": "english", "source": "s", "tickers": [], "matched_org_entries": [],
               "reason": "eg_domain", "tone": "0.0", "positive": "1", "negative": "2",
               "word_count": "10", "themes": ""}
        with open(os.path.join(d, "matches.jsonl"), "w") as f:
            f.write(json.dumps(row) + "\n")
        pth = os.path.join(d, "macro_matches.jsonl")
        with open(pth + ".parts.json", "w") as f:
            f.write(json.dumps({"count": 1, "sha256": [hashlib.sha256(b"x\n").hexdigest()]}))

        class A:
            pass
        a = A()
        a.out = d
        code = None
        try:
            G.run_finalize(a)
        except SystemExit as e:
            code = e.code
        check("959cc F4: a macro parts manifest with no parts is refused as missing recorded parts",
              isinstance(code, str) and "recorded parts" in code, str(code))
        check("959cc F4: ... before any company artifact is written",
              not os.path.exists(_pub(d, "matches.csv"))
              and not os.path.exists(_pub(d, "matches.parquet"))
              and not os.path.exists(_pub(d, "alias_hit_summary.csv")),
              str(sorted(os.listdir(d))))
        # control: no macro input and no manifest stays company-only and finalizes
        os.unlink(pth + ".parts.json")
        G.run_finalize(a)
        check("959cc F4: company-only finalization is preserved",
              os.path.exists(_pub(d, "alias_hit_summary.csv")), str(sorted(os.listdir(d))))

    # F5: one member-budget Condition, created at module load
    check("959cc F5: the member-budget Condition exists at module load",
          type(G._MEMBER_BUDGET).__name__ == "Condition", str(type(G._MEMBER_BUDGET)))
    src_mb = _i.getsource(G.member_budget)
    check("959cc F5: no lazy first-use creation remains",
          "is None" not in src_mb and "global _MEMBER_BUDGET" not in src_mb, "member_budget source")


def test_959dd_filter_findings():
    """959dd F1: a committed row with stream '' is not stream evidence (migration, not a mismatch refusal).
    F2: an EIO on the macro parts manifest is refused before any company write, not read as absent.
    F3: a record with an unpaired surrogate is counted corrupt instead of stopping the CSV export."""
    import errno
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    name = "n1.gkg.csv.zip"

    def legacy(rows):
        d = os.path.realpath(_mkd())
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["n1"], lambda u: good, stream="english")
        os.remove(os.path.join(st, "done_streams.txt"))
        with open(os.path.join(out, "matches.jsonl"), "w") as f:
            for sm in rows:
                f.write(json.dumps({"file": name, "stream": sm, "gkg_record_id": "x"}) + "\n")
        return st, out

    def run(st, out, stream):
        try:
            _run_fetch_with(st, out, ["n1"], lambda u: good, stream=stream)
            return None, ""
        except SystemExit as e:
            return e.code, getattr(e, "stdout", "")

    # 959dd F20: a zero-row completion records its stream when it is marked done, so only pre-binding (legacy)
    # state can land in legacy_unbound; a fresh zero-row run resumes without migration.
    d20 = os.path.realpath(_mkd())
    st20, out20 = os.path.join(d20, "st"), os.path.join(d20, "out")
    os.makedirs(out20)
    _run_fetch_with(st20, out20, ["n1"], lambda u: good, stream="translation")
    with open(os.path.join(st20, "done_streams.txt")) as f:
        bound20 = f.read().split()
    code, so = run(st20, out20, "translation")
    check("959dd F20: a zero-row archive's stream is recorded at completion and resumes with no migration",
          bound20 == [name, "translation"] and code is None and os.path.getsize(os.path.join(out20, "matches.jsonl")) == 0,
          str((bound20, code, so)))

    st, out = legacy([""])
    code, so = run(st, out, "english")
    check("959dd F1: a committed row with stream '' establishes nothing: migration refusal marker and text",
          isinstance(code, str) and "explicit migration" in code and "different stream" not in code
          and "gkg-filter-migration-refusal" in so, str((code, so)))
    st, out = legacy(["translation"])
    code, so = run(st, out, "english")
    check("959dd F1: a recognised saved stream differing from the listing keeps the mismatch refusal",
          isinstance(code, str) and "stream translation from committed rows" in code
          and "gkg-filter-migration-refusal" not in so, str((code, so)))
    st, out = legacy(["", "english"])
    code, so = run(st, out, "english")
    check("959dd F1: '' beside a recognised stream is ignored and the recognised stream binds",
          code is None, str((code, so)))

    row = {"gkg_record_id": "R1", "url": "http://x", "date": "20240515000000",
           "stream": "english", "source": "s", "tickers": [], "matched_org_entries": [],
           "reason": "eg_domain", "tone": "0.0", "positive": "1", "negative": "2",
           "word_count": "10", "themes": ""}

    class A:
        pass
    # F2: EIO stat on the macro parts manifest
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "matches.jsonl"), "w") as f:
            f.write(json.dumps(row) + "\n")
        pth = os.path.join(d, "macro_matches.jsonl")
        with open(pth + ".parts.json", "w") as f:
            f.write("{}")
        real_stat = os.stat

        def eio_stat(q, *aa, **kk):
            if str(q).endswith(".parts.json"):
                raise OSError(errno.EIO, "Input/output error")
            return real_stat(q, *aa, **kk)
        a = A()
        a.out = d
        code = None
        os.stat = eio_stat
        try:
            G.run_finalize(a)
        except SystemExit as e:
            code = e.code
        finally:
            os.stat = real_stat
        check("959dd F2: an EIO stat on the macro manifest is refused, not read as absent",
              isinstance(code, str) and "refusing" in code, str(code))
        check("959dd F2: ... before any company artifact is written",
              not os.path.exists(_pub(d, "matches.csv"))
              and not os.path.exists(_pub(d, "alias_hit_summary.csv")), str(sorted(os.listdir(d))))
        os.unlink(pth + ".parts.json")
        G.run_finalize(a)
        check("959dd F2: genuinely absent macro input stays a valid company-only finalization",
              os.path.exists(_pub(d, "alias_hit_summary.csv")), str(sorted(os.listdir(d))))

    # F3: unpaired surrogates are corrupt rows
    bad_url = dict(row, url="http://x/\ud800")
    bad_list = dict(row, tickers=["T\udfff"])
    bad_map = dict(row, matched_by_ticker={"T": ["\ud800"]})
    bad_key = dict(row, matched_by_ticker={"\ud800": ["T"]})
    check("959dd F3: _record_ok rejects surrogates in strings, lists and map keys/values",
          not any(G._record_ok(r, G._COMPANY_KEYS) for r in (bad_url, bad_list, bad_map, bad_key))
          and G._record_ok(dict(row, url="http://x/\u00e9\U0001f600"), G._COMPANY_KEYS),
          "record_ok")
    mrow = {"gkg_record_id": "M1", "url": "u", "date": "d", "stream": "english", "source": "s",
            "themes": ["T"], "families": ["F"], "features": ["f"], "geo": ["g"], "tone": "0",
            "positive": "1", "negative": "2", "word_count": "3", "theme_families": {"T": "F"}}
    check("959dd F3: the macro channel rejects a surrogate too and accepts the clean record",
          G._record_ok(mrow, G._MACRO_KEYS)
          and not G._record_ok(dict(mrow, theme_families={"T": "\ud800"}), G._MACRO_KEYS)
          and not G._record_ok(dict(mrow, geo=["\ud800"]), G._MACRO_KEYS), "macro")
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, "matches.jsonl"), "w") as f:
            f.write(json.dumps(row) + "\n")
            f.write(json.dumps(dict(row, gkg_record_id="R2", url="http://x/\ud800")) + "\n")
        a = A()
        a.out = d
        buf = io.StringIO()
        exc = None
        try:
            with contextlib.redirect_stdout(buf):
                G.run_finalize(a)
        except Exception as e:
            exc = e
        check("959dd F3: finalize counts the surrogate row corrupt and completes the export",
              exc is None and "rows=1" in buf.getvalue() and "corrupt_lines_skipped=1" in buf.getvalue(),
              str((exc, buf.getvalue())))


def test_959bc_filter_findings():
    """959bc A3: the aggregate decompressed-bytes budget bounds the pool's total member memory,
    not just each member."""
    import threading

    # 959dd F6: deterministic. Two half-budget reservations are held until a third admission attempt
    # has started; the third must stay blocked, then proceed once the first two release.
    half = G.MEMBER_BUDGET_BYTES // 2
    release_first = threading.Event()
    first_in = [threading.Event(), threading.Event()]
    third_started = threading.Event()
    third_in = threading.Event()
    third_done = threading.Event()

    def holder(i):
        with G.member_budget(half):
            first_in[i].set()
            release_first.wait(30)

    third_waiting = threading.Event()
    _orig_wait = G._MEMBER_BUDGET.wait

    def _wait_spy(*a, **k):
        third_waiting.set()   # 959de N-4405: the third reservation is observed entering its wait
        return _orig_wait(*a, **k)
    G._MEMBER_BUDGET.wait = _wait_spy

    def third():
        third_started.set()
        with G.member_budget(half):
            third_in.set()
        third_done.set()

    h = [threading.Thread(target=holder, args=(i,), daemon=True) for i in range(2)]
    for t in h:
        t.start()
    both_held = all(e.wait(10) for e in first_in)
    t3 = threading.Thread(target=third, daemon=True)
    t3.start()
    started = third_started.wait(10)
    entered_wait = third_waiting.wait(10)   # 959de N-4405: observed, not a sleep
    blocked = entered_wait and (not third_in.is_set()) and G._MEMBER_HELD[0] == 2 * half
    check("959dd F6: two half-budget reservations are held together", both_held and G._MEMBER_HELD[0] >= 2 * half,
          str(G._MEMBER_HELD))
    check("959dd F6: a third reservation that has started stays blocked while two are held",
          started and blocked, str((started, third_in.is_set(), G._MEMBER_HELD)))
    release_first.set()
    G._MEMBER_BUDGET.__dict__.pop("wait", None)
    for t in h:
        t.join(10)
    check("959dd F6: once the first two release, the third proceeds", third_done.wait(10), "third")
    t3.join(10)
    over = [] if blocked else [1]
    check("959bc A3: no more than the budget's worth of members is held at once",
          over == [], str(over))
    # a member larger than the whole budget is admitted alone instead of deadlocking
    done = []

    def big():
        with G.member_budget(G.MEMBER_BUDGET_BYTES * 4):
            done.append(1)

    t = threading.Thread(target=big, daemon=True)
    t.start()
    t.join(10)
    check("959bc A3: an oversized member is admitted alone, not deadlocked", done == [1], str(done))
    check("959bc A3: the budget is fully released afterwards", G._MEMBER_HELD[0] == 0,
          str(G._MEMBER_HELD))


_TMPDIRS = []


def _mkd():
    """959az2 F3: a temp directory registered for removal when the suite ends (main() cleans up)."""
    d = tempfile.mkdtemp()
    _TMPDIRS.append(d)
    return d


def test_959df_filter_findings():
    import urllib.error
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    # R244-01: the retry ledgers are read directly, not behind os.path.exists (an EIO stat reads False).
    d = os.path.realpath(_mkd())
    st, out = os.path.join(d, "st"), os.path.join(d, "out")
    os.makedirs(out)

    def f404(u):
        raise urllib.error.HTTPError(u, 404, "Not Found", None, None)
    _run_fetch_with(st, out, ["a"], f404)
    ab = open(os.path.join(st, "absent.txt")).read().split()
    check("959df R244-01 setup: run 1 recorded the 404 in absent.txt", len(ab) == 1, str(ab))
    _orig_exists = os.path.exists
    os.path.exists = lambda p: False if os.path.basename(str(p)) in ("absent.txt", "absent_urls.txt", "transient.txt") else _orig_exists(p)
    try:
        _o, fetched = _run_fetch_with(st, out, ["a"], f404)
    finally:
        os.path.exists = _orig_exists
    check("959df R244-01: a stat that reports the absent ledger missing does not re-consume the retry budget",
          fetched == [], str(fetched))
    # R244-03: part enumeration errors are surfaced, never read as "no parts"
    d = os.path.realpath(_mkd())
    base = os.path.join(d, "macro_matches.jsonl")
    for n in ("macro_matches.jsonl.part0001", "macro_matches.jsonl.part0000", "macro_matches.jsonl.part00001",
              "macro_matches.jsonl.partX000", "other.jsonl.part0000"):
        open(os.path.join(d, n), "w").close()
    check("959df R244-03: part_files lists exactly the NNNN parts, sorted",
          [os.path.basename(q) for q in G.part_files(base)] == ["macro_matches.jsonl.part0000", "macro_matches.jsonl.part0001"],
          str(G.part_files(base)))
    check("959df R244-03: a missing directory has no parts", G.part_files(os.path.join(d, "nope", "x.jsonl")) == [])
    _orig_ld = os.listdir

    def _eio(p="."):
        raise PermissionError(13, "refused")
    os.listdir = _eio
    code = None
    _buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(_buf):
            G._JoinedJsonl(base)
    except SystemExit as e:
        code = e.code
    finally:
        os.listdir = _orig_ld
    # 959dh F1: a transient enumeration failure is RETRYABLE checkpoint I/O (exit 75 with the
    # safe=0 record), never a string refusal: the worker reads rc 1 plus the refusal marker as a
    # terminal 'refused' and retired a job whose directory merely failed one readdir.
    _recs = [l for l in _buf.getvalue().split("\n") if l.startswith("gkg-filter-checkpoint-error safe=")]
    check("959dh F1: _JoinedJsonl stops with CHECKPOINT_IO_EXIT (retryable) when the directory cannot be enumerated",
          code == G.CHECKPOINT_IO_EXIT, repr(code))
    check("959dh F1: the enumeration failure records safe=0 and no refusal marker",
          _recs == ["gkg-filter-checkpoint-error safe=0 setup PermissionError part_files %s"
                    % os.path.basename(d)]
          and "refusing" not in _buf.getvalue() and "gkg-filter-refusal" not in _buf.getvalue(),
          repr(_buf.getvalue()))
    # the same retryable stop prevents --finalize from writing any company export
    d2 = os.path.realpath(_mkd())
    out2 = os.path.join(d2, "out")
    os.makedirs(out2)
    open(os.path.join(out2, "matches.jsonl"), "w").close()
    class FA:
        pass
    fa = FA()
    fa.out = out2
    fa.state = os.path.join(d2, "st")
    os.listdir = _eio
    code = None
    _buf2 = io.StringIO()
    try:
        with contextlib.redirect_stdout(_buf2):
            G.run_finalize(fa)
    except SystemExit as e:
        code = e.code
    except Exception as e:   # any other failure is not the surfaced stop
        code = "other: %r" % (e,)
    finally:
        os.listdir = _orig_ld
    check("959dh F1: --finalize stops with CHECKPOINT_IO_EXIT on an enumeration error and writes no company export",
          code == G.CHECKPOINT_IO_EXIT and "gkg-filter-checkpoint-error safe=0" in _buf2.getvalue()
          and not any(n.startswith("matches.csv") for n in os.listdir(out2)), repr((code, _buf2.getvalue())))


def test_959de_filter_findings():
    import shutil
    # F-1074: an ABSENT done ledger must not drop committed rows; a present-empty one still does.
    # 959df R244-04: two resumes with the SAME listing, where 'zzz' fails transiently both times so
    # it is never marked done: the retained row of 'zzz' must survive the SECOND resume too (the
    # first resume recreates the ledger, which then lists only 'a'). Exit codes are asserted.
    import urllib.error
    for chan, ledger, mpath in (("company", "done.txt", "matches.jsonl"), ("macro", "macro_done.txt", "macro_matches.jsonl")):
        for present in (False, True):
            d = os.path.realpath(_mkd())
            st, out = os.path.join(d, "st"), os.path.join(d, "out")
            os.makedirs(out)
            _zb = io.BytesIO()
            with zipfile.ZipFile(_zb, "w") as _z:
                _z.writestr("a.gkg.csv", b"")
            _good = _zb.getvalue()

            def _fake(u, _good=_good):
                if "zzz" in u:
                    raise urllib.error.URLError("timed out")
                return _good
            _run_fetch_with(st, out, ["a"], lambda u: _good, themes=THEMES_CSV)   # establishes the config binding
            row = json.dumps({"file": "zzz.gkg.csv.zip", "gkg_record_id": "R1"}) + "\n"
            for nm in ("matches.jsonl", "macro_matches.jsonl"):
                open(os.path.join(out, nm), "w").write(row)
            for nm in ("done.txt", "macro_done.txt"):
                open(os.path.join(st, nm), "w").write("")
            open(os.path.join(st, "done_streams.txt"), "w").write("")
            if not present:
                os.remove(os.path.join(st, ledger))
            codes, kept = [], []
            for _resume in (1, 2):
                try:
                    _run_fetch_with(st, out, ["a", "zzz"], _fake, themes=THEMES_CSV)
                    codes.append(0)
                except SystemExit as e:
                    codes.append(e.code)
                kept.append(open(os.path.join(out, mpath)).read() == row)
            lbl = "%s %s ledger" % (chan, "present-empty" if present else "absent")
            check("959de F-1074 (%s): first resume -> committed rows %s" % (lbl, "reconciled" if present else "preserved"),
                  kept[0] == (not present), str(kept))
            check("959df R244-04 (%s): second resume with the same listing -> row %s" % (lbl, "still reconciled" if present else "still preserved"),
                  kept[1] == (not present), str(kept))
            check("959df R244-04 (%s): both resumes exit with a defined code (0, no swallowed SystemExit)" % lbl,
                  codes == [0, 0], str(codes))
            if not present:
                check("959df R244-02 (%s): the missing-ledger marker is written beside the recreated ledger" % lbl,
                      os.path.exists(os.path.join(st, ledger + ".unreconciled")))
    # F-1156: an unrecognised saved stream value is invalid checkpoint data, not a migration conflict
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as z:
        z.writestr("a.gkg.csv", b"")
    good = zb.getvalue()
    d = os.path.realpath(_mkd())
    st, out = os.path.join(d, "st"), os.path.join(d, "out")
    os.makedirs(out)
    _run_fetch_with(st, out, ["a"], lambda u: good, stream="english")
    open(os.path.join(st, "done_streams.txt"), "w").write("a.gkg.csv.zip englis\n")
    code = None
    try:
        _run_fetch_with(st, out, ["a"], lambda u: good, stream="english")
    except SystemExit as e:
        code = e.code
        so = getattr(e, "stdout", "")
    check("959de F-1156: a corrupt saved stream value exits as invalid checkpoint data (75), not a migration refusal",
          code == G.CHECKPOINT_IO_EXIT and "InvalidStreamValue" in so and "migration-refusal" not in so, str((code, so)))
    # F-1314 / 959df R244-12: behavioral. A parser failure's traceback (process_blob frame and
    # its locals) must be gone by the time the member's reservation is released, i.e. when a
    # waiting operation would be admitted.
    import weakref
    class _Held:
        pass
    refs, released_dead = [], []
    d = os.path.realpath(_mkd())
    st, out = os.path.join(d, "st"), os.path.join(d, "out")
    os.makedirs(out)
    _orig_pb, _orig_mb = G.process_blob, G.member_budget

    def _failing_pb(*args, **kw):
        held = _Held()           # lives in this frame, reachable only via the traceback after the raise
        refs.append(weakref.ref(held))
        raise ValueError("injected parser failure")

    @contextlib.contextmanager
    def _spy(n):
        with _orig_mb(n):
            try:
                yield
            finally:
                released_dead.append(refs[-1]() is None if refs else None)
    G.process_blob, G.member_budget = _failing_pb, _spy
    try:
        try:
            _run_fetch_with(st, out, ["a"], lambda u: good)
        except SystemExit:
            pass
    finally:
        G.process_blob, G.member_budget = _orig_pb, _orig_mb
    check("959df R244-12: the failed member is no longer retained when its reservation is released",
          released_dead == [True], str(released_dead))


def test_959dh_filter_findings():
    """959dh (PR #959 review, INS-FIX-959dh): F1 a transient part-enumeration error is retryable
    checkpoint I/O, never a terminal string refusal; F2 the in-place rebuild guidance clears the
    channel's .unreconciled marker; F3 a failed whole-file stat is not proof that only parts
    exist."""
    import re
    import zipfile

    # ---- F1: part enumeration failure is exit 75 with the checkpoint record ----
    d1 = os.path.realpath(_mkd())
    _o_ld = os.listdir

    def _eio(p="."):
        raise OSError(5, "Input/output error")
    os.listdir = _eio
    _buf = io.StringIO()
    code = None
    try:
        with contextlib.redirect_stdout(_buf):
            G.part_files(os.path.join(d1, "matches.jsonl"))
    except SystemExit as e:
        code = e.code
    finally:
        os.listdir = _o_ld
    check("959dh F1: part_files stops with CHECKPOINT_IO_EXIT on a transient enumeration error",
          code == G.CHECKPOINT_IO_EXIT, repr(code))
    check("959dh F1: the record is safe=0 and no refusal marker is printed",
          _buf.getvalue().split("\n")[0].startswith("gkg-filter-checkpoint-error safe=0 ")
          and "gkg-filter-refusal" not in _buf.getvalue(), repr(_buf.getvalue()))

    # ---- F2: the rebuild guidance clears the channel's OWN .unreconciled marker ----
    def _named(msg):
        return set(re.findall(r"([A-Za-z_]+\.(?:txt|json|jsonl)(?:\.unreconciled)?)", msg))
    with tempfile.TemporaryDirectory() as d:
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["a"], lambda u: b"")
        with open(os.path.join(st, "config.json"), "w") as f:
            f.write("{not json")
        msg = ""
        try:
            _run_fetch_with(st, out, ["a"], lambda u: b"")
        except SystemExit as e:
            msg = str(e.code)
        named = _named(msg)
        check("959dh F2: the company rebuild guidance names done.txt.unreconciled",
              "done.txt.unreconciled" in named, msg)
        check("959dh F2: ... and leaves the other channel's marker out of it",
              "macro_done.txt.unreconciled" not in named, msg)
        st2, out2 = os.path.join(d, "st2"), os.path.join(d, "out2")
        os.makedirs(out2)
        _run_fetch_with(st2, out2, ["a"], lambda u: b"", themes=THEMES_CSV)
        with open(os.path.join(st2, "macro_config.json"), "w") as f:
            f.write("{not json")
        msgm = ""
        try:
            _run_fetch_with(st2, out2, ["a"], lambda u: b"", themes=THEMES_CSV)
        except SystemExit as e:
            msgm = str(e.code)
        namedm = _named(msgm)
        check("959dh F2: the macro rebuild guidance names macro_done.txt.unreconciled",
              "macro_done.txt.unreconciled" in namedm, msgm)
        check("959dh F2: ... and leaves the company marker out of it",
              "done.txt.unreconciled" not in namedm, msgm)
        # the marker's effect: while it exists the next resume keeps rows with no completion
        # mark; clearing it (what the guidance now says) reconciles them.
        zb = io.BytesIO()
        with zipfile.ZipFile(zb, "w") as z:
            z.writestr("b.gkg.csv", b"")
        good = zb.getvalue()
        st3, out3 = os.path.join(d, "st3"), os.path.join(d, "out3")
        os.makedirs(out3)
        _run_fetch_with(st3, out3, ["a"], lambda u: good)
        m3 = os.path.join(out3, "matches.jsonl")
        with open(m3, "a") as f:
            f.write(json.dumps({"file": "zzz.gkg.csv.zip", "gkg_record_id": "R1"}) + "\n")
        open(os.path.join(st3, "done.txt.unreconciled"), "w").close()
        _run_fetch_with(st3, out3, ["b"], lambda u: good)
        kept = open(m3).read()
        os.remove(os.path.join(st3, "done.txt.unreconciled"))
        _run_fetch_with(st3, out3, ["b"], lambda u: good)
        dropped = open(m3).read()
        check("959dh F2: while the marker exists a resume keeps the unmarked row", "zzz" in kept, kept)
        check("959dh F2: clearing the marker reconciles the unmarked row away", "zzz" not in dropped, dropped)

    # ---- F3: a failed whole-file stat is not "the whole file is absent" ----
    d4 = os.path.realpath(_mkd())
    base = os.path.join(d4, "matches.jsonl")
    open(base, "w").close()
    open(base + ".part0000", "w").close()
    _o_stat = os.stat

    def _eio_stat(p, *a, **k):
        if str(p) == base:
            raise OSError(5, "Input/output error")
        return _o_stat(p, *a, **k)
    os.stat = _eio_stat
    msg3 = ""
    try:
        G._JoinedJsonl(base).validate()
    except SystemExit as e:
        msg3 = str(e.code)
    finally:
        os.stat = _o_stat
    check("959dh F3: validate() refuses when the whole file's stat fails instead of validating the parts",
          "cannot determine whether" in msg3 and "both " not in msg3, msg3)
    # control: a genuinely absent whole file still validates as a parts-only layout
    os.remove(base)
    G._JoinedJsonl(base).validate()
    check("959dh F3: control: a FileNotFoundError whole file still validates the parts-only layout", True)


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
        _best = {}   # 959ar ar-1: the duplicate winner is the smallest canonical JSON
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
                seen.add(rid)
                _rk = json.dumps(r, sort_keys=True, ensure_ascii=True)
                if rid not in _best or _rk < _best[rid][0]:
                    _best[rid] = (_rk, t, e, date)
            f.write('{"gkg_record_id": "BROKEN", "u')  # truncated tail
        for _rk, t, e, date in _best.values():
            exp_counts[(t, e)] = exp_counts.get((t, e), 0) + 1
            exp_days.setdefault(t, set()).add(date[:8])
            exp_pair_days.setdefault((t, e), set()).add(date[:8])
        del _best
        # macro channel streams too (macro-heavy fixture)
        exp_tcounts, exp_tdays = {}, {}
        mseen = set()
        _mbest = {}   # 959ar ar-1: smallest canonical JSON wins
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
                mseen.add(rid)
                _mk = json.dumps(r, sort_keys=True, ensure_ascii=True)
                if rid not in _mbest or _mk < _mbest[rid][0]:
                    _mbest[rid] = (_mk, th, date)
        for _mk, th, date in _mbest.values():
            exp_tcounts[th] = exp_tcounts.get(th, 0) + 1
            exp_tdays.setdefault(th, set()).add(date[:8])
        del _mbest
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

                def denied(*args, **kw):
                    raise PermissionError("denied")

                def boom_after(*args, **kw):
                    real(*args, **kw)
                    # the listdir failure is armed at cleanup time only: the
                    # filter's own part lookup (959 fetch-worker) lists the
                    # run dir while reading the inputs
                    os.listdir = denied
                    raise OSError("disk full")
                G._write_rows_into = boom_after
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


def test_geo_upgrade_resume_drops_stale_rows():
    """959 round2: the stale-macro drop must also run on a RESUME after a geo-evidence upgrade
    crashed between the ledger reset and the drop. Run 1 is the upgrade run, stopped in that
    window by a corrupt stream ledger (retryable exit 75): it has already written the new
    config, cleared macro_done.txt, marked it .unreconciled and written the .geo_replay marker,
    and the old rows are still there. Run 2 is the resume and must replace them. The same
    crashed state WITHOUT the marker is the 959de F-1074 preserve case, asserted as the
    boundary."""
    blob = gkg_line(rec="G9", orgs="Nope,1", source="example.com",
                    url="https://example.com/g9", themes="ECON_INFLATION",
                    locs="2#Cairo#EG#EG#31.25#30.05#EG")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("20240515000000.gkg.csv", blob)
    payload = buf.getvalue()
    name = "20240515000000.gkg.csv.zip"
    # both are rows of the PRE-upgrade evidence version: one for the archive the resume replays,
    # one for an archive outside the listing (never replayed, so never dropped).
    stale = {"file": name, "gkg_record_id": "STALE1", "url": "https://example.com/stale", "geo": []}
    foreign = {"file": "20240516000000.gkg.csv.zip", "gkg_record_id": "STALE2",
               "url": "https://example.com/foreign", "geo": []}

    def _crashed_upgrade(keep_marker):
        d = os.path.realpath(_mkd())
        st, out = os.path.join(d, "st"), os.path.join(d, "out")
        os.makedirs(out)
        _run_fetch_with(st, out, ["20240515000000"], lambda u: payload, themes=THEMES_CSV)
        mcfg_path = os.path.join(st, "macro_config.json")
        mcfg = json.load(open(mcfg_path))
        del mcfg["geo_evidence_version"]          # roll the checkpoint back to pre-upgrade
        json.dump(mcfg, open(mcfg_path, "w"))
        with open(os.path.join(out, "macro_matches.jsonl"), "w") as f:
            f.write(json.dumps(stale) + "\n" + json.dumps(foreign) + "\n")
        open(os.path.join(st, "done_streams.txt"), "wb").write(
            name.encode() + b" english\nbad\xff english\n")   # corrupt: exit 75 after the config write
        code = None
        try:
            _run_fetch_with(st, out, ["20240515000000"], lambda u: payload, themes=THEMES_CSV)
        except SystemExit as e:
            code = e.code
        md = os.path.join(st, "macro_done.txt")
        crashed = {
            "code": code,
            "version": json.load(open(mcfg_path)).get("geo_evidence_version"),
            "cleared": open(md).read() == "",
            "unrec": os.path.exists(md + ".unreconciled"),
            "marker": os.path.exists(md + ".geo_replay"),
            "rows": open(os.path.join(out, "macro_matches.jsonl")).read(),
        }
        if not keep_marker:
            os.remove(md + ".geo_replay")
        open(os.path.join(st, "done_streams.txt"), "w").write(name + " english\n")
        _run_fetch_with(st, out, ["20240515000000"], lambda u: payload, themes=THEMES_CSV)
        return crashed, open(os.path.join(out, "macro_matches.jsonl")).read(), \
            os.path.exists(md + ".geo_replay")

    crashed, txt, marker_after = _crashed_upgrade(True)
    check("959 round2: the upgrade run crashes after the ledger reset and before the drop (exit 75)",
          crashed["code"] == G.CHECKPOINT_IO_EXIT, repr(crashed["code"]))
    check("959 round2: that run already wrote the new geo version and cleared the ledger",
          crashed["version"] == G.GEO_EVIDENCE_VERSION and crashed["cleared"]
          and crashed["unrec"], repr(crashed))
    check("959 round2: that run left the geo-replay marker and BOTH old rows (the drop never ran)",
          crashed["marker"] and "STALE1" in crashed["rows"] and "STALE2" in crashed["rows"],
          repr(crashed))
    check("959 round2: the resume drops the stale row of the archive it replays",
          "STALE1" not in txt, txt)
    check("959 round2: the resume keeps the row of an archive it does not replay",
          "STALE2" in txt, txt)
    check("959 round2: the replayed archive's own rows are written",
          "G9" in txt, txt)
    check("959 round2: the marker is cleared once the replay is through", marker_after is False)
    _, txt2, _m2 = _crashed_upgrade(False)
    check("959de F-1074 boundary: the same crashed state without the marker preserves the old rows",
          "STALE1" in txt2 and "STALE2" in txt2, txt2)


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
        open(os.path.join(st, "done_streams.txt"), "w").write(name + " english\n")   # 959au au-2: a completed archive needs its saved stream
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
        # the other archive is a completed one too (959 fetch worker: committed
        # rows with no ledger entry are orphans and are reconciled away)
        _both = name + "\n" + other["file"] + "\n"
        open(os.path.join(st, "done.txt"), "w").write(_both)
        open(os.path.join(st, "done_streams.txt"), "w").write(name + " english\n" + other["file"] + " english\n")   # 959au au-2: a completed archive needs its saved stream
        open(os.path.join(st, "macro_done.txt"), "w").write(_both)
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


def _exported_ids(pub):
    """The gkg_record_id set of a published company export (CSV, or parquet
    when pyarrow is installed)."""
    import csv as _csv
    p = os.path.join(pub, "matches.csv")
    if os.path.exists(p):
        with open(p, newline="") as f:
            return {r["gkg_record_id"] for r in _csv.DictReader(f)}
    p = os.path.join(pub, "matches.parquet")
    if os.path.exists(p):
        import pyarrow.parquet as _pq
        return set(_pq.read_table(p).column("gkg_record_id").to_pylist())
    return set()


def _macro_export(pub):
    """The (gkg_record_id, tone) rows of a published macro export."""
    import csv as _csv
    p = os.path.join(pub, "macro_matches.csv")
    if os.path.exists(p):
        with open(p, newline="") as f:
            return sorted((r["gkg_record_id"], r["tone"]) for r in _csv.DictReader(f))
    p = os.path.join(pub, "macro_matches.parquet")
    if os.path.exists(p):
        import pyarrow.parquet as _pq
        tbl = _pq.read_table(p)
        return sorted(zip(tbl.column("gkg_record_id").to_pylist(),
                          tbl.column("tone").to_pylist()))
    return []


def test_1160_multi_dir_finalize():
    """INS-GDELT-SPLIT-001: --finalize merges shard out dirs (--extra-out) into
    one export with the same (gkg_record_id, url) dedupe as a single-dir run,
    and a dir without the file contributes nothing."""
    def rec(i, tone="1"):
        return {"gkg_record_id": "R%d" % i, "url": "https://e.com/%d" % i,
                "date": "20240515000000", "stream": "english", "source": "e.com",
                "tickers": ["T"], "matched_org_entries": ["x"], "reason": "alias",
                "tone": tone, "positive": "1", "negative": "1", "word_count": "5",
                "themes": ""}

    class A:
        pass

    def finalize(primary, extra=None):
        a = A(); a.out = primary
        if extra is not None:
            a.extra_out = extra
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            G.run_finalize(a)
        return buf.getvalue()

    def lines(rs):
        return b"".join((json.dumps(r) + "\n").encode() for r in rs)

    with tempfile.TemporaryDirectory() as d:
        one = os.path.join(d, "s1"); os.makedirs(one)
        two = os.path.join(d, "s2"); os.makedirs(two)
        empty = os.path.join(d, "s3"); os.makedirs(empty)
        # R1 is in both shards (a re-run overlap), R2 only in the first, R3 only in the second.
        open(os.path.join(one, "matches.jsonl"), "wb").write(lines([rec(1), rec(2)]))
        open(os.path.join(two, "matches.jsonl"), "wb").write(lines([rec(1), rec(3)]))
        out = finalize(one, [two, empty])
        check("1160: two shard dirs merge into one export with the shared row deduped",
              "rows=3" in out, out[-300:])
        check("1160: the merged export is published under the primary out dir",
              "published/matches" in out, out[-200:])
        # rows=3 above is the dedupe proof: the shared row is counted once
        # (4 records across the two dirs, 3 after dedupe).
        check("1160: the shard dir itself is not turned into a second export",
              not os.path.exists(os.path.join(two, "published")), out[-200:])
        # A shard dir with no matches.jsonl contributes nothing and does not fail.
        solo = os.path.join(d, "solo"); os.makedirs(solo)
        open(os.path.join(solo, "matches.jsonl"), "wb").write(lines([rec(4)]))
        out2 = finalize(solo, [empty])
        check("1160: a shard dir without the file is skipped, not an error",
              "rows=1" in out2, out2[-200:])
        # Single-dir finalize (no --extra-out at all) is unchanged.
        plain = os.path.join(d, "plain"); os.makedirs(plain)
        open(os.path.join(plain, "matches.jsonl"), "wb").write(lines([rec(5)]))
        out3 = finalize(plain)
        check("1160: a single out dir with no shard dirs is unchanged",
              "rows=1" in out3, out3[-200:])

        # Round 2 (a): the EXPORT CONTENTS are asserted, not just the stdout.
        ids = _exported_ids(os.path.join(one, "published"))
        check("1160: the merged export holds exactly the deduped rows",
              ids == {"R1", "R2", "R3"}, str(ids))

        # Round 2 (b): a primary dir with no matches.jsonl refuses BEFORE any write.
        blank = os.path.join(d, "blank"); os.makedirs(blank)
        try:
            finalize(blank)
            check("1160: a primary dir with no matches.jsonl refuses", False, "no refusal")
        except SystemExit as exc:
            check("1160: a primary dir with no matches.jsonl refuses",
                  "no matches.jsonl" in str(exc), str(exc))
        check("1160: ... and it wrote nothing",
              not os.path.exists(os.path.join(blank, "published")))

        # Round 2 (c): an explicitly supplied shard that is not there is refused.
        try:
            finalize(one, [os.path.join(d, "not-there")])
            check("1160: a missing --extra-out shard is refused", False, "no refusal")
        except SystemExit as exc:
            check("1160: a missing --extra-out shard is refused",
                  "not a directory" in str(exc), str(exc))

        # Round 2 (d): the macro duplicate winner is order-independent, including
        # two rows that both carry geo_core (the old code kept whichever arrived
        # first, because its UPDATE excluded the stored row).
        def mrec(tone, geo_core=True):
            r = {"gkg_record_id": "M1", "url": "https://e.com/m",
                 "date": "20240515000000", "stream": "english", "source": "e.com",
                 "themes": ["T"], "families": ["F"], "features": [], "geo": [],
                 "theme_families": {"T": "F"}, "tone": tone, "positive": "1",
                 "negative": "1", "word_count": "5"}
            if geo_core:
                r["geo_core"] = "1"
            return r

        def macro_dir(name, row):
            dd = os.path.join(d, name); os.makedirs(dd, exist_ok=True)
            open(os.path.join(dd, "matches.jsonl"), "wb").write(lines([rec(9)]))
            open(os.path.join(dd, "macro_matches.jsonl"), "wb").write(
                (json.dumps(row) + "\n").encode())
            return dd

        m_a = macro_dir("ma", mrec("1"))
        m_b = macro_dir("mb", mrec("9"))
        got = []
        for order in ([m_a, m_b], [m_b, m_a]):
            primary, extras = order[0], order[1:]
            finalize(primary, extras)
            got.append(_macro_export(os.path.join(primary, "published")))
        # _dup_rank is the canonical JSON text, so the same row wins either way.
        check("1160: the macro duplicate winner is order-independent",
              got[0] == got[1] and got[0] == [("M1", "1")], str(got))


def main():
    try:
        _main_tests()
    finally:
        import shutil
        for _d in _TMPDIRS:
            shutil.rmtree(_d, ignore_errors=True)


def _main_tests():
    for fn in (test_1160_multi_dir_finalize, test_959de_filter_findings, test_959ba_f1_f2_f3, test_959az2_f1_f2_manifest_resume_and_read, test_959ay_f1_docstring_rebind, test_959ay_f2_stream_label, test_959ao_1_ledger_has_marks_terminated_only, test_959ai_filter, test_959aj_filter, test_959am_stream_binding, test_959ap_1_binding_follows_the_committing_stream, test_959aq_2_macro_ledger_guards_the_stream_without_themes, test_959am_finalize_rejoins_parts, test_959aq_finalize_parts_and_records, test_959as_2_stream_binding_precedes_absence_hint, test_959aw_5_company_line_anchor, test_959aw_1_invalid_utf8_resume_policy, test_959ar_1_duplicate_winner_is_order_independent, test_959at_filter, test_959au_1_late_404_is_retryable, test_959au_3_fetch_refuses_part_files_without_whole, test_959au_2_legacy_stream_from_committed_rows, test_crash_recovery_tail, test_alias_table_loads, test_match_orgs_real,
               test_match_orgs_blocks_and_noise, test_pilot_six_fixes,
               test_process_blob, test_macro_filter, test_list_files_and_range,
               test_fetch_guards, test_config_binding,
               test_config_atomic_and_restart, test_restart_and_finalize,
               test_unfinished_vs_absent, test_consumed_futures_are_released, test_959ah_stat_failures_and_offline_refusal, test_absent_persisted_and_skipped, test_absent_flushed_before_fsync,
               test_state_dir_fsynced_after_checkpoint_files_open,
               test_new_directories_and_their_parents_fsynced, test_transient_failures_do_not_starve_later_files, test_budget_marker_only_when_files_remain, test_checkpoint_io_failure_and_rebind_text, test_rebind_retries_previously_absent_basename, test_959k_setup_and_close_failures, test_959l_reads_retryable_and_replay_reconciled, test_959m_f1_reconcile_streams, test_959n_filter_f1_f2_f3, test_959r_filter_f2_f3, test_959s_filter_f1_f2, test_959t_filter_f1_f2, test_959u_f1_host_scheme_before_registration, test_959v_offline_refuses_unresolved_listing, test_959w_f1_malformed_in_window_master_line, test_959x_f1_state_dir_resolved_once, test_959y_filter_f1_f2_f3, test_959y_f12_redirects, test_959z_filter_n1_n2, test_959aa_filter_n1_n2_n3, test_959ab_filter_a_b, test_959ac_filter_1_2, test_959ad_filter, test_959ae_filter, test_959af_1_slow_first_archive_does_not_block_later_ones, test_959ax_filter, test_959ax_tracemalloc_helper,
               test_959bc_filter_findings,
               test_959dd_filter_findings,
               test_959cc_filter_findings,
               test_959bb_filter_findings,
               test_959df_filter_findings,
               test_959dh_filter_findings,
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
               test_geo_upgrade_resume_drops_stale_rows,
               test_legacy_geo_core_replay,
               test_replay_replaces_prior_macro_rows):
        fn()
    print("test_gdelt_gkg_filter: %d passed, %d failed"
          % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
