Place short local audio files here for bot presence sounds.

Expected filenames:
- bot_join.mp3
- bot_leave.mp3
- radio_tune_in.mp3
- radio_off.mp3

Configured in cogs/music.py:
- JOIN_SOUND_PATH        = "assets/sounds/bot_join.mp3"
- LEAVE_SOUND_PATH       = "assets/sounds/bot_leave.mp3"
- RADIO_TUNE_SOUND_PATH  = "assets/sounds/radio_tune_in.mp3"
- RADIO_OFF_SOUND_PATH   = "assets/sounds/radio_off.mp3"

The bot_* pair plays around !play; the radio_* pair replaces it for !radio
(a dial sweep on tune-in, a vintage switch-off on radio off).

Notes:
- Keep clips short (about 1-2 seconds).
- If files are missing, the bot silently skips playback.
- Bump the matching *_SOUND_TIMEOUT in cogs/music.py if you swap in a
  longer clip; the timeout must exceed the file's duration.
