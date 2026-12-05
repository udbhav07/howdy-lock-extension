# howdy-lock-extension

`presence-guard` adds four things to KDE Plasma with [Howdy](https://github.com/boltgolt/howdy):

1. **No auto-lock while you're at the screen.** Just before KDE's idle lock fires, it checks the IR camera. If you're there, the lock timer restarts. If not, KDE locks as usual.
2. **Full secure mode.** Keeps the screen on. If someone else sits down while you're away, it covers the screen, warns them, and locks after 30 s. On the cover, press Ctrl+Shift+I to have the camera check that it's you, or type your cover password; if the cover is pushed away (Alt+Tab, Meta+D), it comes straight back and the countdown carries on.
3. **Photos.** Each time, 5 photos are taken and shown in a notification when you next unlock:
   - **Wrong passwords:** whoever types a wrong password on the lock or login screen.
   - **Strangers:** whoever full secure mode finds in front of the camera while you're away.
4. **Face or password, whichever is first.** The lock screen no longer makes you wait for the face check before you can type.

<p align="center"><img src="docs/images/cover.jpg" width="520" alt="Full secure mode: the blurred cover with its countdown on a laptop"></p>

## Install

You need Howdy working with your face added (`sudo howdy add`), on KDE Plasma 6 Wayland (tested on Fedora 44).

```bash
git clone https://github.com/udbhav07/howdy-lock-extension.git
cd howdy-lock-extension
./install.sh
```

The installer asks for sudo once. It installs any missing packages, the app and its services, and sets up face-or-password unlock. Run it again after `git pull`.

Then open **Presence Guard → Settings** and pick your camera. Photos stay off until you do.

`./install.sh --user-only` skips the parts that change system files: the login-screen watcher and the face-or-password change.

## The app

Open **Presence Guard** from the app menu, or run `presence-guard ui`.

| Wrong passwords | Strangers |
|---|---|
| ![Wrong passwords page](docs/images/wrong-passwords.png) | ![Strangers page](docs/images/strangers.png) |
| **Status** | **Settings** |
| ![Status page](docs/images/status.png) | ![Settings page](docs/images/settings.png) |

The screenshots use sample data.

| Page | What's there |
|---|---|
| **Wrong passwords** | Every attempt with its time and photos. Delete removes one. Attempts within 20 s of your own unlock are tagged "Probably you". |
| **Strangers** | Everyone full secure mode caught at your screen while you were away, with their photos and a "Locked" tag if it locked. Delete removes one. |
| **Status** | Which services are running, the cameras, and a "Check camera now" button. |
| **Settings** | **Camera for photos**, used for wrong passwords and strangers. **Full secure mode** on/off, how often it checks (5 s to 2 min), and a **cover password**. **No auto-lock** on/off, and who keeps the screen unlocked: only you, or anyone in front of the camera. **Wrong-password photos** on/off. How many days to keep records (default 30, 0 = forever). |

Settings take effect immediately. Photos are stored in `~/.local/share/presence-guard/`, readable only by your account.

## Commands

```bash
presence-guard check   # one look: owner / stranger / nobody / busy
presence-guard photo   # test the chosen camera
presence-guard ui      # open the app
presence-guard test-cover  # full secure mode on: raise a real cover now to try it
```

## Limits

- If `pam_faillock` locks the account, later attempts aren't photographed.
- While any app holds a camera open, auto-lock is skipped. Meta+L still locks.
- Full secure mode turns the IR camera on for 3 s every check (about 30 % of the time at 10 s, 60 % at 5 s), and checks pause while any camera is in use.
- In full secure mode the camera checks only roughly frontal faces; someone reading from a steep angle may not be noticed.

## Uninstall

```bash
./uninstall.sh           # removes everything; asks before deleting your photos and settings
./uninstall.sh --purge   # same, deletes photos and settings without asking
```

It also puts Howdy back in front of the password, undoing face-or-password.

Your Howdy face model stays in `/etc/howdy/models/` and is never copied into this repo.
