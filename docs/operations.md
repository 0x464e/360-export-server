# Import and recovery behavior

## Classification and review

Discovery records nested MP4, INSV, INSP, JPEG, LRV and DNG paths, including companion groups within the same folder. It works while SDK workers are offline. Empty files, unsettled sizes or modifications, group ambiguity and unhealthy storage block automated work. Preview and RAW companions stay in the catalog without separate exports. The SDK probe action runs on a compatible worker and combines its evidence with controller FFprobe and ExifTool readings. Evidence is associated with that source revision and probe policy version.

Approve an already-viewable MP4 as **flat** before copying. The controller compares the full original and copy digests, independently probes the file, and decodes samples. The ordinary sphere path combines camera and mode evidence, layout, gyro, native panorama size, color, and exact rational timing. It accepts known ordinary X5/X6 SDR video up to 50 fps when those checks agree. INSP photo gating uses matching camera metadata and full-size JPEG payload evidence. Bullet Time, PureVideo, uncertain high-frame-rate timing and other unusual modes remain available in Review. Bullet Time can receive an externally rendered flat orbit file through a manual disposition.

## Plans and metadata

The baseline uses HEVC, AI stitching, FlowState and lens color/brightness fusion. The profile also supports optical flow, accessory selection, a native-size ceiling, full decode and a time zone. The default bitrate follows the SDK's observed first-track target. Explicit targets and fractions of verified combined video stream rates are available. An optional maximum limits the intended target. History shows the planned target and measured output rate. This trial policy still needs hardware comparison at alternative bitrates.

Each attempt uses a saved profile and input revision. The controller checks decoded samples, expected geometry, video codec, spherical tags, color, rational frame rate and audio layout. Output video duration can differ by up to 1.1 source frames. Audio tail tolerance is the larger of 50 ms or two frames. Photo output requires a fresh panorama JPEG, valid dimensions and GPano readback. ExifTool restores allowlisted model, capture time and eligible static GPS metadata and verifies encoded media identity after repair. Missing offsets remain unknown unless supplied through a time zone for an unambiguous wall time. Timezone selection for a known instant changes the displayed time. Clock correction explicitly shifts it. Timed GPS more than five seconds after the source anchor is flagged late and omitted from export metadata.

## Queue and schedules

- **Manual** is the default. Setup and startup inventory never start a full backfill. Select recordings to process.
- **Immediate** and **Delayed** apply to media first seen after the initial healthy inventory for that policy. Delayed jobs recheck source existence and stability before dispatch. Scoped probes are queued when camera media needs evidence.
- **Scheduled** evaluates the configured local daily slot for one minute while the controller is running. It uses the first occurrence of an ambiguous fall-back slot and skips a nonexistent spring-forward slot. Missed slots wait for the next scheduled day.
- Automatic plans require a verified ordinary sphere. Flat copy remains explicit. A pinned worker remains the requested target until an operator retargets the queued job or cancels and restarts its active attempt.
- **Pause queue** prevents new claims. **Finish current work** drains all active attempts and controller publication. The queue mode is persisted. **Finish and stop server** exits the controller process once work reaches **Safe to stop**. You can also drain and stop it through Compose.

A controller issues one renewable lease per worker attempt. Failed attempts can be retried under a new ID with capped backoff. Interrupted data ranges and upload chunks have bounded retries within the same attempt. An expired or canceled attempt cannot publish its output. Recovery after a crash uses the durable publish intent, staging identity and final digest. An unsupported atomic link or conflicting name goes to Review. Grant workers access to a dedicated shared staging directory for attempt outputs. Keep that directory separate from the live library. Clean attempts are swept from scratch after a grace period.

## Manual dispositions and managed removal

Upload or adopt a completed flat MP4 or a tagged 360 export. Adoption validates the existing library file and records its ownership. An upload is validated in private staging before a no-clobber publish. **Mark handled without a file** and **Skip** persist as dispositions. Restore a skipped or handled item to make it eligible for selection again.

A missing source preserves its catalog entry. The controller distinguishes confirmed absence from mount failure, partial scans and large disappearances on roots without an independent marker. Use **Review** to preview and confirm removal of managed copies after a healthy scan. The confirmation checks source absence and the same output identity and bytes again. Adopted and uploaded outputs stay protected.

## Immich and notifications

Use Immich's own periodic external library scans by default. To request a debounced library scan after completed automated batches, set `EXPORT360_IMMICH_URL`, `EXPORT360_IMMICH_LIBRARY` and `EXPORT360_IMMICH_KEY` on the controller. Use the external library ID and a key with permission for its scan endpoint. Scan state and retries appear in History. API scan requests have no effect on existing import receipts. [Immich external libraries](https://docs.immich.app/features/libraries/), [Immich scan endpoint](https://api.immich.app/endpoints/libraries/scanLibrary)

For a provider-neutral batch notification, set `EXPORT360_NOTIFICATION_URL` and optionally `EXPORT360_NOTIFICATION_TOKEN`. The controller POSTs the event `stitch.batch.finished`, a batch identifier and job counts by state. It sends the batch ID as the `Idempotency-Key` for consumers that deduplicate retries.

Use `/health` for liveness, `/ready` for database readiness and authenticated `/metrics` for job counts by state. Operational logs exclude source paths, GPS, credentials and raw vendor logs. Vendor helper exit status and completion messages are checked together with independently validated output.
