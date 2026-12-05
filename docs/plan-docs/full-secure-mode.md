# Full Secure Mode Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "Full secure mode" setting that keeps the screen on and unlocked, covers it the moment a stranger (without the owner) is seen, locks if the stranger stays 30 s or gets past the cover, and records the stranger's photos on a separate Strangers page.

**Architecture:** Pure decision rules and storage live in `pg/store.py` (unit-tested). A `SecureGuard` thread in the existing daemon (`presence-guard watch`) runs the camera loop and owns all actions. The cover is a separate Qt process (`presence-guard cover`) that the daemon starts and kills; it only reports "dismissed" by exiting.

**Tech Stack:** Python 3, PySide6 (already used by `pg/ui.py`), dlib/OpenCV via Howdy's models (already used by `look()`), swayidle, KDE `org.freedesktop.ScreenSaver` over `gdbus`. No new dependencies.

**Spec:** `docs/designs/full-secure-mode.md`

## Global Constraints

- Never lock because of this mode unless the latest look shows a stranger without the owner (or the cover was dismissed and the latest look did not see the owner).
- Interval setting `secure_interval`: a dropdown of exactly 5, 10, 30, 60, 90, 120 seconds, labelled "5 s", "10 s", "30 s", "1 min", "1 min 30 s", "2 min"; default 10. Any other stored value reads as the nearest choice (ties go to the larger); non-numbers read as 10.
- Act only after **2 stranger looks in a row**; the second look starts immediately.
- Cover countdown: **30 s**. Text: "The owner of this laptop is away. Please step back." plus "Locking in N s".
- Extra trigger: input after **45 s** without input.
- **Ctrl+Shift+I** on the cover: a **5 s** owner check (`VERIFY_SECONDS = 5`). Owner → uncover; otherwise the cover stays, countdown continues. Never a dismissal. Cover text while checking: "Checking… look at the camera"; after a failed check: "Not recognised" for 2 s.
- Any camera busy → no checks, no lock (outside the cover). Busy during the cover counts as "still there".
- Hold `kde-inhibit --screenSaver --power sleep infinity` while the mode is on and the screen is unlocked (see spec step 2).
- Stranger records: same folder layout, `keep_days` retention and 0700 privacy as attempts, in their own folder and page.
- Commit messages: short and plain, no attribution lines.

## Review Focus

1. Owner sits with a friend, looks at their phone; the cover appears over the owner's work and the owner clicks it → must close, not lock, if the latest look saw the owner (Task 2 `test_dismissed_*`).
2. Stranger turns away for one look → one "nobody" must not close the cover; two in a row do (builder's call, Task 2 `test_cover_closes_after_two_nobody`).
3. Meta+L or a Howdy unlock during a look → the look stops, no cover/lock actions while locked, state resets at unlock (Task 5 manual step + Task 2 `test_reset`).
4. Hand-edited `settings.json` with `"secure_interval": "abc"` or `1` or `45` or `9999` → 10 / 5 / 60 / 120 (Task 2 `test_secure_interval_clamps`).
5. A stranger presses Ctrl+Shift+I over and over → the cover stays and the screen still locks at 30 s, at most one 5 s look late (Task 5 live check).
6. Service restarted mid-capture of a stranger → the partial is recovered into Strangers, never into Wrong passwords (Task 3 `test_recover_partials_keeps_kind`).

---

### Task 1: Cover window (`presence-guard cover`)

Built first because KDE Wayland focus behaviour decides whether the design holds.

**Files:**
- Modify: `pg/ui.py` (add `CoverWindow`, `cover_main()`)
- Modify: `presence-guard` (`mode == ["cover"]` → `sys.exit(ui.cover_main())`, docstring line)

**Interfaces:**
- Produces: `ui.cover_main() -> int`. Exit codes: `0` = terminated by the daemon (SIGTERM), `3` = dismissed (app lost activation, a cover was closed, or not active within 2 s of showing).
- Produces: constants in `pg/ui.py`: `COVER_SECONDS = 30`, `COVER_FOCUS_GRACE_MS = 2000`.
- Produces: on Ctrl+Shift+I the cover writes the line `verify` to stdout (flushed) and stays open.

- [ ] **Step 1: Implement `CoverWindow(QWidget)` and `cover_main()`**
  One frameless `Qt.WindowStaysOnTopHint` window per `QGuiApplication.screens()`, placed with `setScreen()` + `showFullScreen()`, black background, centred text from Global Constraints, a 1 s `QTimer` counting down from `COVER_SECONDS` (display only; the daemon owns the real deadline, so stop at 0 and keep showing "Locking…"). `closeEvent` → exit 3. Connect `QGuiApplication.applicationStateChanged`: once it has been `Qt.ApplicationActive`, any other state → exit 3. A single-shot `COVER_FOCUS_GRACE_MS` timer → exit 3 if it never became active. `QShortcut(QKeySequence("Ctrl+Shift+I"))` on each window → print `verify`, flush, show "Checking… look at the camera"; if still open 6 s later show "Not recognised" for 2 s, then the countdown text again. Install `signal.signal(SIGTERM, ...)` → `app.exit(0)` (with a 200 ms no-op `QTimer` so Python sees the signal).

- [ ] **Step 2: Manual check on the real desktop (tell the owner first: it covers the screen)**
  Run: `./presence-guard cover; echo "exit=$?"` and, in another shell, test each:
  - Leave it: countdown reaches 0 and shows "Locking…"; then `pkill -TERM -f "presence-guard cover"` → `exit=0`.
  - Alt+Tab → `exit=3` within a second.
  - Ctrl+Shift+I → `verify` printed, the window stays, "Checking…" then "Not recognised" (no daemon running).
  - Meta key (launcher) → `exit=3`.
  - Start it from the service context: `systemd-run --user --collect --pipe ./presence-guard cover; echo $?` → it must get focus (does not exit 3 within 2 s while untouched).
  Expected: all four as stated. If the service-context launch never becomes active, stop and report to the owner before Task 5 (the 2 s rule would then lock on every cover).

- [ ] **Step 3: Commit**
  `git commit -m "Add the full-screen cover window"`

---

### Task 2: Settings and decision rules (pure)

**Files:**
- Modify: `pg/store.py` (`DEFAULTS`, new rules section functions)
- Test: `test_store.py`

**Interfaces:**
- Produces: `DEFAULTS` gains `"full_secure": False, "secure_interval": 10`.
- Produces: `SECURE_INTERVALS = (5, 10, 30, 60, 90, 120)`, `COVER_SECONDS = 30`, `CONFIRM_LOOKS = 2`.
- Produces: `secure_interval(s: dict) -> int`.
- Produces: `idle_should_look(s: dict) -> bool` = `no_autolock` on and `full_secure` off.
- Produces: `secure_state() -> dict` = `{"strangers": 0, "nobodies": 0, "cover_since": None, "last": None}`.
- Produces: `secure_step(state: dict, seen: str, now: float) -> str` (mutates `state`), returns one of `"stay"`, `"confirm"`, `"cover"`, `"wait"`, `"uncover"`, `"lock"`.
- Produces: `secure_dismissed(state: dict) -> str` → `"uncover"` if `state["last"] == "owner"` else `"lock"`.

Rules for `secure_step` (`seen` ∈ owner/stranger/nobody/busy; always set `state["last"] = seen`):
- Not covered: `stranger` → `strangers += 1`; at `CONFIRM_LOOKS` → set `cover_since = now`, reset counters, return `"cover"`; else `"confirm"`. Anything else → `strangers = 0`, `"stay"`.
- Covered: `owner` → `"uncover"`. `nobody` → `nobodies += 1`; at 2 → `"uncover"`, else `"wait"`. `stranger`/`busy` → `nobodies = 0`; `now - cover_since >= COVER_SECONDS` → `"lock"`, else `"wait"`.
- `"uncover"` and `"lock"` reset the state to `secure_state()` values (keeping `last`).

- [ ] **Step 1: Write the failing tests** (add to `StoreTest`)

```python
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

def test_dismissed_with_owner_last_uncovers(self):
    state, _ = self.run_looks(["stranger", "stranger", "owner"])
    self.assertEqual(store.secure_dismissed(state), "uncover")

def test_dismissed_without_owner_locks(self):
    for last in ("stranger", "nobody", "busy"):
        state, _ = self.run_looks(["stranger", "stranger", last])
        self.assertEqual(store.secure_dismissed(state), "lock", last)

def test_reset(self):
    state, _ = self.run_looks(["stranger", "stranger"])
    self.assertEqual(store.secure_step(state, "owner", T0 + 10), "uncover")
    self.assertIsNone(state["cover_since"])
    self.assertEqual(store.secure_step(state, "stranger", T0 + 20), "confirm")  # same state: counting starts over
```

- [ ] **Step 2: Run them, expect failures**
  Run: `python3 -m unittest test_store -q`
  Expected: errors `module 'pg.store' has no attribute 'secure_interval'` (and the other new names).

- [ ] **Step 3: Implement the constants and functions above in `pg/store.py`** (rules section)

- [ ] **Step 4: Run the tests, expect all pass**
  Run: `python3 -m unittest test_store -q` → `OK`

- [ ] **Step 5: Commit** `git commit -m "Add full secure mode settings and rules"`

---

### Task 3: Stranger records in their own folder

**Files:**
- Modify: `pg/store.py`
- Test: `test_store.py`

**Interfaces:**
- Produces: `KINDS = ("attempts", "strangers")`. Every function below takes `kind="attempts"` as its last parameter, so existing callers are unchanged:
  `attempts_dir(kind)`, `new_attempt(t, kind)`, `recover_partials(now=None, min_age=60, kind="attempts")`, `attempts(kind)`, `last_seen_file(kind)`, `last_seen(kind)`, `mark_seen(name, kind)`.
- `attempts_dir("strangers")` = `<data_dir>/strangers`. `last_seen_file("strangers")` = `.../presence-guard/last_seen_strangers` (attempts keeps `last_seen`).
- `delete_attempt(path)` accepts a path directly inside either kind's folder, still raises `ValueError` otherwise.
- `prune(now=None)` prunes both kinds.
- Stranger meta (written by Task 5): `{"first_failure": t, "last_failure": t, "photos": n, "error": e, "locked": False}`. `first_failure`/`last_failure` are reused so `attempts()` and `prunable()` work unchanged.

- [ ] **Step 1: Write the failing tests**

```python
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
    s = store.finish_attempt(store.new_attempt(T0, "strangers"), {"first_failure": T0, "last_failure": T0})
    store.save_settings({"keep_days": 1})
    store.prune(now=T0 + 2 * 86400)
    self.assertEqual(store.attempts("strangers"), [])

def test_recover_partials_keeps_kind(self):
    store.new_attempt(T0, "strangers")
    store.recover_partials(now=T0 + 120, kind="strangers")
    self.assertEqual(len(store.attempts("strangers")), 1)
    self.assertEqual(store.attempts(), [])
```

- [ ] **Step 2: Run, expect failures** (`TypeError: ... takes 1 positional argument` / unexpected `kind`)
- [ ] **Step 3: Add the `kind` parameter through the functions listed; `prune` loops `KINDS`**
- [ ] **Step 4: Run all tests** → `OK` (the 19 existing tests must still pass)
- [ ] **Step 5: Commit** `git commit -m "Store stranger records in their own folder"`

---

### Task 4: Faster, stoppable looks; idle check stands aside

**Files:**
- Modify: `presence-guard` (`look()`, `__main__` idle branch, docstring)

**Interfaces:**
- Produces: `face_models() -> tuple` loading Howdy config, encodings, detector, predictor, encoder once per process (module-level cache). Model changes after `sudo howdy add` need a service restart (noted in the design).
- Produces: `look(stop: threading.Event | None = None, seconds: float = LOOK_SECONDS) -> str | None`: unchanged results; returns `None` as soon as `stop` is set (checked before each frame read). `camera_in_use()` check stays first, so the models load only when the camera is free.
- Idle branch becomes: `if store.idle_should_look(s) and not screen_locked() and store.stop_autolock(look(), s): report_activity()`.

- [ ] **Step 1: Make the change**
- [ ] **Step 2: Verify**
  Run: `./presence-guard check; echo $?` → prints one of owner/stranger/nobody/busy, exit 0 only for owner (sit in front of the IR camera: `owner`, exit 0).
  Run: `python3 -c "import runpy,threading,time; g=runpy.run_path('presence-guard', run_name='g'); e=threading.Event(); threading.Timer(0.5,e.set).start(); t=time.time(); print(g['look'](e), round(time.time()-t,1))"` from the repo dir → `None` and well under 3 s plus model load.
  Run: `python3 -m unittest test_store -q` → `OK`
- [ ] **Step 3: Commit** `git commit -m "Cache the face model and let looks stop early"`

---

### Task 5: The secure loop in the daemon

**Files:**
- Modify: `presence-guard` (`SecureGuard` class, `watch()`, `notify()` callers untouched here)

**Interfaces:**
- Consumes: Task 1 `presence-guard cover` exit codes; Task 2 `secure_interval`, `secure_state`, `secure_step`, `secure_dismissed`, `COVER_SECONDS`; Task 3 `new_attempt(t, "strangers")`, `finish_attempt`, `read_meta`/`write_meta`; Task 4 `look(stop)`.
- Produces: `class SecureGuard` with `start()`, `locked(is_locked: bool)` (called by `watch()` on every `ActiveChanged`), `poke()` (called on swayidle resume).

Behaviour (one daemon thread, plus the swayidle reader thread):
- `watch()` starts `SecureGuard`, starts `swayidle timeout 45 true resume 'echo resume'` with `stdout=PIPE` and a reader thread that calls `guard.poke()` per line, and calls `guard.locked(True/False)` on `ActiveChanged (true` / `ActiveChanged (false`. Initial lock state from `screen_locked()`.
- Loop: re-read settings each round. Off or locked → close any cover, reset state, wait up to 5 s, continue.
- Call `report_activity()` whenever 30 s have passed since the last call (while on and unlocked).
- `seen = look(stop)` where `stop` is set by `locked(True)`, by the cover process exiting, and by turning the mode off. `None` → skip to the next round (do not feed `secure_step`).
- Act on `secure_step`: `"confirm"` → next look at once; `"cover"` → start `[ME, "cover"]` (`Popen`), start stranger photos in a thread (below), then look back to back; `"wait"` → look again at once; `"uncover"` → terminate cover (`SIGTERM`, `wait(2)`); `"lock"` → `screensaver("Lock")`, terminate cover, set `locked: True` in the stranger record's meta; `"stay"` → wait `secure_interval(s)` s on an `Event` that `poke()` sets.
- Start the cover with `stdout=PIPE`; a reader thread, on each `verify` line, sets a `verify` flag and the current look's `stop`. The next look is `look(stop, seconds=VERIFY_SECONDS)` (`VERIFY_SECONDS = 5` in `presence-guard`), started at once, and its result goes through `secure_step` like any other (owner → `"uncover"`; stranger/busy past the deadline → `"lock"`).
- Cover exits on its own (return code 3, or any code not caused by our terminate) → apply `secure_dismissed(state)` immediately (lock or uncover).
- Stranger photos: if `settings()["camera"]` is set, `take_photos(camera, new_attempt(t, "strangers"))` then `finish_attempt` with the stranger meta from Task 3; otherwise finish with `photos: 0, error: "no camera chosen"`. Exceptions go to the journal (`traceback.print_exc()`), never stop the loop.
- On start, `store.recover_partials(kind="strangers")`.

- [ ] **Step 1: Implement**
- [ ] **Step 2: Unit tests still pass** `python3 -m unittest test_store -q` → `OK`
- [ ] **Step 3: Live check (tell the owner first)** `systemctl --user restart presence-guard`, turn the mode on with `python3 -c "from pg import store; store.save_settings({'full_secure': True})"`, then:
  - Sit in front: `journalctl --user -u presence-guard -f` shows no cover; screen stays on past KDE's lock timeout.
  - Leave the camera's view for 5 minutes: no lock, screen on.
  - Have another person sit in front alone: cover within ~10 s + 6 s; a Strangers folder appears in `~/.local/share/presence-guard/strangers/`; after 30 s the screen locks and its meta has `"locked": true`.
  - Repeat; owner returns within 30 s → cover closes without a password.
  - Repeat; stranger presses Alt+Tab → immediate lock.
  - Repeat; owner comes back and presses Ctrl+Shift+I → cover closes within ~5 s.
  - Repeat; stranger keeps pressing Ctrl+Shift+I → cover stays, screen locks by ~35 s.
  - Meta+L during a look → face unlock works first try.
  - Turn the mode off while covered → cover closes within 5 s.
- [ ] **Step 4: Commit** `git commit -m "Add the full secure mode loop"`

---

### Task 6: Announce strangers at unlock

**Files:**
- Modify: `presence-guard` (`Worker.unlock`, `notify`)
- Modify: `pg/ui.py` (`main`, `MainWindow`, single-instance message)

**Interfaces:**
- Produces: `notify(new: list, since: str | None, kind: str = "attempts")`. Strangers: title `"N stranger(s) at your screen"`, body `"While you were away · latest <time>"`; click runs `ME ui --strangers --since=<since>`.
- `Worker.unlock` (lock-screen worker only, `source == "lock"`) also does, for `kind="strangers"`: new = `is_new(name, last_seen("strangers"))`, `mark_seen(newest, "strangers")`, `notify(new, seen, "strangers")`.
- `ui.main(since=None, page="attempts")`; CLI flag `--strangers` sets `page="strangers"`. Single-instance message becomes `json.dumps([page, since])`; receiver accepts only a 2-list of (`"attempts"`|`"strangers"`, `None`|str). `MainWindow.open_with(since, page="attempts")` selects that page and applies `since` to it.

- [ ] **Step 1: Implement** (Strangers page class arrives in Task 7; until then `open_with` falls back to attempts if no page has that kind)
- [ ] **Step 2: Verify the single-instance path** with the offscreen two-process check used for the single-instance feature: `QT_QPA_PLATFORM=offscreen XDG_RUNTIME_DIR=<tmp>`; first instance running; `./presence-guard ui --strangers --since=` → second exits 0 and the first receives `["strangers", ""]`.
- [ ] **Step 3: Commit** `git commit -m "Announce strangers at unlock"`

---

### Task 7: Strangers page, settings, status

**Files:**
- Modify: `pg/ui.py`

**Interfaces:**
- `AttemptsPage` gains class attributes `kind = "attempts"`, `empty_text`, `since_text` (`"{n} attempt(s) since your last unlock"`); it passes `self.kind` to `store.attempts`, `store.attempts_dir` (watcher). `StrangersPage(AttemptsPage)`: `title = "Strangers"`, `kind = "strangers"`, empty text `"No strangers seen at your screen."`, since text `"{n} stranger(s) since your last unlock"`.
- `AttemptCard`: tag `"Locked"` when `meta.get("locked")`; the delete button's accessible name says "record" instead of "attempt".
- `PAGES = [AttemptsPage, StrangersPage, StatusPage, SettingsPage]`; `MainWindow` passes `since` only to the page whose `kind` matches the launch's `page`.
- Settings: checkbox `"Full secure mode: keep the screen on, cover and lock it only for a stranger"`, dropdown `"Check every"` (`QComboBox`, items from `SECURE_INTERVALS` with the labels in Global Constraints, item data = seconds), saved as `full_secure` / `secure_interval`. While on: the No auto-lock checkbox and "Stay unlocked" combo are disabled and a note `"Full secure mode keeps the screen on"` shows.
- Status: row `"Full secure mode"` → `"on, every N s"` or `"off"`.

- [ ] **Step 1: Implement**
- [ ] **Step 2: Verify** `./presence-guard ui`: Strangers page lists the Task 5 records with "Locked" tags; Delete works; toggling Full secure greys out No auto-lock; the dropdown offers exactly the six choices and reopens on the saved one; `settings.json` shows the values; Status shows the row. `python3 -m unittest test_store -q` → `OK`.
- [ ] **Step 3: Commit** `git commit -m "Add the Strangers page and full secure settings"`

---

### Task 8: README

**Files:**
- Modify: `README.md` (only the lines below; the owner's own uncommitted README edit must not be committed with it: stage with `git add -p`)

- Intro list: add `4. **Full secure mode.** Keeps the screen on. If someone else sits down while you're away, it covers the screen, warns them, and locks after 30 s.`
- App table: add a **Strangers** row; Settings row gains "**Full secure mode** on/off and how often it checks (5 s to 2 min)."
- Limits: `- Full secure mode turns the IR camera on for 3 s every check (about 30 % of the time at 10 s, 60 % at 5 s), and checks pause while any camera is in use.`

- [ ] **Step 1: Edit** · **Step 2:** `git diff --cached README.md` shows only these lines · **Step 3: Commit** `git commit -m "Document full secure mode"`
