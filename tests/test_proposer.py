"""Tests for scout/proposer.py (ISC-10, ISC-12, ISC-19, ISC-55, ISC-64,
ISC-69). Every record here is made up."""

from __future__ import annotations

import sys
import unittest
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scout.liveness import Liveness  # noqa: E402
from scout.position import Fix  # noqa: E402
from scout.proposer import Proposer, ProposerConfig  # noqa: E402
from scout.radio.profile import ID_5100A  # noqa: E402


@dataclass(frozen=True)
class L:
    id: int
    output_hz: int
    latitude: float
    longitude: float
    input_hz: int = 0
    icom_mode: str = "FM"
    modes: str = "FM"
    tone_up: str | None = "100.0"
    location: str = "Testville"
    callsign: str | None = "KX0AAA"
    position_exact: bool = True
    dstar_repeater: str | None = None


def fix(lat=45.0, lon=-122.0, track=0.0, speed=27.0):
    return Fix(lat, lon, "2026-12-13T20:00:00Z", 0.0, speed, track, 3)


def heard(listing_id, heard_trips=2, trips=2):
    return Liveness(listing_id, trips, heard_trips, heard_trips, 0, 1, "2026-11-28")


A = L(1, 147_250_000, 45.20, -122.0, input_hz=147_850_000)     # 22 km ahead
B = L(2, 146_940_000, 45.40, -122.0, input_hz=146_340_000)     # 44 km ahead
BEHIND = L(3, 145_290_000, 44.50, -122.0)                      # 56 km behind
NEAR_BEHIND = L(4, 444_500_000, 44.90, -122.0)                 # 11 km behind, in coverage
DMR = L(5, 443_000_000, 45.10, -122.0, modes="DMR")
TWIN = L(6, 147_250_000, 45.25, -122.05, tone_up="131.8", location="Twin")  # A's frequency


class ProposerTest(unittest.TestCase):
    def proposer(self, listings, **cfg):
        return Proposer(ID_5100A, listings, ProposerConfig(**cfg))

    def test_no_position_no_proposal(self):  # ISC-12
        out = self.proposer([A]).tick(0, None, {1: heard(1)})
        self.assertEqual((out.proposal, out.targets_ahead), (None, ()))

    def test_proposes_only_confirmed_listings_the_radio_can_use(self):  # ISC-64
        p = self.proposer([A, DMR])
        out = p.tick(0, fix(), {1: heard(1), 5: heard(5)})
        self.assertEqual(out.proposal.listing_id, 1)
        self.assertNotIn(5, [t.listing_id for t in out.targets_ahead])
        self.assertTrue(out.changed)
        self.assertEqual((out.proposal.heard_trips, out.proposal.trips, out.proposal.last_heard), (2, 2, "2026-11-28"))

    def test_unconfirmed_listings_are_listed_but_not_proposed(self):
        out = self.proposer([A, B]).tick(0, fix(), {})
        self.assertIsNone(out.proposal)
        self.assertEqual([t.listing_id for t in out.targets_ahead], [1, 2])
        self.assertEqual(self.proposer([A], propose_unconfirmed=True).tick(0, fix(), {}).proposal.listing_id, 1)

    def test_confirmed_this_session_counts(self):
        self.assertEqual(self.proposer([A]).tick(0, fix(), {}, confirmed_now={1}).proposal.listing_id, 1)

    def test_behind_and_out_of_range_is_not_a_candidate(self):
        out = self.proposer([BEHIND, NEAR_BEHIND]).tick(0, fix(), {3: heard(3), 4: heard(4)})
        self.assertEqual([t.listing_id for t in out.targets_ahead], [4])

    def test_parked_every_direction_counts(self):
        out = self.proposer([BEHIND]).tick(0, fix(speed=0.0), {3: heard(3)})
        self.assertEqual(out.proposal.listing_id, 3)

    def test_a_better_repeater_must_hold_for_20_s(self):  # ISC-10
        p = self.proposer([A, B])
        live = {2: heard(2)}
        self.assertEqual(p.tick(0, fix(), live).proposal.listing_id, 2)
        live = {1: heard(1), 2: heard(2)}              # A becomes confirmed and nearer: better
        self.assertEqual(p.tick(1, fix(), live).proposal.listing_id, 2)
        self.assertEqual(p.tick(20, fix(), live).proposal.listing_id, 2)
        out = p.tick(21, fix(), live)
        self.assertEqual((out.proposal.listing_id, out.changed), (1, True))
        self.assertFalse(p.tick(22, fix(), live).changed)

    def test_a_challenger_that_drops_back_resets_the_hold(self):
        p = self.proposer([A, B])
        p.tick(0, fix(), {2: heard(2)})
        p.tick(1, fix(), {1: heard(1), 2: heard(2)})
        p.tick(10, fix(), {2: heard(2)})               # A loses its edge
        self.assertEqual(p.tick(25, fix(), {1: heard(1), 2: heard(2)}).proposal.listing_id, 2)

    def test_a_proposal_that_falls_behind_is_replaced_at_once(self):
        p = self.proposer([A, B])
        live = {1: heard(1), 2: heard(2)}
        self.assertEqual(p.tick(0, fix(), live).proposal.listing_id, 1)
        out = p.tick(1, fix(lat=45.6), live)   # A is 44 km behind, out of coverage; B 22 km behind, still in it
        self.assertEqual((out.proposal.listing_id, out.changed), (2, True))

    def test_skip_just_this_once(self):  # ISC-69
        p = self.proposer([A, B])
        live = {1: heard(1), 2: heard(2)}
        first = p.tick(0, fix(), live)
        self.assertEqual((first.proposal.listing_id, first.more_candidates), (1, 1))
        skipped = p.tick(1, fix(), live, skip=True)
        self.assertEqual((skipped.proposal.listing_id, skipped.changed), (2, True))
        self.assertEqual(p.tick(2, fix(), live).proposal.listing_id, 2)
        self.assertEqual(p.tick(21, fix(), live).proposal.listing_id, 2)
        self.assertEqual(p.tick(22, fix(), live).proposal.listing_id, 1)   # back after a full hold

    def test_skip_with_nothing_else_keeps_the_proposal(self):
        p = self.proposer([A])
        p.tick(0, fix(), {1: heard(1)})
        self.assertEqual(p.tick(1, fix(), {1: heard(1)}, skip=True).proposal.listing_id, 1)

    def test_two_listings_on_one_frequency_send_no_tone(self):  # ISC-19
        p = self.proposer([A, TWIN])
        out = p.tick(0, fix(), {1: heard(1)})
        self.assertEqual(out.proposal.listing_id, 1)
        self.assertEqual([t.listing_id for t in out.same_frequency], [6])
        self.assertFalse(out.proposal.tone_confirmed)
        told_apart = Proposer(ID_5100A, [A, TWIN]).tick(0, fix(), {1: heard(1)}, confirmed_now={1})
        self.assertTrue(told_apart.proposal.tone_confirmed)

    def test_twins_both_confirmed_still_send_no_tone(self):  # review finding 7, ISC-19
        out = Proposer(ID_5100A, [A, TWIN]).tick(0, fix(), {1: heard(1)}, confirmed_now={1, 6})
        self.assertFalse(out.proposal.tone_confirmed)

    def test_a_curve_doesnt_flip_the_proposal(self):  # review finding 12
        side = L(9, 444_100_000, 45.0, -121.5)                # ~39 km east, outside 70 cm coverage (30 km)
        p = self.proposer([side])
        self.assertEqual(p.tick(0, fix(track=90.0), {9: heard(9)}).proposal.listing_id, 9)
        out = p.tick(1, fix(track=0.0), {9: heard(9)})       # the road turns north: 90 degrees off
        self.assertEqual((out.proposal.listing_id, out.changed), (9, False))
        self.assertIsNone(p.tick(2, fix(track=200.0), {9: heard(9)}).proposal)   # now it's behind

    def test_targets_are_nearest_first_and_capped(self):
        many = [L(10 + i, 147_000_000 + i * 15_000, 45.0 + 0.02 * (i + 1), -122.0) for i in range(12)]
        out = self.proposer(many).tick(0, fix(), {})
        distances = [t.distance_m for t in out.targets_ahead]
        self.assertEqual(len(distances), 8)
        self.assertEqual(distances, sorted(distances))


if __name__ == "__main__":
    unittest.main()
