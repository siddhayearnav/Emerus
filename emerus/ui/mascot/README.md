# The Emerus logo and mascot

A shark-mouth plane nose in pixel art. Emerus loads these for the tray, the windows, the taskbar, notifications, the popup, the main window, the dictation pad and the phone page.

- `ready.png`, `listening.png`, `processing.png`, `speaking.png`, `paused.png`, `error.png`: one face for each state, 64x64. `mascot.png` is used for a state that has no drawing.
- `processing-2.png`, `speaking-2.png`: the second drawing. Emerus swaps between the two while it works or speaks.
- `small/`: the same faces as simple 16x16 drawings, for the tray and other small places.
- `logo.png`: the logo on its black tile, for documents.
- `emerus.ico`: the Windows icon file, 16 to 256 px. Nothing uses it yet. It's ready for a desktop shortcut or an installed app.

To use other art, replace the files, including the ones in `small/` and the `-2` ones. Drawings up to 64 px are enlarged by whole numbers so the pixels stay sharp. Larger images (512x512 or more, transparent background) are scaled smoothly.
