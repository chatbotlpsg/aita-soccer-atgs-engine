"""Command-line interface. Shadow mode only; every command loads config through the
non-shadow refusal gate first.

  python -m aita_atgs.cli doctor
  python -m aita_atgs.cli synthetic-demo [--n-draws N]
  python -m aita_atgs.cli ingest --matches M.csv --appearances A.csv [--team-league TL.csv] [--source-kind REAL]
  python -m aita_atgs.cli backtest --hist-dir DIR [--stage late|early] [--max-folds K]
  python -m aita_atgs.cli forecast --hist-dir DIR --fixtures F.csv --lane EPL --stage early [--intel I.jsonl]
  python -m aita_atgs.cli price --run-id ID --odds-export FILE --crosswalk X.json --lane EPL
  python -m aita_atgs.cli handoff --run-id ID --lane EPL --stage early
  python -m aita_atgs.cli verify-handoff --zip FILE
  python -m aita_atgs.cli statsbomb-convert --root DIR --out DIR --competition-map MAP.yaml
  python -m aita_atgs.cli elite-discover [--listing-dir DIR]     (reads saved free events listings; no API call)
  python -m aita_atgs.cli elite-history                          (per-player cumulative record)
  python -m aita_atgs.cli grade --run-id ID --results R.csv [--closes C.json]   (post-match audit + elite board)
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from .config import LANES, REPO_ROOT, load_config, load_yaml, sha256_file
from .errors import AtgsError

RUNS = REPO_ROOT / "data" / "runs"
HANDOFF = REPO_ROOT / "handoff"


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str, sort_keys=True))


def cmd_doctor(_a) -> int:
    cfg = load_config()
    out = {"python": sys.version.split()[0], "executable": sys.executable, "mode": cfg.risk["mode"],
           "config_hash": cfg.config_hash, "lanes": {}, "warnings": []}
    if not sys.version.startswith("3.12.9"):
        out["warnings"].append("PYTHON_NOT_3.12.9")
    if "virt" not in sys.executable.replace("\\", "/"):
        out["warnings"].append("NOT_RUNNING_FROM_VIRT")
    for lane in LANES:
        lc = cfg.competitions["lanes"][lane]
        out["lanes"][lane] = {"status": lc["status"], "blockers": lc.get("blockers", [])}
    mp = load_yaml(REPO_ROOT / "config" / "odds_adapter_mapping.yaml")
    if not mp.get("verified"):
        out["warnings"].append("ODDS_EXPORT_MAPPING_UNVERIFIED")
    rules = load_yaml(REPO_ROOT / "config" / "book_rules.yaml").get("rules") or []
    if not any(r.get("verified") for r in rules):
        out["warnings"].append("NO_VERIFIED_BOOK_RULES")
    try:
        tracked = subprocess.run(["git", "ls-files", "virt", ".env", "data", "handoff", "logs"], cwd=REPO_ROOT,
                                 capture_output=True, text=True, timeout=10).stdout.split()
        if tracked:
            out["warnings"].append(f"GIT_TRACKS_PROTECTED_PATHS:{len(tracked)}_files(e.g. {tracked[0]})")
    except Exception:  # noqa: BLE001
        out["warnings"].append("GIT_UNAVAILABLE")
    pc = subprocess.run([sys.executable, "-m", "pip", "check"], capture_output=True, text=True)
    out["pip_check"] = pc.stdout.strip()
    out["master_audit_protocol_v2"] = "MISSING - obtain canonical copy from owner"
    _print(out)
    return 0


def cmd_synthetic_demo(a) -> int:
    from .demo import run_synthetic_demo
    _print(run_synthetic_demo(n_draws=a.n_draws, out_root=Path(a.out) if a.out else None))
    return 0


def _load_hist(hist_dir: Path):
    from .historical import validate
    m = pd.read_csv(hist_dir / "matches.csv")
    ap = pd.read_csv(hist_dir / "appearances.csv")
    tl = {}
    if (hist_dir / "team_league.csv").exists():
        t = pd.read_csv(hist_dir / "team_league.csv", dtype=str)
        tl = dict(zip(t["team_id"], t["league"], strict=True))
    kind = str(m["source_kind"].iat[0]) if "source_kind" in m.columns and len(m) else "REAL"
    for c in ("match_id",):
        m[c] = m[c].astype(str)
        ap[c] = ap[c].astype(str)
    for c in ("player_id", "team_id"):
        ap[c] = ap[c].astype(str)
    for c in ("home_team_id", "away_team_id"):
        m[c] = m[c].astype(str)
    return validate(m, ap, tl, source_kind=kind)


def cmd_ingest(a) -> int:
    from .historical import validate
    m = pd.read_csv(a.matches)
    ap = pd.read_csv(a.appearances)
    tl = {}
    if a.team_league:
        t = pd.read_csv(a.team_league, dtype=str)
        tl = dict(zip(t["team_id"], t["league"], strict=True))
    unknown = set(m["lane"]) - set(LANES)
    if unknown:
        raise AtgsError(f"Rows from unapproved competitions {sorted(unknown)}: tag as out-of-scope training data "
                        "only with owner authorization (not ingested).")
    h = validate(m, ap, tl, source_kind=a.source_kind)
    out = REPO_ROOT / "data" / "historical" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out.mkdir(parents=True, exist_ok=True)
    h.matches.to_csv(out / "matches.csv", index=False)
    h.appearances.to_csv(out / "appearances.csv", index=False)
    if tl:
        pd.DataFrame({"team_id": list(tl), "league": list(tl.values())}).to_csv(out / "team_league.csv", index=False)
    cov = {"dir": str(out), "matches": len(h.matches), "appearances": len(h.appearances),
           "by_lane_season": {f"{k[0]}|{k[1]}": int(v) for k, v in h.matches.groupby(["lane", "season"]).size().items()},
           "availability": h.availability, "raw_sha256": {"matches": sha256_file(Path(a.matches)),
                                                          "appearances": sha256_file(Path(a.appearances))}}
    (out / "coverage_report.json").write_text(json.dumps(cov, indent=2, default=str))
    _print(cov)
    return 0


def cmd_backtest(a) -> int:
    from .backtest import champion_report, walk_forward
    from .governance import data_sources, licence_flags, load_governance
    cfg = load_config()
    gov = load_governance()
    hist = _load_hist(Path(a.hist_dir))
    df, rep = walk_forward(hist, cfg, stage=a.stage, max_folds=a.max_folds, min_train_days=a.min_train_days,
                           fold_days=a.fold_days,
                           progress=lambda i, n, c: print(f"fold {i + 1}/{n} cutoff {c}", file=sys.stderr))
    srcs = data_sources(hist)
    rep["champion"] = champion_report(df, cfg, sources=srcs, holdouts=gov["holdouts"],
                                      descriptive_only=a.descriptive_only)
    rep["governance"] = {"data_sources": srcs, "licence_flags": licence_flags(srcs, gov["licences"]),
                         "stage": a.stage}
    out = REPO_ROOT / "reports" / "generated"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    df.to_csv(out / f"backtest_rows_{stamp}.csv", index=False)
    (out / f"backtest_report_{stamp}.json").write_text(json.dumps(rep, indent=2, default=str))
    _print(rep)
    return 0


def cmd_leakage_audit(a) -> int:
    from .backtest import leakage_audit
    cfg = load_config()
    hist = _load_hist(Path(a.hist_dir))
    res = leakage_audit(hist, cfg, stage=a.stage, max_folds=a.max_folds, min_train_days=a.min_train_days,
                        fold_days=a.fold_days)
    _print(res)
    return 0 if res["passed"] else 2


def cmd_forecast(a) -> int:
    from .lineup_intelligence import apply_intelligence
    from .pipeline import fit_bundle, new_run_id
    from .schemas import Fixture, IntelligenceItem, Stage
    from .workflow import run_forecast
    cfg = load_config()
    hist = _load_hist(Path(a.hist_dir))
    fx = pd.read_csv(a.fixtures, dtype=str)
    fixtures = [Fixture(fixture_id=r["fixture_id"], lane=r["lane"], season=r["season"],
                        kickoff_utc=pd.Timestamp(r["kickoff_utc"]).to_pydatetime(), home_team_id=r["home_team_id"],
                        away_team_id=r["away_team_id"]) for r in fx.to_dict("records") if r["lane"] == a.lane]
    if not fixtures:
        raise AtgsError("no fixtures for lane")
    as_of = datetime.now(UTC)
    items = []
    if a.intel:
        items = [IntelligenceItem(**json.loads(x)) for x in Path(a.intel).read_text(encoding="utf-8").splitlines() if x.strip()]
    lineups = {f.fixture_id: apply_intelligence([i for i in items if i.fixture_id == f.fixture_id], as_of, f.kickoff_utc)
               for f in fixtures}
    bundle = fit_bundle(hist, pd.Timestamp(as_of), cfg)
    run_id = new_run_id(f"atgs-{a.lane.lower()}-{a.stage}")
    rec = run_forecast(bundle, fixtures, Stage(a.stage), as_of, cfg, RUNS / run_id, run_id, lineups=lineups,
                       n_draws=a.n_draws)
    _print(rec)
    return 0


def cmd_price(a) -> int:
    from .odds_adapter import Crosswalk, load_mapping
    from .schemas import Lane
    from .workflow import run_price
    cfg = load_config()
    mapping = load_mapping(REPO_ROOT / "config" / "odds_adapter_mapping.yaml")  # refuses if unverified
    x = json.loads(Path(a.crosswalk).read_text(encoding="utf-8"))
    events = {k: {**v, "kickoff_utc": pd.Timestamp(v["kickoff_utc"]).to_pydatetime()} for k, v in x["events"].items()}
    cw = Crosswalk(events, x.get("players", {}), {k: [tuple(p) for p in v] for k, v in x.get("squads", {}).items()})
    run_dir = RUNS / a.run_id
    _print(run_price(run_dir / f"forecasts_{a.run_id}.freeze.json", Path(a.odds_export), mapping, cw, cfg,
                     lane=Lane(a.lane), decision_time=datetime.now(UTC), run_dir=run_dir))
    return 0


def cmd_handoff(a) -> int:
    from .workflow import run_handoff
    cfg = load_config()
    p = run_handoff(RUNS / a.run_id, a.run_id, cfg, stage=a.stage, competition=a.lane, slate_date=datetime.now(UTC),
                    out_dir=HANDOFF)
    _print({"handoff_zip": str(p), "sha256": sha256_file(p)})
    return 0


def cmd_verify_handoff(a) -> int:
    from .handoff_builder import verify_handoff
    _print(verify_handoff(Path(a.zip)))
    return 0


def cmd_statsbomb(a) -> int:
    from .statsbomb_open import convert_directory
    cmap = load_yaml(Path(a.competition_map))
    _print(convert_directory(Path(a.root), Path(a.out), cmap))
    return 0


def cmd_elite_discover(a) -> int:
    from .elite import discover_fixtures, load_elite_config, load_listing_dir
    from .identity_registry import IdentityRegistry
    load_config()
    if a.listing_dir:
        d = Path(a.listing_dir)
    else:
        cands = sorted(p.parent for p in (REPO_ROOT / "data" / "odds" / "coverage_test").glob("*/EPL_events.json"))
        if not cands:
            raise SystemExit("no saved events listing found")
        d = cands[-1]
    reg = IdentityRegistry.load()
    cfg = load_elite_config(registry=reg)
    read_utc = datetime.strptime(d.name, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC).isoformat() if d.name[:8].isdigit() else ""
    rows = discover_fixtures(cfg, reg, load_listing_dir(d), listing_read_utc=read_utc,
                             listing_source=f"the-odds-api events listing (raw: {d.relative_to(REPO_ROOT)})")
    out = REPO_ROOT / "data" / "elite" / f"discovery_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(out, index=False)
    for r in rows:
        print(f"{r['elite_id']}  {r['player_name']:<16} {r.get('lane') or '-':<7} {r.get('kickoff_chicago') or '':<24} "
              f"{(r.get('home_team_raw') or '')} v {(r.get('away_team_raw') or '')}  [{r['eligibility']}]")
    print(f"listing read {read_utc}; written {out.relative_to(REPO_ROOT)}")
    return 0


def cmd_grade(a) -> int:
    from .audit_engine import load_official_results
    from .workflow import load_book_rules, run_grade
    load_config()
    closes = json.loads(Path(a.closes).read_text(encoding="utf-8")) if a.closes else {}
    rep = run_grade(RUNS / a.run_id, a.run_id, load_official_results(Path(a.results)), closes, load_book_rules(),
                    graded_at=datetime.now(UTC))
    _print({k: v for k, v in rep.items() if k != "reliability"})
    return 0


def cmd_elite_history(a) -> int:
    from .elite import EliteHistory, load_elite_config
    load_config()
    _print(EliteHistory(REPO_ROOT / "data" / "ledger" / "elite_history.jsonl").summary(load_elite_config()))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aita-atgs", description="AITA ATGS engine (shadow only)")
    s = p.add_subparsers(dest="cmd", required=True)
    s.add_parser("doctor").set_defaults(fn=cmd_doctor)
    d = s.add_parser("synthetic-demo")
    d.add_argument("--n-draws", type=int, default=500_000)
    d.add_argument("--out", default=None)
    d.set_defaults(fn=cmd_synthetic_demo)
    i = s.add_parser("ingest")
    i.add_argument("--matches", required=True)
    i.add_argument("--appearances", required=True)
    i.add_argument("--team-league")
    i.add_argument("--source-kind", default="REAL", choices=["REAL", "SYNTHETIC_TEST"])
    i.set_defaults(fn=cmd_ingest)
    b = s.add_parser("backtest")
    b.add_argument("--hist-dir", required=True)
    b.add_argument("--stage", default="late", choices=["late", "early"])
    b.add_argument("--max-folds", type=int)
    b.add_argument("--min-train-days", type=int, help="override config validation.min_train_days")
    b.add_argument("--fold-days", type=int, help="override config validation.fold_days")
    b.add_argument("--descriptive-only", action="store_true",
                   help="label results descriptive (e.g. data whose holdout was already examined)")
    b.set_defaults(fn=cmd_backtest)
    la = s.add_parser("leakage-audit")
    la.add_argument("--hist-dir", required=True)
    la.add_argument("--stage", default="late", choices=["late", "early"])
    la.add_argument("--max-folds", type=int, default=2)
    la.add_argument("--min-train-days", type=int)
    la.add_argument("--fold-days", type=int)
    la.set_defaults(fn=cmd_leakage_audit)
    f = s.add_parser("forecast")
    f.add_argument("--hist-dir", required=True)
    f.add_argument("--fixtures", required=True)
    f.add_argument("--lane", required=True, choices=LANES)
    f.add_argument("--stage", required=True, choices=["early", "late"])
    f.add_argument("--intel")
    f.add_argument("--n-draws", type=int)
    f.set_defaults(fn=cmd_forecast)
    pr = s.add_parser("price")
    pr.add_argument("--run-id", required=True)
    pr.add_argument("--odds-export", required=True)
    pr.add_argument("--crosswalk", required=True)
    pr.add_argument("--lane", required=True, choices=LANES)
    pr.set_defaults(fn=cmd_price)
    h = s.add_parser("handoff")
    h.add_argument("--run-id", required=True)
    h.add_argument("--lane", required=True, choices=LANES)
    h.add_argument("--stage", required=True, choices=["early", "late"])
    h.set_defaults(fn=cmd_handoff)
    v = s.add_parser("verify-handoff")
    v.add_argument("--zip", required=True)
    v.set_defaults(fn=cmd_verify_handoff)
    sb = s.add_parser("statsbomb-convert")
    sb.add_argument("--root", required=True)
    sb.add_argument("--out", required=True)
    sb.add_argument("--competition-map", required=True)
    sb.set_defaults(fn=cmd_statsbomb)
    ed = s.add_parser("elite-discover")
    ed.add_argument("--listing-dir")
    ed.set_defaults(fn=cmd_elite_discover)
    s.add_parser("elite-history").set_defaults(fn=cmd_elite_history)
    g = s.add_parser("grade")
    g.add_argument("--run-id", required=True)
    g.add_argument("--results", required=True, help="official results CSV (see audit_engine.RESULT_COLUMNS)")
    g.add_argument("--closes", help="JSON {decision_id: {quality, odds_decimal, snapshot_id}} from verified closes")
    g.set_defaults(fn=cmd_grade)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.fn(args) or 0)
    except AtgsError as e:
        print(f"BLOCKED: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
