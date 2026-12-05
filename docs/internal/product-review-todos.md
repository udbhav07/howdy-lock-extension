# Product review TO-DOs

From the product review of 2026-12-06 (branch `full-secure-mode`). Top 3: items 1, 2 and 5.

## Security gaps
- [ ] **1. Covering the IR camera beats full secure mode.** A blocked camera gives near-black frames, which count as
      "nobody", and "nobody" does nothing. Opening a camera app does the same by making the camera "busy". Fix: if the
      camera is dark or busy for 2 looks in a row while the screen is in use, treat it as a stranger and show the cover.
- [ ] **2. Anyone at the unlocked screen can turn the protection off.** A stranger has 10–20 s before 2 looks confirm
      them, enough to switch off full secure mode or change the cover password in Settings. Fix: ask for the owner's
      face or cover password before turning the mode off or changing the password.
- [ ] **3. The cover can show the screen in gaps if KDE won't give it focus** (e.g. overview effects like Meta+W): it
      restarts about every 2 s. Test live first. If it happens, keep one cover window and re-show it instead of
      restarting it.
- [ ] **4. Lock retries never stop if KDE's lock call keeps failing.** Add a fallback (`loginctl lock-session`) and a log
      line.

## Everyday use
- [ ] **5. Quick on/off switch.** A system tray icon or a keyboard shortcut to toggle full secure mode, also showing
      when the camera is watching.
- [ ] **6. Battery and the camera light.** The IR light is on about 30 % of the time at 10 s.
  - [ ] Pause or slow down on battery power.
  - [ ] Check less often while it keeps seeing the owner.
- [ ] **7. Cover password confirm field.** A typo when setting it means the password won't work later (the face check
      still works, so it's not a lockout). Add a "type it again" field.
- [ ] **8. First run: pick the camera automatically** when there's only one normal camera; photos stay off until one
      is chosen today.
- [ ] **9. Records pages:** "Delete all", view a photo full-size, export.
- [ ] **10. Custom cover message**, e.g. "Back in 5 min, please don't touch".

## Engineering
- [ ] **11. Make the safe daemon simulation a permanent test**, with every real signal and system call blocked (see
      the 2026-12-06 logout: a fake pid 1 made `os.killpg` signal every user process).
- [ ] **12. Watch the blur after major KDE updates.** It calls KF6 by mangled C++ names through ctypes and depends on
      KDE's system-wide blur strength (set to 3 of 15), which panels share.
- [ ] **13. Packaging:** version numbers, a changelog, maybe a Fedora COPR package instead of `git clone` +
      `install.sh`.

## Legal and trust
- [ ] **14. Photographing other people** is regulated in some places. Add a README note that it's the owner's
      responsibility, and maybe a visible "you are being photographed" line on the cover.
