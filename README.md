# Spotify Migrator for Windows

A standalone Python helper for copying playlists and Liked Songs from an Exportify or Spotify Account Data ZIP into the Spotify desktop app. It uses Windows accessibility controls and keyboard shortcuts. No Spotify developer app, API key, ChatGPT or Codex session is required.

**Experimental.** The full live rerun was interrupted during testing. The desktop app can change, and hidden or renamed playlists can cause duplicates. Review [Spotify's user guidelines](https://www.spotify.com/us/legal/user-guidelines/) before using automation.

## Quick start

1. Download [Spotify-Free-Windows.zip](https://github.com/Deimos2002/spotify-migrator/releases/download/v0.1.0-beta.1/Spotify-Free-Windows.zip) and extract the whole folder. Install Python 3.10 or later with Tkinter.
2. Sign into the destination account in Spotify for Windows. Set the language to English, maximize the window, expand Your Library and clear filters. Check default playlist visibility. Newly created playlists, including the temporary copy of Liked Songs, may be public.
3. In the extracted folder run `python .\Spotify-Free.py`. Select the source export ZIP and review the summary.
4. Focus Spotify. **F10** checks an existing migration without changing the library. **F9** imports missing lists and saves likes. Hold **Esc** to stop.

Leave the computer unlocked and Spotify focused during a run. Both modes use your mouse and overwrite the clipboard. F9 attempts to remove its own uniquely named temporary playlist after checking the save. Progress is specific to an export, so resume only on the same account. Keep backups and check [the full guide](Free-guide.txt) before retrying an interrupted run.

## Run from source

The release ZIP bundles comtypes with its license. For a Git checkout, install it first.

```powershell
python -m pip install -r requirements.txt
python .\Spotify-Free.py
```

Run `python test_transfer.py` on Windows for offline transfer tests using synthetic data. Never commit your export or progress files.

This is an independent project with no affiliation with Spotify.
