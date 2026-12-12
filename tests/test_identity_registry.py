"""Football Identity Registry regression tests: transfers, loans, promoted clubs, competition
membership changes, ambiguous / unknown / misspelled names and provenance enforcement.
All fixtures below are SYNTHETIC test records, not real-world facts."""

import copy

import pytest

from aita_atgs.identity_registry import IdentityRegistry, IdentityRegistryError

P = {"source_url": "test://synthetic", "verified_utc": "2026-12-01T00:00:00Z", "verified_by": "test",
     "verification_status": "OFFICIAL_VERIFIED"}


def team(tid, name):
    return {"team_id": tid, "canonical_name": name, **P}


def alias(a, pid, f="2020-01-01", t=""):
    return {"alias": a, "player_id": pid, "valid_from": f, "valid_to": t, **P}


def member(pid, tid, f, t="", kind="PERMANENT", parent=""):
    return {"player_id": pid, "team_id": tid, "kind": kind, "parent_team_id": parent, "valid_from": f, "valid_to": t, **P}


def comp(tid, lane, season, f, t):
    return {"team_id": tid, "lane": lane, "season": season, "valid_from": f, "valid_to": t, **P}


BASE = {
    "teams": [team("T-A", "Alpha FC"), team("T-B", "Beta United"), team("T-C", "Gamma City"), team("T-P", "Promoted SC")],
    "team_aliases": [{"alias": "Alpha", "team_id": "T-A", "valid_from": "2020-01-01", "valid_to": "", **P}],
    "players": [{"player_id": pid, "canonical_name": n, "provider_ids": "", **P}
                for pid, n in (("P1", "Jan Mover"), ("P2", "Leo Loanee"), ("P3", "Alex Silva"), ("P4", "Alex Silva"),
                               ("P5", "José Núñez"))],
    "player_aliases": [alias("Jan Mover", "P1"), alias("Leo Loanee", "P2"), alias("Alex Silva", "P3"),
                       alias("Alex Silva", "P4"), alias("José Núñez", "P5")],
    "memberships": [
        member("P1", "T-A", "2024-07-01", "2026-01-15"), member("P1", "T-B", "2026-01-15"),        # transfer
        member("P2", "T-C", "2023-07-01", "2026-08-27"),
        member("P2", "T-A", "2026-08-27", "2027-06-30", kind="LOAN", parent="T-C"),              # loan
        member("P2", "T-C", "2027-06-30"),                                                        # return
        member("P3", "T-A", "2025-07-01"), member("P4", "T-B", "2025-07-01"),                     # same name, diff clubs
        member("P5", "T-A", "2025-07-01"),
    ],
    "competition_membership": [
        comp("T-A", "EPL", "2025/26", "2025-07-01", "2026-07-01"), comp("T-A", "EPL", "2026/27", "2026-07-01", "2027-07-01"),
        comp("T-B", "EPL", "2025/26", "2025-07-01", "2026-07-01"), comp("T-B", "EPL", "2026/27", "2026-07-01", "2027-07-01"),
        comp("T-P", "EPL", "2026/27", "2026-07-01", "2027-07-01"),                                # promoted for 2026/27
        comp("T-C", "UCL", "2026/27", "2026-09-01", "2027-06-01"),                                # new European entry
    ],
    "fixtures": [
        {"fixture_id": "F-PROMO-OK", "lane": "EPL", "season": "2026/27", "home_team_id": "T-A", "away_team_id": "T-P",
         "kickoff_utc": "2026-10-01T19:00:00Z", "official_ref": "LEAGUE:1", "provider_refs": "oddsapi:e1", **P},
        {"fixture_id": "F-PROMO-BAD", "lane": "EPL", "season": "2025/26", "home_team_id": "T-A", "away_team_id": "T-P",
         "kickoff_utc": "2026-03-01T19:00:00Z", "official_ref": "LEAGUE:2", "provider_refs": "oddsapi:e2", **P},
        {"fixture_id": "F-UCL-EARLY", "lane": "UCL", "season": "2026/27", "home_team_id": "T-C", "away_team_id": "T-A",
         "kickoff_utc": "2026-08-15T19:00:00Z", "official_ref": "", "provider_refs": "", **P},
    ],
}


def reg(mut=None):
    t = copy.deepcopy(BASE)
    if mut:
        mut(t)
    return IdentityRegistry(t)


def test_seed_registry_loads_with_provenance():
    r = IdentityRegistry.load()
    res = r.resolve_player("Omar Marmoush", ("AITA-T-TOTTENHAM", "AITA-T-FULHAM"), "2026-12-03T19:00:00Z")
    assert res.status == "MATCHED" and res.membership_kind == "LOAN" and res.verification_status == "OWNER_VERIFIED"
    ucl = r.check_fixture("AITA-F-UCL-2026-12-08-VIKING-FEYENOORD")
    assert ucl["ok"] and ucl["official_ref"] == "UEFA:2049651"
    assert r.fixture_by_provider_ref("oddsapi:0c1ccc010b185ada698661a21316696c") == "AITA-F-EPL-2026-12-03-TOTTENHAM-FULHAM"
    # a name not in the registry is quarantined, never guessed
    assert r.resolve_player("Dominic Solanke", ("AITA-T-TOTTENHAM", "AITA-T-FULHAM"), "2026-12-03").status == "QUARANTINED"


def test_transfer_effective_date():
    r = reg()
    before = r.resolve_player("Jan Mover", ("T-A", "T-C"), "2026-01-14T23:59:00Z")
    after = r.resolve_player("Jan Mover", ("T-A", "T-C"), "2026-01-15T00:00:00Z")
    assert before.status == "MATCHED" and before.team_id == "T-A"
    assert after.status == "QUARANTINED" and after.reason == "NOT_IN_FIXTURE_SQUAD_AT_DATE"
    assert r.resolve_player("Jan Mover", ("T-B", "T-C"), "2026-02-01").team_id == "T-B"


def test_loan_and_return():
    r = reg()
    on_loan = r.resolve_player("Leo Loanee", ("T-A", "T-B"), "2026-12-03")
    assert on_loan.status == "MATCHED" and on_loan.team_id == "T-A" and on_loan.membership_kind == "LOAN"
    # while on loan he is NOT in the parent club's fixture squad
    assert r.resolve_player("Leo Loanee", ("T-C", "T-B"), "2026-12-03").reason == "NOT_IN_FIXTURE_SQUAD_AT_DATE"
    back = r.resolve_player("Leo Loanee", ("T-C", "T-B"), "2027-07-01")
    assert back.status == "MATCHED" and back.team_id == "T-C" and back.membership_kind == "PERMANENT"


def test_promoted_club_competition_membership():
    r = reg()
    assert r.check_fixture("F-PROMO-OK")["ok"]
    bad = r.check_fixture("F-PROMO-BAD")
    assert not bad["ok"] and "TEAM_NOT_IN_COMPETITION_AT_KICKOFF:T-P" in bad["reasons"]


def test_changed_competition_membership_window():
    r = reg()
    assert r.in_competition("T-C", "UCL", "2026-12-08") and not r.in_competition("T-C", "UCL", "2026-08-15")
    early = r.check_fixture("F-UCL-EARLY")
    assert not early["ok"] and any(x.startswith("TEAM_NOT_IN_COMPETITION") for x in early["reasons"])
    assert r.check_fixture("NOPE")["reasons"] == ["UNKNOWN_FIXTURE"]


def test_ambiguous_names():
    r = reg()
    # same alias, players at two different clubs: the fixture squad disambiguates deterministically
    one = r.resolve_player("Alex Silva", ("T-A", "T-C"), "2026-12-03")
    assert one.status == "MATCHED" and one.player_id == "P3" and one.reason.endswith("SQUAD_DISAMBIGUATED")
    # both holders in the fixture -> quarantine
    both = r.resolve_player("Alex Silva", ("T-A", "T-B"), "2026-12-03")
    assert both.status == "QUARANTINED" and both.reason == "AMBIGUOUS_ALIAS"


def test_no_fuzzy_matching_exact_normalisation_only():
    r = reg()
    assert r.resolve_player("jose nunez", ("T-A", "T-B"), "2026-12-03").status == "MATCHED"   # accents/case folded
    for miss in ("Jose Nunes", "J. Nunez", "Nunez", "Jan Mover Jr"):
        res = r.resolve_player(miss, ("T-A", "T-B"), "2026-12-03")
        assert res.status == "QUARANTINED" and res.reason == "UNKNOWN_ALIAS"


def test_team_resolution_exact():
    r = reg()
    assert r.resolve_team("alpha", "2026-12-03") == ("T-A", "MATCHED")
    assert r.resolve_team("Alpha Football Club", "2026-12-03") == (None, "UNKNOWN_TEAM")


@pytest.mark.parametrize("mut,msg", [
    (lambda t: t["players"][0].update(source_url=""), "provenance"),
    (lambda t: t["memberships"][0].update(verified_utc=""), "provenance"),
    (lambda t: t["teams"][0].update(verification_status="TRUST_ME"), "verification_status"),
    (lambda t: t["memberships"][0].update(valid_from=""), "valid_from"),
    (lambda t: t["memberships"].append(member("P5", "T-B", "2026-01-01")), "overlapping"),
    (lambda t: t["memberships"].append(member("P9", "T-B", "2026-01-01")), "unknown player_id"),
    (lambda t: t["memberships"][2].update(kind="LOAN", parent_team_id=""), "parent_team_id"),
    (lambda t: t["competition_membership"][0].update(valid_to="2025-01-01"), "valid_to"),
])
def test_fail_closed_validation(mut, msg):
    with pytest.raises(IdentityRegistryError, match=msg):
        reg(mut)
