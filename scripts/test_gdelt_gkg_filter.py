#!/usr/bin/env python3
"""Tests for scripts/gdelt_gkg_filter.py (INS-DATA-002 item 2, G3 pilot).
Standalone, stdlib only, synthetic 27-column GKG rows, no network."""
import contextlib
import csv
import io
import importlib.util
import json
import os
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
    for fn in (test_crash_recovery_tail, test_alias_table_loads, test_match_orgs_real,
               test_match_orgs_blocks_and_noise, test_pilot_six_fixes,
               test_process_blob, test_macro_filter, test_list_files_and_range,
               test_fetch_guards, test_config_binding,
               test_config_atomic_and_restart, test_restart_and_finalize,
               test_geo_evidence_version_regenerates,
               test_legacy_geo_core_replay,
               test_replay_replaces_prior_macro_rows):
        fn()
    print("test_gdelt_gkg_filter: %d passed, %d failed"
          % (CHECKS["pass"], CHECKS["fail"]))
    sys.exit(1 if CHECKS["fail"] else 0)


if __name__ == "__main__":
    main()
