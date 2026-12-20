# 360-export-server for Windows

1. Extract the entire ZIP to a folder on your Windows x64 desktop.
2. Double-click **Start 360-export-server.cmd**. The app opens in your browser at `http://127.0.0.1:8000`. Use the administrator password shown in the launcher console.
3. In **Settings**, enter the recordings folder and two existing folders for the viewing library and private staging. Keep all three disjoint. Use the same local NTFS volume for the library and staging so the app can publish without overwriting existing files.
4. Select a recording, choose **Local**, and queue a probe or export.

The package includes the application, its local worker, Python, the media tools, and the Insta360 SDK. Local panorama rendering needs a supported NVIDIA GPU and driver. Keep your originals read-only.

Use **Finish and stop server** in **History** to finish active work and close the app. On restart select **Resume queue** when ready. The catalog and administrator password are stored under `%LOCALAPPDATA%\360-export-server\controller`. Extracting an update into a new folder uses the same catalog.

The controller listens on loopback. For advanced remote access, put an HTTPS reverse proxy in front of it and set `EXPORT360_SECURE_COOKIE=true` before launch. The app can then enroll external workers through **Workers**.

If the default port is occupied, run `"Start 360-export-server.cmd" --port 8001` from Command Prompt. Use `--no-browser` to open the printed URL yourself.
