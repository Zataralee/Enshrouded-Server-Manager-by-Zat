# Bellwright upgrade review

This Python-required upgrade is based on ESM-Z v0.9.6.7a. Use the Python installation that already starts ESM-Z on Windows Server 2019.

1. Back up the current ESM-Z installation and its instance data. Close the manager before replacing its application files.
2. Extract the upgrade ZIP over the existing ESM-Z folder and run `Run ESM-Z.bat`. Keep `enshrouded_manager/data` and all existing game server folders.
3. Verify that your existing Enshrouded instance appears with its settings and saves.
4. Open **Setup & Instances**, select **Bellwright**, and confirm the three UDP ports are available. SteamCMD installs the public dedicated-server app anonymously.
5. For a fresh world, leave **Start a new world** selected. After the install finishes, review **Server Config**, then start the instance. Join from Bellwright's server browser and verify that the same world loads after a restart.
6. To test import, choose **Import an existing world** during setup or use **Saves & Backups** on a stopped Bellwright instance. Select one `.sav` from the original host's `%LOCALAPPDATA%\Bellwright\Saved\SaveGames` folder. Use a save from the server's game version and keep the original. Start the server and check that the expected settlement loads.

For a later import, ESM-Z backs up any existing world before replacing its autosave. To restore that autosave, stop the server and use `savegame/World_auto.sav` from the backup ZIP as the import source.

The local tests exercise SteamCMD command construction, both install jobs, and save staging and backup with fixtures. The Windows Server 2019 live test still needs to verify dedicated-server startup, world loading, and side-by-side operation with Enshrouded.
