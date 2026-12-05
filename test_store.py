"""Unit tests for pg/store.py. Run: python3 -m unittest test_store"""
import json
import os
import stat
import tempfile
import unittest
from unittest import mock

from pg import store

T0 = 1_800_000_000  # a fixed epoch for the rules


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {"HOME": self.tmp.name, "XDG_DATA_HOME": "", "XDG_CONFIG_HOME": "", "XDG_STATE_HOME": ""}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def make_attempt(self, t, meta=None, photos=0):
        partial = store.new_attempt(t)
        for i in range(1, photos + 1):
            open(os.path.join(partial, f"{i}.jpg"), "wb").close()
        meta = {"failures": 1, "first_failure": t, "last_failure": t, "photos": photos, "error": None, **(meta or {})}
        return store.finish_attempt(partial, meta)

    # paths and permissions

    def test_paths_follow_home_at_call_time(self):
        self.assertTrue(store.data_dir().startswith(self.tmp.name))
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": "/elsewhere"}):
            self.assertEqual(store.data_dir(), "/elsewhere/presence-guard")

    def test_private_dirs_are_0700(self):
        path = self.make_attempt(T0)
        for d in (store.data_dir(), store.attempts_dir(), path):
            self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700, d)

    # strangers (a second kind of record, own folder)

    def test_kinds_are_separate(self):
        a = self.make_attempt(T0)
        s = store.finish_attempt(store.new_attempt(T0 + 5, "strangers"), {"first_failure": T0 + 5, "photos": 0})
        self.assertEqual([x["path"] for x in store.attempts()], [a])
        self.assertEqual([x["path"] for x in store.attempts("strangers")], [s])
        self.assertEqual(stat.S_IMODE(os.stat(store.attempts_dir("strangers")).st_mode), 0o700)

    def test_delete_stranger(self):
        s = store.finish_attempt(store.new_attempt(T0, "strangers"), {"first_failure": T0})
        store.delete_attempt(s)
        self.assertEqual(store.attempts("strangers"), [])
        with self.assertRaises(ValueError):
            store.delete_attempt(os.path.join(store.data_dir(), "test"))

    def test_last_seen_per_kind(self):
        store.mark_seen("2026-01-01_00-00-00", "strangers")
        self.assertIsNone(store.last_seen())
        self.assertEqual(store.last_seen("strangers"), "2026-01-01_00-00-00")

    def test_prune_covers_strangers(self):
        store.finish_attempt(store.new_attempt(T0, "strangers"), {"first_failure": T0, "last_failure": T0})
        store.save_settings({"keep_days": 1})
        store.prune(now=T0 + 2 * 86400)
        self.assertEqual(store.attempts("strangers"), [])

    def test_recover_partials_keeps_kind(self):
        store.new_attempt(T0, "strangers")
        store.recover_partials(now=T0 + 120, kind="strangers")
        self.assertEqual(len(store.attempts("strangers")), 1)
        self.assertEqual(store.attempts(), [])

    # settings

    def test_settings_default_has_photos_off_until_camera_chosen(self):
        s = store.settings()
        self.assertEqual(s, store.DEFAULTS)
        self.assertFalse(store.photos_enabled(s))
        self.assertTrue(store.photos_enabled({**s, "camera": "/dev/video0"}))
        self.assertFalse(store.photos_enabled({**s, "camera": "/dev/video0", "wrong_password_photos": False}))

    def test_stop_autolock_modes(self):
        owner = {**store.DEFAULTS}
        anyone = {**owner, "no_autolock_for": "anyone"}
        off = {**anyone, "no_autolock": False}
        for seen, want_owner, want_anyone in (("owner", True, True), ("stranger", False, True),
                                              ("busy", True, True), ("nobody", False, False)):
            self.assertEqual(store.stop_autolock(seen, owner), want_owner, seen)
            self.assertEqual(store.stop_autolock(seen, anyone), want_anyone, seen)
            self.assertFalse(store.stop_autolock(seen, off), seen)

    def test_settings_round_trip_and_corrupt_file_gives_defaults(self):
        store.save_settings({"camera": "/dev/video0", "keep_days": 7})
        self.assertEqual(store.settings()["camera"], "/dev/video0")
        self.assertEqual(store.settings()["keep_days"], 7)
        with open(store.settings_file(), "w") as f:
            f.write("{half written")
        self.assertEqual(store.settings(), store.DEFAULTS)

    def test_password_right_passes_wrong_fails_and_salt_differs(self):
        a, b = store.password_record("hunter2"), store.password_record("hunter2")
        self.assertTrue(store.check_password(a, "hunter2"))
        self.assertFalse(store.check_password(a, "hunter3"))
        self.assertNotEqual(a, b)

    def test_missing_or_malformed_password_record_fails(self):
        for record in (None, {}, {"salt": "zz", "hash": "00"}, {"salt": "00"}, "x"):
            self.assertFalse(store.check_password(record, "x"), record)

    def test_settings_file_is_private(self):
        store.save_settings({"cover_password": store.password_record("pw")})
        self.assertEqual(stat.S_IMODE(os.stat(store.settings_file()).st_mode), 0o600)

    def test_atomic_write_leaves_no_temp_file(self):
        store.save_settings({"keep_days": 3})
        folder = os.path.dirname(store.settings_file())
        self.assertEqual(os.listdir(folder), ["settings.json"])

    # attempts

    def test_attempt_names_are_utc_and_never_collide(self):
        a = self.make_attempt(T0)
        b = self.make_attempt(T0)
        self.assertEqual(os.path.basename(a), "2027-01-15_08-00-00")
        self.assertEqual(os.path.basename(b), "2027-01-15_08-00-00-2")
        self.assertEqual(store.name_time("2027-01-15_08-00-00-2"), T0)
        self.assertIsNone(store.name_time("unseen"))
        self.assertIsNone(store.name_time("2027-01-15_08-00-00.partial"))

    def test_attempts_lists_newest_first_and_skips_partial_and_junk(self):
        self.make_attempt(T0, photos=2)
        self.make_attempt(T0 + 60)
        store.new_attempt(T0 + 120)  # still being written
        os.mkdir(os.path.join(store.attempts_dir(), "unseen"))
        names = [a["name"] for a in store.attempts()]
        self.assertEqual(names, ["2027-01-15_08-01-00", "2027-01-15_08-00-00"])
        self.assertEqual([os.path.basename(p) for p in store.attempts()[1]["photos"]], ["1.jpg", "2.jpg"])

    def test_photos_are_numbered_in_order(self):
        path = self.make_attempt(T0)
        for n in (10, 2, 1):
            open(os.path.join(path, f"{n}.jpg"), "wb").close()
        self.assertEqual([os.path.basename(p) for p in store.photo_paths(path)], ["1.jpg", "2.jpg", "10.jpg"])

    def test_corrupt_meta_still_lists_the_attempt(self):
        path = self.make_attempt(T0)
        with open(os.path.join(path, "meta.json"), "w") as f:
            f.write("not json")
        [a] = store.attempts()
        self.assertEqual(a["meta"], {})
        self.assertEqual(a["time"], T0)

    def test_recover_interrupted_capture(self):
        old = store.new_attempt(T0)
        open(os.path.join(old, "1.jpg"), "wb").close()
        young = store.new_attempt(T0 + 100)
        store.recover_partials(now=T0 + 120)
        [a] = store.attempts()
        self.assertEqual(a["name"], "2027-01-15_08-00-00")
        self.assertEqual((a["meta"]["photos"], a["meta"]["error"]), (1, "capture interrupted"))
        self.assertTrue(os.path.isdir(young))  # may still be capturing: left alone

    def test_delete_attempt(self):
        path = self.make_attempt(T0, photos=1)
        store.delete_attempt(path)
        self.assertEqual(store.attempts(), [])
        store.delete_attempt(path)  # already gone: no error
        self.assertEqual(os.listdir(store.attempts_dir()), [])

    def test_delete_refuses_paths_outside_attempts(self):
        with self.assertRaises(ValueError):
            store.delete_attempt(self.tmp.name)

    # rules

    def test_burst_rules(self):
        burst = {"first": T0, "last": T0}
        self.assertFalse(store.burst_continues(None, T0))
        self.assertTrue(store.burst_continues(burst, T0 + 9))
        self.assertFalse(store.burst_continues(burst, T0 + 10))   # gap too long
        self.assertFalse(store.burst_continues(burst, T0 - 1))    # older than the burst
        long = {"first": T0, "last": T0 + 115}
        self.assertTrue(store.burst_continues(long, T0 + 119))
        self.assertFalse(store.burst_continues(long, T0 + 121))   # burst too old overall

    def test_three_quick_failures_make_one_attempt(self):
        burst, attempts_made = None, 0
        for t in (T0, T0 + 3, T0 + 8):
            if store.burst_continues(burst, t):
                burst["last"] = t
            else:
                burst, attempts_made = {"first": t, "last": t}, attempts_made + 1
        self.assertEqual(attempts_made, 1)

    def test_new_and_last_seen(self):
        self.assertIsNone(store.last_seen())
        self.assertTrue(store.is_new("2027-01-15_08-00-00", None))
        store.mark_seen("2027-01-15_08-00-00")
        seen = store.last_seen()
        self.assertEqual(seen, "2027-01-15_08-00-00")
        self.assertFalse(store.is_new("2027-01-15_08-00-00", seen))
        self.assertTrue(store.is_new("2027-01-15_08-00-00-2", seen))
        self.assertTrue(store.is_new("2027-01-15_08-00-01", seen))

    def test_probably_you(self):
        self.assertTrue(store.probably_you(T0, T0 + 20))
        self.assertFalse(store.probably_you(T0, T0 + 21))
        self.assertFalse(store.probably_you(T0 + 5, T0))  # after the unlock

    def test_prune(self):
        day = 86400
        old = self.make_attempt(T0)
        recent = self.make_attempt(T0 + 9 * day)
        store.new_attempt(T0 - day)  # partial: never pruned
        store.save_settings({"keep_days": 5})
        store.prune(now=T0 + 10 * day)
        self.assertEqual([a["path"] for a in store.attempts()], [recent])
        self.assertTrue(any(n.endswith(".partial") for n in os.listdir(store.attempts_dir())))
        store.save_settings({"keep_days": 0})
        store.prune(now=T0 + 1000 * day)
        self.assertEqual(len(store.attempts()), 1)
        self.assertFalse(os.path.exists(old))

    def test_prune_skips_an_open_burst(self):
        a = {"time": T0, "meta": {"last_failure": T0 + 100 * 86400}}
        self.assertFalse(store.prunable(a, T0 + 100 * 86400 + 30, keep_days=1))
        self.assertTrue(store.prunable(a, T0 + 100 * 86400 + 300, keep_days=1))

    def test_secure_interval_clamps(self):
        for value, want in ((None, 10), ("abc", 10), (1, 5), (5, 5), (10, 10), (20, 30), (45, 60), (90, 90),
                            (105, 120), (9999, 120), ("30", 30)):
            self.assertEqual(store.secure_interval({"secure_interval": value}), want, value)

    def test_idle_should_look(self):
        self.assertTrue(store.idle_should_look({"no_autolock": True, "full_secure": False}))
        self.assertFalse(store.idle_should_look({"no_autolock": True, "full_secure": True}))
        self.assertFalse(store.idle_should_look({"no_autolock": False, "full_secure": False}))

    def run_looks(self, looks, start=T0, gap=3):
        state, out = store.secure_state(), []
        for i, seen in enumerate(looks):
            out.append(store.secure_step(state, seen, start + i * gap))
        return state, out

    def test_never_covers_without_a_stranger(self):
        _, out = self.run_looks(["owner", "nobody", "busy", "owner", "nobody"])
        self.assertEqual(set(out), {"stay"})

    def test_one_stranger_look_only_confirms(self):
        _, out = self.run_looks(["stranger", "owner", "stranger", "nobody"])
        self.assertEqual(out, ["confirm", "stay", "confirm", "stay"])

    def test_two_strangers_cover(self):
        _, out = self.run_looks(["stranger", "stranger"])
        self.assertEqual(out, ["confirm", "cover"])

    def test_owner_uncovers(self):
        _, out = self.run_looks(["stranger", "stranger", "owner"])
        self.assertEqual(out[-1], "uncover")

    def test_cover_closes_after_two_nobody(self):
        _, out = self.run_looks(["stranger", "stranger", "nobody", "stranger", "nobody", "nobody"])
        self.assertEqual(out[2:], ["wait", "wait", "wait", "uncover"])

    def test_locks_at_30s_if_stranger_or_busy(self):
        for last in ("stranger", "busy"):
            state, out = self.run_looks(["stranger", "stranger"])
            self.assertEqual(store.secure_step(state, last, T0 + 3 + 29), "wait")
            self.assertEqual(store.secure_step(state, last, T0 + 3 + 30), "lock")

    def test_dismissing_look_decides(self):
        # The daemon's sequence: cover up, the cover is dismissed, the look in progress finishes and is set as last.
        for seen, want in (("owner", "uncover"), ("stranger", "lock"), ("nobody", "lock"), ("busy", "lock")):
            state, out = self.run_looks(["stranger", "stranger"])
            self.assertEqual(out[-1], "cover")
            state["last"] = seen
            self.assertEqual(store.secure_dismissed(state), want, seen)

    def test_dismissed_without_owner_locks(self):
        for last in ("stranger", "nobody", "busy"):
            state, _ = self.run_looks(["stranger", "stranger", last])
            self.assertEqual(store.secure_dismissed(state), "lock", last)

    def test_expired_after_cover_seconds(self):
        state = store.secure_state()
        self.assertFalse(store.secure_expired(state, T0))  # no cover
        state["cover_since"] = T0
        self.assertFalse(store.secure_expired(state, T0 + store.COVER_SECONDS - 1))
        self.assertTrue(store.secure_expired(state, T0 + store.COVER_SECONDS))

    def test_test_cover_look(self):
        state = store.secure_state()
        state["cover_since"] = T0
        self.assertEqual(store.secure_test_step(state, "owner", T0 + 40), "uncover")
        for seen in ("stranger", "nobody", "busy"):  # nobody never uncovers a test cover
            self.assertEqual(store.secure_test_step(state, seen, T0 + 5), "wait", seen)
            self.assertEqual(state["last"], seen)
            self.assertEqual(store.secure_test_step(state, seen, T0 + 30), "lock", seen)

    def test_reset(self):
        state, _ = self.run_looks(["stranger", "stranger"])
        self.assertEqual(store.secure_step(state, "owner", T0 + 10), "uncover")
        self.assertIsNone(state["cover_since"])
        self.assertEqual(store.secure_step(state, "stranger", T0 + 20), "confirm")  # same state: counting starts over


if __name__ == "__main__":
    unittest.main()
