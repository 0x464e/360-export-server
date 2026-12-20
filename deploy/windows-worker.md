# 360-export-server Windows worker

1. Extract the entire ZIP into a folder on your Windows x64 desktop.
2. In your controller's **Workers** page, create a worker and copy its ID and token.
3. Double-click **Start worker.cmd**. Enter the controller's HTTPS URL, worker ID, and token on first launch.
4. In the controller, check that the worker is online, then select it when queueing a probe or export.

The worker includes its own Python, media tools, and SDK. For GPU rendering, use a supported NVIDIA GPU and a compatible driver. The controller handles validation and final publication.

Later starts use your saved enrollment. The worker stores the token with Windows current-user data protection under `%LOCALAPPDATA%\360-export-server`. Extract updates into a new folder to reuse that enrollment. Use **Configure worker.cmd** to replace enrollment and start a worker with the new details. Stop any running worker before reconfiguring. Press Ctrl+C in the worker window to finish the current assignment and stop.

Inputs and results stream through the controller by default. To read directly from an SMB share, create `mappings.json` in the same local app data directory. Use the controller's storage ID and the worker's UNC path.

```json
{
  "recordings": "\\\\nas\\camera-recordings"
}
```

The Windows account needs read access to that share. The controller needs its own view of the same relative paths and file versions. Leave shared result staging unmapped to send results over HTTPS. Scratch files go under `%LOCALAPPDATA%\360-export-server\scratch`. Keep enough free space for the source and result of the largest job.
