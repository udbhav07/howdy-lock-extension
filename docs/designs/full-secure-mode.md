# Full secure mode

## Why
The owner sometimes has sensitive work open and wants the screen to **stay on** (no idle lock, no sleep) while making
sure **nobody else reads it**. Today presence-guard only delays KDE's lock; it never locks by itself, and it looks at
the camera once, just before the idle lock. Someone who walks up and only *reads* the screen is never noticed.

## Behaviour (decided by the owner)
While **Full secure mode** is on:

| In front of the camera | Result |
|---|---|
| Owner (alone or with others), typing or just looking | Nothing. Screen stays on and unlocked. |
| Nobody | Nothing. Screen stays on and unlocked. |
| Camera busy (another app holds **any** camera, e.g. a call) | Nothing. Never locks, no checks (review D2: kept as is). |
| A stranger, owner absent (2 stranger looks in a row) | **Cover** at once, then lock (below). |

**The screen must never lock because of this mode unless a stranger is there without the owner.** Meta+L still locks
when the owner chooses to.

**Cover:** a full-screen window on every monitor, hiding everything: *"The owner of this laptop is away. Please step
back. Locking in 30 s."* with a live countdown. During the 30 s the camera checks back to back:
- owner seen → cover closes, no password needed;
- **Ctrl+Shift+I** on the cover = "I'm the owner, check me": the current look is dropped and a **5 s** look starts at
  once; the cover shows "Checking… look at the camera". Owner → cover closes. Not the owner → "Not recognised", the
  cover stays and the countdown carries on (owner's request). It is not a dismissal, so it never locks by itself.
  The owner can press it **at any time during the 30 s** (owner's request), including right after a failed check:
  only a check that is still running ignores a new press; during "Not recognised" a press starts a new check. A check
  started near (or after) 0 s still finishes and decides before any lock.
  Pressing it again and again can't hold the lock off: the 30 s deadline is checked after each look, so it's at most
  one 5 s look late. No hint on the cover (builder's call: the owner knows the keys; a stranger can't pass anyway);
- **cover password** (owner's request: the face check alone can fail, e.g. bad light): the owner sets it in Settings.
  If one is set, Ctrl+Shift+I also shows a password box on the cover, next to the face check; **either one passing
  closes the cover** (same as the owner being seen). Approved calls:
  - only a salted scrypt hash is stored (in settings.json, made 0600), never the password; the cover checks it;
  - no password set → Ctrl+Shift+I is the face check only, as before;
  - the countdown keeps running while typing (pausing would let a stranger stall the lock by typing); at 0 s it
    locks and the owner logs in normally;
  - a wrong password shows "Wrong password"; after **3 wrong tries** on one cover the box goes away for the rest of
    that cover and only the face check is left;
  - changing or clearing it in Settings doesn't ask for the old one (whoever reaches Settings could turn the mode
    off anyway);
  - the Strangers record is kept: a stranger was still seen;
- nobody seen (stranger left) → cover closes;
- still a stranger (or busy) at 0 s → lock;
- the cover loses focus (Alt+Tab, minimize, Meta+D, desktop switch, click outside) → **it comes straight back**; it
  never locks by itself (owner, 2026-12-06: the owner may press a shortcut too). The countdown carries on from where
  it was, wrong-password tries carry over, and the looks keep deciding as above, so at 0 s it still locks if the
  stranger is there. This replaces the earlier "lock at once" rule (review D1).

## At a glance (mode on)

```
Full secure mode ON → screen stays on, camera checks every N s
├── Owner there (alone or with others) → nothing happens
├── Nobody there                       → nothing happens
├── Camera busy (another app)          → nothing happens
└── Stranger, owner not there (2 looks in a row)
    └── Blurred cover + 30 s countdown, 5 photos saved to Strangers
        ├── Owner seen, or Ctrl+Shift+I passes (face or cover password) → cover closes
        ├── Stranger leaves (nobody twice)     → cover closes
        ├── Stranger still there at 30 s       → screen locks
        └── Cover pushed away (Alt+Tab, etc.) → cover comes back, countdown carries on
```

## Every case, as a flow

Solid arrows are the camera loop; dotted arrows are things that can happen while the cover is up. "Look" = the IR
camera for 3 s. "busy" = any camera already in use by another app.

```mermaid
flowchart TD
    ON(["Full secure mode turned on"]) --> LCK{"Screen locked?"}
    LCK -- "yes" --> PAUSE["Paused: no looks, camera left free for Howdy face unlock"]
    LCK -- "no" --> WAIT["Waiting: screen stays on and unlocked, KDE auto-lock and sleep held off (kde-inhibit held)"]
    PAUSE -- "owner unlocks: counters reset, notification if strangers were recorded" --> WAIT

    WAIT -- "every N s (5 s, 10 s, 30 s, 1 min, 1 min 30 s, 2 min) or input after 45 s idle" --> LOOK1["Look"]
    LOOK1 --> SEE1{"What did it see?"}
    SEE1 -- "owner (alone or with others)" --> WAIT
    SEE1 -- "nobody" --> WAIT
    SEE1 -- "busy" --> WAIT
    SEE1 -- "stranger, owner not seen" --> LOOK2["Look again at once"]
    LOOK2 --> SEE2{"Stranger again?"}
    SEE2 -- "no (owner, nobody or busy)" --> WAIT
    SEE2 -- "yes" --> COVER["Cover every screen: 'The owner of this laptop is away. Please step back.' 30 s countdown, 5 photos saved to Strangers"]

    COVER --> LOOK3["Look, back to back"]
    LOOK3 --> SEE3{"What did it see?"}
    SEE3 -- "owner" --> UNCOVER["Close the cover, no password"]
    SEE3 -- "nobody, 1st in a row" --> LOOK3
    SEE3 -- "nobody, 2nd in a row (stranger left)" --> UNCOVER
    SEE3 -- "stranger or busy" --> TIME{"30 s passed?"}
    TIME -- "no" --> LOOK3
    TIME -- "yes" --> LOCKNOW["Lock the screen, Strangers record tagged Locked"]
    UNCOVER --> WAIT
    LOCKNOW --> PAUSE

    COVER -.->|"Ctrl+Shift+I"| VERIFY["Drop the current look, look for 5 s, cover shows 'Checking… look at the camera'"]
    VERIFY --> SEE4{"Owner?"}
    SEE4 -- "yes" --> UNCOVER
    SEE4 -- "no: 'Not recognised' for 2 s" --> SEE3
    COVER -.->|"Ctrl+Shift+I, cover password set"| PASS{"Right password? (3 tries per cover)"}
    PASS -- "yes" --> UNCOVER
    PASS -- "no: 'Wrong password'" --> SEE3

    COVER -.->|"pushed away: Alt+Tab, minimize, Meta+D, close, or no focus within 2 s"| BACK["New cover at once, same countdown and tries left"]
    BACK --> SEE3

    ANYOFF[["Any time: mode turned off"]] --> OFF(["Cover closes (if up), back to normal KDE auto-lock and the No auto-lock setting"])
    ANYLOCK[["Any time: screen locked another way (Meta+L, lid)"]] --> STOP["Look in progress stops, cover closes (if up)"]
    STOP --> PAUSE
```

**When it checks:**
- every *N* seconds, N picked from a dropdown in Settings: **5 s, 10 s, 30 s, 1 min, 1 min 30 s, 2 min; default
  10 s** (owner's change after review);
- right away when the keyboard/mouse is used after **45 s** without input;
- never while the screen is locked (Howdy and the lock screen own the camera then).

## Goals / non-goals / anti-goals
- Goal: stranger sees the screen for at most about N + 3 s (one interval plus one look) before it is covered.
- Goal: the owner is never locked out by a bad reading: an act needs two stranger looks in a row.
- Non-goal: hiding the screen from someone standing next to the owner (owner present = fine, as decided).
- Non-goal: a new service, a tray icon, per-app rules.
- Anti-goal: locking on "nobody", "busy", a single bad frame, or a camera error. That is the failure that matters most.

## Approaches considered
1. **Cover + 30 s countdown, lock if the cover is dismissed** (picked by the owner). Keeps the warn-first idea and
   the content is hidden during the warning.
2. Lock immediately. Safest, face unlock makes it cheap, but no warning. Not picked.
3. Small pop-up over visible content (the first idea). Content readable for 30 s; dropped.

Where it runs (builder's call, stated to the owner): a thread in the existing `presence-guard` daemon (`watch()`),
not a new service. One extra systemd unit buys nothing; settings are already re-read on each use, so the toggle works
without a restart.

## Design
**Settings** (`pg/store.py` `DEFAULTS`): `"full_secure": False`, `"secure_interval": 10`. A value that isn't one of
the six choices is read as the nearest choice (non-numbers as 10), so a hand-edited file can't break it.

**Settings page** (`pg/ui.py`): a "Full secure mode" checkbox and a "Check every" dropdown (5 s, 10 s, 30 s, 1 min, 1 min 30 s, 2 min). While it is
on, the "No auto-lock" controls are disabled with a note *"Full secure mode keeps the screen on"*: full secure takes
over.

**Decision** (`pg/store.py`, pure, unit-tested): `secure_step(state, seen, now)` → `"stay" | "confirm" | "cover" |
"uncover" | "lock"`, where `state` holds the previous look and the cover start time. Table above, plus: the first
stranger look → `"confirm"` (look again immediately); second → `"cover"`.

**Loop** (`presence-guard`, a thread started in `watch()`), each round:
1. Re-read settings. Off, or screen locked → sleep 5 s, continue (close any cover).
2. Hold `kde-inhibit --screenSaver --power sleep infinity` while the mode is on and the screen is unlocked; stop it
   when the mode is off or the screen locks. This blocks KDE's auto-lock **and** sleep. (Changed during the build:
   `SimulateUserActivity` every 30 s also resets swayidle's idle timer, which would kill the 45 s trigger; measured
   on the owner's laptop. With kde-inhibit held, swayidle still fires.)
3. `look()` and act on `secure_step`. Sleep N s, but wake early on the swayidle resume signal.

**Faster looks:** `look()` loads dlib's models and the face encodings on every call. Cache them in the process (load
once); the camera still opens only for each 3 s look, so other apps can use it in between.

**45 s trigger:** start a second swayidle in `watch()`: `swayidle timeout 45 true resume 'echo resume'` with stdout
piped; a reader thread sets a `threading.Event` the loop waits on.

**Cover** (`presence-guard cover`, a new mode in `pg/ui.py` so Qt stays out of the daemon): the daemon starts it as a
child process and kills it to uncover. It shows a frameless full-screen, stay-on-top window per screen and counts down
from 30. When the app stops being the active app (`QGuiApplication.applicationStateChanged`), or if it does not become
active within 2 s of opening (KDE focus-stealing prevention), it exits as "dismissed"; the daemon starts a new cover
at once (KDE gives a new window focus) with the seconds left and the wrong-password tries left. The daemon also owns the 30 s deadline, so no lock depends on the cover
process.

**Cover look** (owner, 2026-12-06): not plain black. The windows are see-through with KDE's own blur behind them
(KWindowEffects.enableBlurBehind via libKF6WindowSystem, called with ctypes on the cover's QWindow) with no darkening (owner,
2026-12-06: blur only); a dark box sits behind the text alone. The blur strength is KDE's own setting (Desktop
Effects > Blur); the owner picked 3 of 15 ("20 %"). If KDE's blur isn't available (`KWindowEffects.isEffectAvailable(BlurBehind)` is false, the library
is missing, or the platform isn't Wayland), the cover stays solid black: a see-through cover without blur would show the
screen.

**Getting past the cover** (owner, 2026-12-06, revised the same day): Alt+Tab, Meta+D and similar keys can't all be
blocked, and the owner may press them too. The cover comes back instead of locking; only the 30 s deadline locks.

**Testing the cover** (owner, 2026-12-06): `presence-guard cover` run by hand has no daemon behind it, so it can't
look, close or lock. `presence-guard test-cover` asks the running service (SIGUSR1) to raise a real cover now, as if
a stranger had been confirmed, only while full secure mode is on and the screen is unlocked. In a test cover the
regular looks don't decide (the owner is sitting there and would close it at once), and no Strangers photos are taken.
Ctrl+Shift+I (face or cover password), getting past the cover, and the 30 s deadline all behave exactly as for a real
stranger, so the deadline locks for real.

**Camera** (owner, 2026-12-06): one camera setting for all photos (wrong passwords and strangers). Settings shows it
as a general row, not under "Take photos on wrong password".

**Stranger record** (review D3): when the cover appears, take the usual 5 RGB photos into a **separate** history,
shown on its own **Strangers** page (not mixed into Wrong passwords), with its own "N strangers at your screen"
notification at the next unlock. Same retention (keep_days) and privacy (owner-only files) as wrong-password attempts.
Reuse `take_photos`, the attempt folder layout and the page code; only the folder and the labels differ.

**Lock:** `screensaver("Lock")` (D-Bus `org.freedesktop.ScreenSaver.Lock`).

**Docs:** README: a fourth item in the intro list, the Settings row, and a Limits line about the camera light.

**From the engineering review (builder's fixes, no owner decision needed):**
- `presence-guard idle` (the No auto-lock check) does nothing while full secure is on; otherwise two processes fight
  over the IR camera.
- A look in progress stops as soon as the screen locks, so Howdy's face unlock gets the camera.
- The face model loads the first time the mode is on, not at daemon start (~100 MB kept out of memory when off).

## Constraints and risks
- **Measured:** loading the face model takes ~4 s (imports 1.9 s + models 2.1 s), so it must be cached; the face
  detector takes ~160 ms per 320 px frame, so a 3 s look keeps one core busy: ~30 % of a core at N = 10 s.
- KWin focus-stealing prevention is at its default "Low" here, so the cover should get focus; still test first.
- **The IR camera's light is on about 3 s of every N.** At 10 s that's ~30 % of the time, at 5 s ~60 %: battery and a visible
  light. That's why N is editable.
- **The face detector only sees roughly frontal faces.** Someone reading over the owner's shoulder from a steep angle
  may count as "nobody". Accepted.
- **KDE on Wayland may not give the cover focus.** Then the cover is restarted every ~2 s until 0 s, which locks. Still only after a confirmed
  stranger, so it stays within "lock only for a stranger". Must be checked on the real desktop first.
- Howdy face model changes (`sudo howdy add`) are picked up after a service restart, because of the cache.

## Approved by the owner (2026-12-05)
All of the above, including these calls proposed by the builder:
1. Two stranger looks in a row before the cover; the second look is immediate.
2. The cover closes if the stranger leaves (nobody seen); it locks at 0 s only if they're still there.
3. Busy camera while the cover is up still locks at 0 s (a stranger was already confirmed).
4. If the cover isn't the active window within 2 s, lock at once (verify on the real desktop first).
5. Full secure mode takes over from "No auto-lock"; those controls are disabled while it's on.
6. Runs inside the existing daemon; the face model loads once.
7. Checks pause while the screen is locked.

## Left to the builder
Exact cover styling, log lines, how the loop sleeps/wakes, test layout (extend `test_store.py`).
