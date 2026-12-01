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
        summary = list(csv.reader(open(os.path.join(out, "alias_hit_summary.csv"))))
        check("summary header", summary[0] == ["ticker", "org_entry", "rows",
                                               "ticker_distinct_days"])
        check("dedupe on finalize", summary[1][2] == "1", str(summary[1]))
        check("final output written",
              os.path.exists(os.path.join(out, "matches.parquet"))
              or os.path.exists(os.path.join(out, "matches.csv")))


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
        rows = list(csv.reader(open(os.path.join(out, "matches.csv"))))\
            if os.path.exists(os.path.join(out, "matches.csv")) else None
        summ = list(csv.reader(open(os.path.join(out, "alias_hit_summary.csv"))))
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
        parquet_path = os.path.join(out, "matches.parquet")
        csv_path = os.path.join(out, "matches.csv")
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
        mp = os.path.join(out, "macro_matches.parquet")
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
            mrows = _mcsv(os.path.join(out, "macro_matches.csv"))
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
        summ = list(csv.reader(open(os.path.join(out, "alias_hit_summary.csv"))))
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
        msumm = list(csv.reader(open(os.path.join(out, "macro_theme_summary.csv"))))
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
        summ = list(csv.reader(open(os.path.join(out, "alias_hit_summary.csv"))))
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
              os.path.exists(os.path.join(out, "alias_hit_summary.csv")))
    # Windows cannot unlink an open sqlite db: probe is POSIX only
    with tempfile.TemporaryDirectory() as out:
        if os.name == "nt":
            return
        _fin_rows(out)
        a.out = out
        real = G._finalize_write_rows

        def steal(*args, **kw):
            res = real(*args, **kw)
            for n in os.listdir(out):  # another finalizer deleted our db
                if n.startswith(".finalize-") and n.endswith(".db"):
                    os.unlink(os.path.join(out, n))
            return res
        G._finalize_write_rows = steal
        try:
            err = None
            try:
                G.run_finalize(a)
            except Exception as e:  # FileNotFoundError before the fix
                err = e
        finally:
            G._finalize_write_rows = real
        check("finalize survives scratch db deleted underneath it", err is None, repr(err))
        check("outputs written despite stolen db",
              os.path.exists(os.path.join(out, "alias_hit_summary.csv")))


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


def test_finalize_outputs_paired_atomic():
    """INS-FIX-1049e D2: matches output is only replaced together with its
    summary. A failure after matches is staged but before the summary is
    written leaves the previous matches/summary pair untouched."""
    class A:
        pass
    a = A()
    # Exercise both lock modes on hosts with fcntl too (INS-FIX-1051 F6).
    modes = [True, False] if G.fcntl is not None else [False]
    for locked in modes:
        tag = "locked" if locked else "unlocked"
        saved_fcntl = G.fcntl
        try:
            with tempfile.TemporaryDirectory() as out:
                _fin_rows(out)
                a.out = out
                old_m = os.path.join(out, _matches_name())
                old_s = os.path.join(out, "alias_hit_summary.csv")
                with open(old_m, "wb") as f:
                    f.write(b"OLD-MATCHES")
                with open(old_s, "w") as f:
                    f.write("OLD-SUMMARY")
                real = G._finalize_write_rows

                def boom_after(*args, **kw):
                    real(*args, **kw)
                    raise OSError("disk full")
                if not locked:
                    G.fcntl = None
                G._finalize_write_rows = boom_after
                try:
                    raised = False
                    try:
                        with contextlib.redirect_stderr(io.StringIO()):
                            G.run_finalize(a)
                    except OSError:
                        raised = True
                finally:
                    G._finalize_write_rows = real
                check("simulated write failure propagates " + tag, raised)
                check("old matches untouched on failure " + tag,
                      _read(old_m) == b"OLD-MATCHES")
                check("old summary untouched on failure " + tag,
                      _read(old_s) == b"OLD-SUMMARY")
                # The failed run's own stages are dropped in BOTH lock modes
                # (INS-FIX-1051 F7); retry without deleting leftovers first.
                left = [n for n in os.listdir(out) if n.startswith(".finalize-stage-")]
                check("no staged leftovers " + tag, left == [], str(left))
                with contextlib.redirect_stderr(io.StringIO()):
                    G.run_finalize(a)
                check("successful run replaces both " + tag,
                      _read(old_s).startswith(b"ticker,") and
                      b"OLD" not in _read(old_m))
                check("success run leaves exactly one matches format " + tag,
                      sorted(n for n in os.listdir(out) if n.startswith("matches.")
                             and n != "matches.jsonl") == [_matches_name()])
        finally:
            G.fcntl = saved_fcntl


def test_publish_rollback_on_replace_failure():
    """INS-FIX-1049f F2/A3: the pair switches as one unit. The second
    os.replace fails AFTER the first already landed; the first final must be
    restored, and a final that did not exist before must be removed."""
    class A:
        pass
    a = A()
    real_replace = os.replace
    modes = [True, False] if G.fcntl is not None else [False]  # INS-FIX-1051 F6
    for had_old in (True, False):
        for locked in modes:
            saved_fcntl = G.fcntl
            try:
                if not locked:
                    G.fcntl = None
                with tempfile.TemporaryDirectory() as out:
                    _fin_rows(out)
                    a.out = out
                    old_m = os.path.join(out, _matches_name())
                    old_s = os.path.join(out, "alias_hit_summary.csv")
                    if had_old:
                        with open(old_m, "wb") as f:
                            f.write(b"OLD-MATCHES")
                        with open(old_s, "wb") as f:
                            f.write(b"OLD-SUMMARY")

                    def flaky(src, dst, *x, **k):
                        if os.path.basename(src) == ".finalize-stage-alias_hit_summary.csv":
                            raise OSError("replace failed")
                        return real_replace(src, dst, *x, **k)
                    os.replace = flaky
                    try:
                        raised = False
                        try:
                            with contextlib.redirect_stderr(io.StringIO()):
                                G.run_finalize(a)
                        except OSError as e:
                            raised = "replace failed" in str(e)
                    finally:
                        os.replace = real_replace
                    tag = ("with old pair" if had_old else "with no old pair")
                    tag += " " + ("locked" if locked else "unlocked")
                    check("second replace failure propagates " + tag, raised)
                    if had_old:
                        check("matches restored after partial publish " + tag,
                              _read(old_m) == b"OLD-MATCHES")
                        check("summary still old after partial publish " + tag,
                              _read(old_s) == b"OLD-SUMMARY")
                    else:
                        check("new matches removed when no old pair existed " + tag,
                              not os.path.exists(old_m) and not os.path.exists(old_s))
                    check("no stage or backup leftovers " + tag,
                          [n for n in os.listdir(out)
                           if n.startswith((".finalize-stage-", ".finalize-bak-"))]
                          == [], str(os.listdir(out)))
            finally:
                G.fcntl = saved_fcntl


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
                real = G._finalize_write_rows
                real_listdir = os.listdir

                def boom_after(*args, **kw):
                    real(*args, **kw)
                    raise OSError("disk full")

                def denied(*args, **kw):
                    raise PermissionError("denied")
                G._finalize_write_rows = boom_after
                os.listdir = denied
                err = None
                try:
                    try:
                        with contextlib.redirect_stderr(io.StringIO()):
                            G.run_finalize(a)
                    except BaseException as e:
                        err = e
                finally:
                    G._finalize_write_rows = real
                    os.listdir = real_listdir
                check("original error not masked by listdir failure " + tag,
                      isinstance(err, OSError) and not isinstance(err, PermissionError)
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
            pf = pq.ParquetFile(os.path.join(out, "matches.parquet"))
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


def test_staged_writes_refuse_symlinks():
    """INS-FIX-1049f A1: a symlink planted at a predictable staging path is
    never followed; the victim file stays intact."""
    class A:
        pass
    a = A()
    with tempfile.TemporaryDirectory() as out, tempfile.TemporaryDirectory() as vdir:
        _fin_rows(out)
        a.out = out
        victim = os.path.join(vdir, "victim.txt")
        with open(victim, "w") as f:
            f.write("VICTIM")
        planted = [_try_symlink(victim, os.path.join(out, name))
                   for name in (".finalize-stage-" + _matches_name(),
                                ".finalize-stage-alias_hit_summary.csv")]
        if G.fcntl is not None and all(planted):  # stale-stage unlink needs the finalize lock
            G.run_finalize(a)
            check("symlink target not written through", open(victim).read() == "VICTIM")
            check("outputs written despite planted symlinks",
                  os.path.isfile(os.path.join(out, "alias_hit_summary.csv"))
                  and not os.path.islink(os.path.join(out, "alias_hit_summary.csv")))
        # unlocked: an existing staging path may be a live peer's -> refuse
        if not os.path.lexists(os.path.join(out, ".finalize-stage-" + _matches_name())):
            if not _try_symlink(victim, os.path.join(out, ".finalize-stage-" + _matches_name())):
                with open(os.path.join(out, ".finalize-stage-" + _matches_name()), "w") as f:
                    f.write("PEER")  # symlinks denied here: a plain file is the same refusal
        raised = False
        try:
            G._open_stage(os.path.join(out, ".finalize-stage-" + _matches_name()), False)
        except RuntimeError:
            raised = True
        check("exclusive create refuses an existing path when unlocked", raised)
        check("victim still intact", open(victim).read() == "VICTIM")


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
              os.path.isfile(os.path.join(out, "alias_hit_summary.csv")))
        # a peer's staging file makes the unlocked finalizer abort, intact
        peer_stage = os.path.join(out, ".finalize-stage-alias_hit_summary.csv")
        with open(peer_stage, "w") as f:
            f.write("PEER")
        G.fcntl = None
        try:
            raised = False
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                try:
                    G.run_finalize(a)
                except RuntimeError:
                    raised = True
        finally:
            G.fcntl = saved
        check("unlocked finalizer aborts on a peer staging file", raised)
        check("peer staging file left intact", open(peer_stage).read() == "PEER")


def test_publish_restore_failure_keeps_backup():
    """INS-FIX-1049h M1: second replace fails AND restoring the first fails:
    the error surfaces, names the backup, and the backup is kept (also past
    the finalize sweep)."""
    class A:
        pass
    a = A()
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        a.out = out
        mname = _matches_name()
        old_m = os.path.join(out, mname)
        with open(old_m, "wb") as f:
            f.write(b"OLD-MATCHES")
        with open(os.path.join(out, "alias_hit_summary.csv"), "w") as f:
            f.write("OLD-SUMMARY")
        real = os.replace

        def flaky(src, dst, *x, **kw):
            if ".finalize-stage-alias_hit_summary" in os.path.basename(src):
                raise OSError("replace failed")
            if ".finalize-bak-" in os.path.basename(src) and dst == old_m:
                raise OSError("restore failed")
            return real(src, dst, *x, **kw)
        os.replace = flaky
        G._RETAINED_BACKUPS.clear()
        msg = None
        try:
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    G.run_finalize(a)
            except RuntimeError as e:
                msg = str(e)
        finally:
            os.replace = real
        bak = os.path.join(out, ".finalize-bak-" + mname)
        check("restore failure raised, not swallowed", msg is not None)
        check("error names the kept backup", msg is not None and bak in msg, str(msg))
        check("recovery backup retained with old content",
              os.path.exists(bak) and _read(bak) == b"OLD-MATCHES")
        G._RETAINED_BACKUPS.clear()


def test_publish_interrupt_between_replace_and_record():
    """INS-FIX-1049h m1: KeyboardInterrupt right after a rename still leaves
    a consistent (old, old) pair."""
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

        def intr(src, dst, *x, **kw):
            r = real(src, dst, *x, **kw)
            if dst.endswith("s.csv") and ".finalize-stage-" in src:
                raise KeyboardInterrupt()
            return r
        os.replace = intr
        got = False
        try:
            try:
                G._publish_staged(out, pairs)
            except KeyboardInterrupt:
                got = True
        finally:
            os.replace = real
        check("interrupt propagates", got)
        check("pair consistent after interrupt",
              all(_read(os.path.join(out, n)) == c for n, c in olds.items()))


def test_finalize_unlocked_keeps_peer_stage():
    """INS-FIX-1049h m2: without the lock, a peer's live stage at one of our
    staged paths (created after we published) is not deleted."""
    class A:
        pass
    a = A()
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        a.out = out
        peer = os.path.join(out, ".finalize-stage-alias_hit_summary.csv")
        real = G._publish_staged

        def publish_then_peer(o, pairs):
            real(o, pairs)
            with open(peer, "w") as f:
                f.write("PEER")
        saved = G.fcntl
        G.fcntl = None
        G._publish_staged = publish_then_peer
        try:
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                G.run_finalize(a)
        finally:
            G.fcntl = saved
            G._publish_staged = real
        check("unlocked finalizer leaves peer's live stage",
              os.path.exists(peer) and open(peer).read() == "PEER")


def test_finalize_preserves_report_mode():
    """INS-FIX-1049h t1: a mode-0600 report stays 0600 after finalize."""
    if os.name == "nt":
        return
    class A:
        pass
    a = A()
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        a.out = out
        paths = [os.path.join(out, _matches_name()),
                 os.path.join(out, "alias_hit_summary.csv")]
        for p in paths:
            with open(p, "w") as f:
                f.write("OLD")
            os.chmod(p, 0o600)
        old_umask = os.umask(0)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_finalize(a)
        finally:
            os.umask(old_umask)
        check("restricted reports keep mode 0600 after finalize",
              all(os.stat(p).st_mode & 0o777 == 0o600 for p in paths),
              str([oct(os.stat(p).st_mode & 0o777) for p in paths]))


def test_symlink_denied_is_skipped():
    """INS-FIX-1051 F6: a platform that denies os.symlink must not abort the
    run; the symlink test degrades instead of raising out of main()."""
    real = os.symlink

    def denied(*a, **k):
        raise OSError("symlinks denied")
    os.symlink = denied
    try:
        raised = None
        try:
            test_staged_writes_refuse_symlinks()
        except BaseException as e:  # noqa: BLE001
            raised = e
    finally:
        os.symlink = real
    check("symlink-denied platform does not abort the suite", raised is None, repr(raised))


def _two_reports(out, mode):
    paths = [os.path.join(out, _matches_name()), os.path.join(out, "alias_hit_summary.csv")]
    for p in paths:
        with open(p, "w") as f:
            f.write("OLD")
        os.chmod(p, mode)
    return paths


def test_stage_created_with_report_mode():
    """INS-FIX-1051 F2: the stage is never wider than the report it replaces,
    from creation on; a failed mode change aborts instead of publishing."""
    if os.name == "nt":
        return
    class A:
        pass
    old_umask = os.umask(0)
    try:
        with tempfile.TemporaryDirectory() as out:
            _fin_rows(out)
            paths = _two_reports(out, 0o600)
            staged = os.path.join(out, ".finalize-stage-" + os.path.basename(paths[0]))
            fd = G._open_stage(staged, True)
            try:
                check("stage opened at the report's mode, before any data",
                      os.fstat(fd).st_mode & 0o777 == 0o600, oct(os.fstat(fd).st_mode & 0o777))
            finally:
                os.close(fd)
                os.unlink(staged)
        with tempfile.TemporaryDirectory() as out:
            _fin_rows(out)
            paths = _two_reports(out, 0o600)
            a = A()
            a.out = out
            real_chmod, real_fchmod = os.chmod, getattr(os, "fchmod", None)

            def bad(*x, **k):
                raise OSError("chmod denied")
            os.chmod = bad
            if real_fchmod:
                os.fchmod = bad
            raised = False
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    try:
                        G.run_finalize(a)
                    except OSError:
                        raised = True
            finally:
                os.chmod = real_chmod
                if real_fchmod:
                    os.fchmod = real_fchmod
            check("chmod failure aborts finalize", raised)
            check("reports untouched after chmod failure",
                  all(_read(p) == b"OLD" for p in paths))
            check("no stage left after chmod failure",
                  not [n for n in os.listdir(out) if n.startswith(".finalize-stage-")])
    finally:
        os.umask(old_umask)


def test_retained_backup_survives_fresh_process():
    """INS-FIX-1051 F3: a backup kept after a failed restore is still there
    after a later run in a fresh process (empty _RETAINED_BACKUPS)."""
    class A:
        pass
    a = A()
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        a.out = out
        mname = _matches_name()
        old_m = os.path.join(out, mname)
        with open(old_m, "wb") as f:
            f.write(b"OLD-MATCHES")
        with open(os.path.join(out, "alias_hit_summary.csv"), "w") as f:
            f.write("OLD-SUMMARY")
        real = os.replace

        def flaky(src, dst, *x, **kw):
            if ".finalize-stage-alias_hit_summary" in os.path.basename(src):
                raise OSError("replace failed")
            if ".finalize-bak-" in os.path.basename(src) and dst == old_m:
                raise OSError("restore failed")
            return real(src, dst, *x, **kw)
        os.replace = flaky
        G._RETAINED_BACKUPS.clear()
        try:
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    G.run_finalize(a)
            except RuntimeError:
                pass
        finally:
            os.replace = real
        bak = os.path.join(out, ".finalize-bak-" + mname)
        check("backup retained by first run", os.path.exists(bak))
        G._RETAINED_BACKUPS.clear()  # a new process knows nothing in memory
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_finalize(a)
        except RuntimeError:
            pass  # refusing to run over a retained backup is acceptable
        check("retained backup survives a later run in a fresh process",
              os.path.exists(bak) and _read(bak) == b"OLD-MATCHES")
        G._RETAINED_BACKUPS.clear()


def test_backup_copy_is_private_during_copy():
    """INS-FIX-1051 F4: when hard-linking fails and the backup is copied, a
    0600 report's backup is never world-readable, even mid-copy."""
    if os.name == "nt":
        return
    old_umask = os.umask(0)
    try:
        with tempfile.TemporaryDirectory() as out:
            paths = _two_reports(out, 0o600)
            pairs = []
            for p in paths:
                st = os.path.join(out, ".finalize-stage-" + os.path.basename(p))
                with open(st, "w") as f:
                    f.write("NEW")
                pairs.append((st, os.path.basename(p)))
            seen = []
            real_link, real_stat = os.link, shutil.copystat

            def nolink(*x, **k):
                raise OSError("links unsupported")

            def spy(src, dst, *x, **k):
                if ".finalize-bak-" in dst:
                    seen.append(os.stat(dst).st_mode & 0o777)
                return real_stat(src, dst, *x, **k)
            os.link, shutil.copystat = nolink, spy
            try:
                G._publish_staged(out, pairs)
            finally:
                os.link, shutil.copystat = real_link, real_stat
            check("backup copy private before source mode applied",
                  bool(seen) and all(m & 0o077 == 0 for m in seen), str([oct(m) for m in seen]))
    finally:
        os.umask(old_umask)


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


def test_sigkill_mid_switch_keeps_marked_backups():
    _sigkill_mid_switch(False)
    _sigkill_mid_switch(True)  # copy fallback reaches the same phase


def test_unmarked_legacy_backup_never_deleted():
    """INS-FIX-1051 A1: an unmarked backup left by an older generation is
    neither deleted by publish nor by the finalize sweep."""
    class A:
        pass
    a = A()
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        a.out = out
        bak = os.path.join(out, ".finalize-bak-" + _matches_name())
        with open(bak, "wb") as f:
            f.write(b"LEGACY")
        G._RETAINED_BACKUPS.clear()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                G.run_finalize(a)
        except RuntimeError:
            pass
        check("unmarked backup survives finalize",
              os.path.exists(bak) and _read(bak) == b"LEGACY")
        check("no new pair published over an unrecoverable mix",
              not os.path.exists(os.path.join(out, _matches_name())))


def test_mark_retained_failure_is_surfaced():
    """INS-FIX-1051: a marker that cannot be written is an error, not a
    silent in-memory-only protection; publish aborts before switching."""
    if os.name == "nt":
        return
    with tempfile.TemporaryDirectory() as out:
        paths = _two_reports(out, 0o644)
        pairs = _stage_pairs(out, paths)
        real_open = os.open

        def deny(path, *x, **k):
            if str(path).endswith(G._RETAINED_SUFFIX):
                raise OSError(13, "denied")
            return real_open(path, *x, **k)
        os.open = deny
        try:
            try:
                G._mark_retained(os.path.join(out, ".finalize-bak-x"))
                raised = False
            except OSError:
                raised = True
            check("_mark_retained surfaces marker failure", raised)
            try:
                G._publish_staged(out, pairs)
                aborted = False
            except OSError:
                aborted = True
        finally:
            os.open = real_open
        check("publish aborts when a backup cannot be marked", aborted)
        check("finals untouched after marker failure",
              all(_read(p) == b"OLD" for p in paths))
        G._RETAINED_BACKUPS.clear()


def test_publish_preserves_report_group_or_guards():
    """INS-FIX-1051 A2: the published file keeps the replaced report's group;
    when the group cannot be set and the report is group-accessible, publish
    fails closed instead of widening the reader group."""
    if os.name == "nt" or not hasattr(os, "chown"):
        return
    real_chown = os.chown
    for mode, expect_abort in ((0o660, True), (0o600, False)):
        with tempfile.TemporaryDirectory() as out:
            paths = _two_reports(out, mode)
            gid = os.stat(paths[0]).st_gid
            calls = []

            def deny(path, uid, g, *x, **k):
                calls.append((str(path), g))
                raise PermissionError(1, "not a member")
            os.chown = deny
            try:
                try:
                    G._publish_staged(out, _stage_pairs(out, paths))
                    aborted = False
                except (RuntimeError, OSError):
                    aborted = True
            finally:
                os.chown = real_chown
            check("group preserved or guarded mode=%o" % mode,
                  aborted == expect_abort, "aborted=%s" % aborted)
            check("chown to the report group attempted mode=%o" % mode,
                  any(g == gid for _, g in calls))
            if expect_abort:
                check("finals untouched after group guard",
                      all(_read(p) == b"OLD" for p in paths))


def test_unlocked_failed_run_cleans_own_stage_and_retries():
    """INS-FIX-1051 F7: without fcntl a failed run removes its own stage so
    the next run is not blocked by it."""
    class A:
        pass
    a = A()
    with tempfile.TemporaryDirectory() as out:
        _fin_rows(out)
        a.out = out
        saved, real = G.fcntl, G._publish_staged
        G.fcntl = None

        def boom(o, pairs):
            raise RuntimeError("publish boom")
        G._publish_staged = boom
        failed = False
        try:
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                try:
                    G.run_finalize(a)
                except RuntimeError:
                    failed = True
        finally:
            G._publish_staged = real
        check("first unlocked run failed", failed)
        check("failed unlocked run leaves no stage of its own",
              not [n for n in os.listdir(out) if n.startswith(".finalize-stage-")],
              str(os.listdir(out)))
        ok = True
        try:
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                G.run_finalize(a)
        except RuntimeError as e:
            ok = False
        finally:
            G.fcntl = saved
        check("next unlocked run retries and publishes", ok
              and os.path.isfile(os.path.join(out, "alias_hit_summary.csv")))


def test_preserve_access_strips_inherited_acl_when_report_has_none():
    """INS-FIX-1051 F1/ARCH-1: when the replaced report has no access ACL,
    inherited named entries on the new file are removed; when it has one, the
    ACL is copied instead."""
    if not hasattr(os, "getxattr"):
        return
    with tempfile.TemporaryDirectory() as out:
        ref = os.path.join(out, "ref")
        path = os.path.join(out, "path")
        for p in (ref, path):
            with open(p, "w") as f:
                f.write("x")
        real_get, real_rm, real_set = os.getxattr, os.removexattr, os.setxattr
        calls = {"rm": [], "set": []}

        def rm(p, name, *x, **k):
            calls["rm"].append((p, name))

        def st(p, name, value, *x, **k):
            calls["set"].append((p, name, value))

        def no_acl(p, *x, **k):
            raise OSError(61, "no data")  # ENODATA: no access ACL on ref
        os.getxattr, os.removexattr, os.setxattr = no_acl, rm, st
        try:
            G._preserve_access(path, ref)
        finally:
            os.getxattr, os.removexattr, os.setxattr = real_get, real_rm, real_set
        check("inherited ACL stripped when report has none",
              calls["rm"] == [(path, G._ACL_XATTR)], str(calls))
        check("no ACL copied when report has none", calls["set"] == [])
        calls["rm"].clear()

        def has_acl(p, *x, **k):
            return b"acl-bytes"
        os.getxattr, os.removexattr, os.setxattr = has_acl, rm, st
        try:
            G._preserve_access(path, ref)
        finally:
            os.getxattr, os.removexattr, os.setxattr = real_get, real_rm, real_set
        check("report ACL copied when present",
              calls["set"] == [(path, G._ACL_XATTR, b"acl-bytes")], str(calls))
        check("inherited ACL left alone when report has one", calls["rm"] == [])


def test_backup_copy_via_temp_never_exposes_partial_backup():
    """INS-FIX-1051 F2: with hard links unavailable the backup is copied to a
    private temp and renamed into place only after the copy closed and its
    metadata is set; an interrupt mid-copy leaves nothing at the recovery
    pathname, and a stale temp never blocks the next publish."""
    if os.name == "nt":
        return
    with tempfile.TemporaryDirectory() as out:
        paths = _two_reports(out, 0o600)
        pairs = _stage_pairs(out, paths)
        real_link, real_copy = os.link, shutil.copyfileobj

        def nolink(*x, **k):
            raise OSError("links unsupported")

        def boom(fin, fout, *x, **k):
            fout.write(b"PARTIAL")
            raise KeyboardInterrupt()
        os.link, shutil.copyfileobj = nolink, boom
        err = None
        try:
            try:
                G._publish_staged(out, pairs)
            except KeyboardInterrupt as e:
                err = e
        finally:
            os.link, shutil.copyfileobj = real_link, real_copy
        baks = [os.path.join(out, ".finalize-bak-" + os.path.basename(p)) for p in paths]
        check("interrupt during backup copy propagates", err is not None)
        check("no partial report at the recovery pathname",
              all(not os.path.lexists(b) for b in baks))
        check("copy temp removed after failure",
              all(not os.path.lexists(b + G._COPYING_SUFFIX) for b in baks))
        check("finals untouched by failed backup copy",
              all(_read(p) == b"OLD" for p in paths))
        G._RETAINED_BACKUPS.clear()
        # a stale temp from a kill protects nothing and must not block a rerun
        for b in baks:
            with open(b + G._COPYING_SUFFIX, "wb") as f:
                f.write(b"STALE")
        G._publish_staged(out, pairs)
        check("stale copy temp dropped, publish proceeds",
              all(_read(p) == b"NEW" for p in paths))
        check("no backup or temp left after clean publish",
              all(not os.path.lexists(b)
                  and not os.path.lexists(b + G._COPYING_SUFFIX) for b in baks))


def test_backup_copy_preserves_group_or_guards():
    """INS-FIX-1051 F3: the copy fallback (no hard links) keeps the report's
    reader group just as a link would; when the group cannot be set and the
    report is group-accessible, publish fails closed instead of widening it."""
    if os.name == "nt" or not hasattr(os, "chown"):
        return
    real_chown, real_link = os.chown, os.link

    def nolink(*x, **k):
        raise OSError("links unsupported")
    os.link = nolink
    try:
        for mode, expect_abort in ((0o640, True), (0o600, False)):
            with tempfile.TemporaryDirectory() as out:
                paths = _two_reports(out, mode)
                gid = os.stat(paths[0]).st_gid
                calls = []

                def deny(path, uid, g, *x, **k):
                    calls.append((str(path), g))
                    raise PermissionError(1, "not a member")
                os.chown = deny
                try:
                    try:
                        G._publish_staged(out, _stage_pairs(out, paths))
                        aborted = False
                    except (RuntimeError, OSError):
                        aborted = True
                finally:
                    os.chown = real_chown
                tag = " mode=%o" % mode
                check("copied backup keeps group or publish guarded" + tag,
                      aborted == expect_abort, "aborted=%s" % aborted)
                check("chown attempted with report group on copy path" + tag,
                      any(g == gid for _, g in calls))
                if expect_abort:
                    check("finals untouched after copy-path group guard" + tag,
                          all(_read(p) == b"OLD" for p in paths))
                G._RETAINED_BACKUPS.clear()
    finally:
        os.link = real_link


def test_restart_distinguishes_switched_backup():
    """INS-FIX-1051 F4: a backup left by a kill during cleanup (its final
    already holds the new generation) must never be offered for restore:
    removal is the only safe choice. A backup without the switched marker
    keeps the restore-or-remove message."""
    with tempfile.TemporaryDirectory() as out:
        paths = _two_reports(out, 0o644)
        pairs = _stage_pairs(out, paths)
        bak = os.path.join(out, ".finalize-bak-" + os.path.basename(paths[0]))
        real_unlink = os.unlink

        def keep_backups(p, *x, **k):
            if ".finalize-bak-" in os.path.basename(str(p)):
                return  # simulate a kill during the finally cleanup
            return real_unlink(p, *x, **k)
        os.unlink = keep_backups
        try:
            G._publish_staged(out, pairs)
        finally:
            os.unlink = real_unlink
        check("both finals hold the new generation",
              all(_read(p) == b"NEW" for p in paths))
        check("cleanup kill left backups with switched markers",
              os.path.exists(bak) and os.path.lexists(bak + G._SWITCHED_SUFFIX))
        G._RETAINED_BACKUPS.clear()
        pairs = _stage_pairs(out, paths, "NEWER")
        try:
            G._publish_staged(out, pairs)
            msg = ""
        except RuntimeError as e:
            msg = str(e)
        check("switched backup still refuses publish", bool(msg))
        check("restart directs removal, never restore",
              "do not restore" in msg and "remove" in msg, msg)
        # operator reconciles the completed-switch leftovers by hand
        for p in paths:
            b = os.path.join(out, ".finalize-bak-" + os.path.basename(p))
            for s in ("", G._RETAINED_SUFFIX, G._SWITCHED_SUFFIX):
                if os.path.lexists(b + s):
                    os.unlink(b + s)
        # a backup without the switched marker still offers restore-or-remove
        with open(bak, "wb") as f:
            f.write(b"OLD")
        try:
            G._publish_staged(out, pairs)
            msg2 = ""
        except RuntimeError as e:
            msg2 = str(e)
        check("unswitched backup offers restore-or-remove",
              "Restore the pair" in msg2 and "do not remove" in msg2, msg2)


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


def test_interrupt_during_rollback_keeps_backups():
    _interrupt_during_rollback(False)
    _interrupt_during_rollback(True)  # copy fallback reaches the same phase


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


def test_restart_after_matches_marker_before_summary_rename():
    """INS-FIX-1049l F1: killed after the matches marker, before the summary
    rename: matches is new, summary is old. Restart must keep the matches
    backup and direct a restore, never its removal. Second case: the summary
    rename fails and the matches restore fails too."""
    for nolink in (False, True):
        real, real_link = os.replace, os.link

        def nolink_fn(*a, **k):
            raise OSError("no hard links")
        # case 1: process dies (BaseException stand-in) right after the
        # matches marker; rollback is bypassed by simulating the kill with a
        # leftover state built from the real publish steps
        with tempfile.TemporaryDirectory() as out:
            pairs = _pair_dir(out)
            real_unlink = os.unlink

            def keep(p, *x, **k):  # a kill: no rollback, no cleanup
                if ".finalize-" in os.path.basename(str(p)):
                    return
                return real_unlink(p, *x, **k)

            def die(src, dst, *x, **k):
                if os.path.basename(src) == ".finalize-stage-s.csv":
                    raise KeyboardInterrupt()
                return real(src, dst, *x, **k)

            def noroll(src, dst, *x, **k):  # rollback restores never land
                if ".finalize-bak-" in os.path.basename(src) and \
                        ".copying" not in os.path.basename(src):
                    raise KeyboardInterrupt()
                return die(src, dst, *x, **k)
            os.replace, os.unlink = noroll, keep
            if nolink:
                os.link = nolink_fn
            try:
                try:
                    G._publish_staged(out, pairs)
                except BaseException:
                    pass
            finally:
                os.replace, os.unlink, os.link = real, real_unlink, real_link
            G._RETAINED_BACKUPS.clear()
            bak_m = os.path.join(out, ".finalize-bak-m.csv")
            check("state: matches new, summary old",
                  _read(os.path.join(out, "m.csv")) == b"NEW"
                  and _read(os.path.join(out, "s.csv")) == b"OLD-S")
            check("matches marker present, summary marker absent",
                  os.path.lexists(bak_m + G._SWITCHED_SUFFIX)
                  and not os.path.lexists(os.path.join(
                      out, ".finalize-bak-s.csv") + G._SWITCHED_SUFFIX))
            msg = _publish_msg(out, _pair_dir_stage(out))
            check("restart refuses", bool(msg))
            check("restart does not direct removal of the matches backup",
                  "do not restore" not in msg and "Restore the pair" in msg
                  and "do not remove any backup" in msg, msg)
            check("matches backup kept", _read(bak_m) == b"OLD-M")
        # case 2: summary rename fails and restoring matches fails
        with tempfile.TemporaryDirectory() as out:
            pairs = _pair_dir(out)

            def flaky(src, dst, *x, **k):
                if os.path.basename(src) == ".finalize-stage-s.csv":
                    raise OSError("replace failed")
                if os.path.basename(src) == ".finalize-bak-m.csv":
                    raise OSError("restore failed")
                return real(src, dst, *x, **k)
            os.replace = flaky
            if nolink:
                os.link = nolink_fn
            G._RETAINED_BACKUPS.clear()
            try:
                msg0 = _publish_msg(out, pairs)
            finally:
                os.replace, os.link = real, real_link
            G._RETAINED_BACKUPS.clear()
            check("failed restore raised", "restore also failed" in msg0, msg0)
            msg = _publish_msg(out, _pair_dir_stage(out))
            check("restart after failed restore directs restore, not removal",
                  "Restore the pair" in msg and "do not restore" not in msg, msg)
            check("matches backup kept after failed restore",
                  _read(os.path.join(out, ".finalize-bak-m.csv")) == b"OLD-M")


def _pair_dir_stage(out):
    pairs = []
    for n in ("m.csv", "s.csv"):
        st = os.path.join(out, ".finalize-stage-" + n)
        with open(st, "wb") as f:
            f.write(b"NEWER")
        pairs.append((st, n))
    return pairs


def test_first_publish_interrupted_rollback_reports_new_file():
    """INS-FIX-1049l F2: first publish (no earlier reports); the summary
    rename fails and a KeyboardInterrupt stops the rollback before the new
    matches file is removed: the error must name that file. When rollback
    removes everything, only the original error propagates."""
    real, real_unlink = os.replace, os.unlink
    with tempfile.TemporaryDirectory() as out:
        pairs = []
        for n in ("m.csv", "s.csv"):
            st = os.path.join(out, ".finalize-stage-" + n)
            with open(st, "wb") as f:
                f.write(b"NEW")
            pairs.append((st, n))

        def fail_s(src, dst, *x, **k):
            if os.path.basename(src) == ".finalize-stage-s.csv":
                raise OSError("replace failed")
            return real(src, dst, *x, **k)

        def intr(p, *x, **k):
            if os.path.basename(str(p)) == "m.csv":
                raise KeyboardInterrupt()
            return real_unlink(p, *x, **k)
        os.replace, os.unlink = fail_s, intr
        try:
            msg = _publish_msg(out, pairs)
        finally:
            os.replace, os.unlink = real, real_unlink
        check("interrupted first-publish rollback names the new file",
              os.path.join(out, "m.csv") in msg and "remove it" in msg, msg)
    with tempfile.TemporaryDirectory() as out:
        pairs = []
        for n in ("m.csv", "s.csv"):
            st = os.path.join(out, ".finalize-stage-" + n)
            with open(st, "wb") as f:
                f.write(b"NEW")
            pairs.append((st, n))
        os.replace = fail_s
        got = None
        try:
            try:
                G._publish_staged(out, pairs)
            except BaseException as e:
                got = e
        finally:
            os.replace = real
        check("clean rollback propagates the original error alone",
              isinstance(got, OSError) and "replace failed" in str(got), repr(got))
        check("rollback removed the new matches",
              not os.path.exists(os.path.join(out, "m.csv")))


def test_rollback_never_leaves_restored_final_marked_switched():
    """INS-FIX-1049m A: the switched marker is dropped before a final is
    restored, so a kill/failure after the restore never leaves an
    old-generation final with a switched marker and no backup (the next run
    would call it new and direct deleting it)."""
    for nolink in (False, True):
        with tempfile.TemporaryDirectory() as out:
            paths = _two_reports(out, 0o644)
            pairs = _stage_pairs(out, paths)
            m, s_ = [os.path.basename(x) for x in paths]
            bm = os.path.join(out, ".finalize-bak-" + m)
            bs = os.path.join(out, ".finalize-bak-" + s_)
            real, real_link = os.replace, os.link
            state = {"restored": False}

            def flaky(src, dst, *x, **k):
                b = os.path.basename(src)
                if b == ".finalize-stage-" + s_:
                    raise OSError("replace failed")  # summary switch fails
                if b == ".finalize-bak-" + s_:
                    raise OSError("second restore failed")
                r = real(src, dst, *x, **k)
                if b == ".finalize-bak-" + m:
                    state["restored"] = True
                    # at the instant after the restore: no marker on m
                    state["marker_after_restore"] = os.path.lexists(
                        bm + G._SWITCHED_SUFFIX)
                    raise KeyboardInterrupt()  # kill right after the restore
                return r
            def nolink_fn(*a, **k):
                raise OSError("no hard links")
            os.replace = flaky
            if nolink:
                os.link = nolink_fn
            try:
                try:
                    G._publish_staged(out, pairs)
                except BaseException:
                    pass
            finally:
                os.replace, os.link = real, real_link
            tag = " nolink=%s" % nolink
            check("m was restored to the old generation" + tag,
                  state["restored"] and _read(paths[0]) == b"OLD")
            check("restored final carries no switched marker" + tag,
                  not state["marker_after_restore"]
                  and not os.path.lexists(bm + G._SWITCHED_SUFFIX))
            # next run: the diagnostic must not list the restored report as
            # switched/new
            G._RETAINED_BACKUPS.clear()
            if not os.path.lexists(bs):
                with open(bs, "wb") as f:
                    f.write(b"OLD")
            try:
                G._publish_staged(out, _stage_pairs(out, paths, "NEWER"))
                msg = ""
            except RuntimeError as e:
                msg = str(e)
            check("next run refuses and does not name the restored report "
                  "as switched" + tag,
                  "switched: none" in msg or ("switched: " + m) not in msg, msg)
            check("restored final still intact" + tag, _read(paths[0]) == b"OLD")
    # a failed second restore (OSError, no kill) also leaves m unmarked
    with tempfile.TemporaryDirectory() as out:
        paths = _two_reports(out, 0o644)
        pairs = _stage_pairs(out, paths)
        s_ = os.path.basename(paths[1])
        real = os.replace

        def flaky2(src, dst, *x, **k):
            b = os.path.basename(src)
            if b == ".finalize-stage-" + s_ or b == ".finalize-bak-" + s_:
                raise OSError("boom")
            return real(src, dst, *x, **k)
        os.replace = flaky2
        try:
            try:
                G._publish_staged(out, pairs)
            except RuntimeError:
                pass
        finally:
            os.replace = real
        m = os.path.basename(paths[0])
        check("failed second restore: first restored final unmarked",
              _read(paths[0]) == b"OLD" and not os.path.lexists(
                  os.path.join(out, ".finalize-bak-" + m + G._SWITCHED_SUFFIX)))
        G._RETAINED_BACKUPS.clear()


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


def test_backup_copy_group_set_before_source_mode():
    """INS-FIX-1049m C: the backup copy gets its group and ACL while it is
    still 0600; the source's (group-readable) mode is applied afterwards."""
    with tempfile.TemporaryDirectory() as out:
        src = os.path.join(out, "src")
        dst = os.path.join(out, "dst")
        with open(src, "w") as f:
            f.write("DATA")
        os.chmod(src, 0o640)
        order = []
        real_pa, real_cs = G._preserve_access, shutil.copystat

        def pa(path, ref):
            order.append(("access", stat.S_IMODE(os.stat(path).st_mode)))
            return real_pa(path, ref)

        def cs(a, b, *x, **k):
            order.append(("stat", stat.S_IMODE(os.stat(b).st_mode)))
            return real_cs(a, b, *x, **k)
        G._preserve_access, shutil.copystat = pa, cs
        try:
            G._copy_private(src, dst)
        finally:
            G._preserve_access, shutil.copystat = real_pa, real_cs
        check("group/ACL applied before the source mode",
              [o[0] for o in order] == ["access", "stat"], str(order))
        check("backup still 0600 when group/ACL are set", order[0][1] == 0o600,
              str(order))
        check("backup ends with the source mode",
              stat.S_IMODE(os.stat(dst).st_mode) == 0o640)
        # a failed group change leaves no group-readable backup behind
        real_chown = os.chown
        def deny(*a, **k):
            raise PermissionError(1, "no")
        os.unlink(dst)
        os.chown = deny
        try:
            try:
                G._copy_private(src, dst)
                raised = False
            except RuntimeError:
                raised = True
        finally:
            os.chown = real_chown
        check("failed group change: copy refused, no backup left",
              raised and not os.path.lexists(dst))


def test_acl_errors_fail_closed():
    """INS-FIX-1049m D: only ENODATA/ENOTSUP mean 'no ACL'; EACCES/EIO from
    getxattr or removexattr refuse to publish."""
    if not hasattr(os, "getxattr"):
        return
    import errno as E
    real_get, real_rm = os.getxattr, os.removexattr
    for code in (E.EACCES, E.EIO):
        with tempfile.TemporaryDirectory() as out:
            ref = os.path.join(out, "ref")
            path = os.path.join(out, "path")
            for q in (ref, path):
                with open(q, "w") as f:
                    f.write("x")
            def bad_get(*a, **k):
                raise OSError(code, os.strerror(code))
            os.getxattr = bad_get
            try:
                try:
                    G._preserve_access(path, ref)
                    raised = False
                except OSError:
                    raised = True
            finally:
                os.getxattr = real_get
            check("getxattr errno %d propagates" % code, raised)
            # and a publish through it leaves the finals untouched
            paths = _two_reports(out, 0o644)
            os.getxattr = bad_get
            try:
                try:
                    G._publish_staged(out, _stage_pairs(out, paths))
                    ok = False
                except OSError:
                    ok = True
            finally:
                os.getxattr = real_get
            check("publish refused when getxattr errno %d" % code,
                  ok and all(_read(x) == b"OLD" for x in paths))
            G._RETAINED_BACKUPS.clear()
    with tempfile.TemporaryDirectory() as out:
        ref = os.path.join(out, "ref")
        path = os.path.join(out, "path")
        for q in (ref, path):
            with open(q, "w") as f:
                f.write("x")
        def nodata(*a, **k):
            raise OSError(E.ENODATA, "no data")
        def rm_eio(*a, **k):
            raise OSError(E.EIO, "io")
        def rm_ok_absent(*a, **k):
            raise OSError(E.ENODATA, "none inherited")
        os.getxattr, os.removexattr = nodata, rm_eio
        try:
            try:
                G._preserve_access(path, ref)
                raised = False
            except OSError:
                raised = True
        finally:
            os.getxattr, os.removexattr = real_get, real_rm
        check("removexattr EIO propagates", raised)
        os.getxattr, os.removexattr = nodata, rm_ok_absent
        try:
            G._preserve_access(path, ref)
            fine = True
        except OSError:
            fine = False
        finally:
            os.getxattr, os.removexattr = real_get, real_rm
        check("ENODATA still counts as absence", fine)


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
        p = os.path.join(out, "macro_matches.csv")
        if os.path.exists(p):
            rows = list(csv.DictReader(open(p)))
        else:
            import pyarrow.parquet as pq
            rows = pq.read_table(os.path.join(out, "macro_matches.parquet")).to_pylist()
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
            p = os.path.join(d, "macro_matches.csv")
            if os.path.exists(p):
                return list(csv.DictReader(open(p)))
            import pyarrow.parquet as pq
            return pq.read_table(os.path.join(d, "macro_matches.parquet")).to_pylist()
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
        p = os.path.join(out, "macro_matches.csv")
        if os.path.exists(p):
            rows = list(csv.DictReader(open(p)))
        else:
            import pyarrow.parquet as pq
            rows = pq.read_table(os.path.join(out, "macro_matches.parquet")).to_pylist()
        check("F2 finalize does not export the stale row",
              [r["gkg_record_id"] for r in rows] == ["K3"], str(rows))




def main():
    for fn in (test_alias_summary_ticker_wide_days, test_crash_recovery_tail, test_alias_table_loads, test_match_orgs_real,
               test_match_orgs_blocks_and_noise, test_pilot_six_fixes,
               test_process_blob, test_macro_filter, test_list_files_and_range,
               test_fetch_guards, test_config_binding,
               test_config_atomic_and_restart, test_restart_and_finalize,
               test_finalize_bounded_memory,
               test_finalize_db_scratch_cleanup,
               test_finalize_lock_and_unlink_guard,
               test_finalize_outputs_paired_atomic,
               test_maxrss_units_normalized,
               test_publish_rollback_on_replace_failure,
               test_finalize_cleanup_survives_listdir_failure,
               test_row_group_cap, test_staged_writes_refuse_symlinks,
               test_finalize_without_fcntl_does_not_sweep_peers,
               test_publish_restore_failure_keeps_backup,
               test_publish_interrupt_between_replace_and_record,
               test_finalize_unlocked_keeps_peer_stage,
               test_finalize_preserves_report_mode,
               test_help_text_memory_claim, test_stage_created_with_report_mode,
               test_retained_backup_survives_fresh_process,
               test_backup_copy_is_private_during_copy,
               test_sigkill_mid_switch_keeps_marked_backups,
               test_unmarked_legacy_backup_never_deleted,
               test_mark_retained_failure_is_surfaced,
               test_publish_preserves_report_group_or_guards,
               test_unlocked_failed_run_cleans_own_stage_and_retries,
               test_preserve_access_strips_inherited_acl_when_report_has_none,
               test_backup_copy_via_temp_never_exposes_partial_backup,
               test_backup_copy_preserves_group_or_guards,
               test_restart_distinguishes_switched_backup,
               test_interrupt_during_rollback_keeps_backups,
               test_restart_after_matches_marker_before_summary_rename,
               test_first_publish_interrupted_rollback_reports_new_file,
               test_summary_key_helper_catches_replaced_row,
               test_rollback_never_leaves_restored_final_marked_switched,
               test_finalize_lock_opens_read_only_for_second_operator,
               test_backup_copy_group_set_before_source_mode,
               test_acl_errors_fail_closed,
               test_symlink_denied_is_skipped,
               test_geo_evidence_version_regenerates,
               test_legacy_geo_core_replay,
               test_replay_replaces_prior_macro_rows):
        fn()
    print("test_gdelt_gkg_filter: %d passed, %d failed"
          % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
