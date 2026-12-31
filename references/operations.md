# Operations and recovery

## What counts as success

1. Capture: know the article identity and inspect the entire sequence. An unlocked session alone does not establish page readability.
2. Render: match source, reference, plan, indexed WAVs and MP3 against `complete.json`. The renderer reserves a new work directory before inference. Reusing a completed job verifies existing bytes, not a new render.
3. Screen: require `screen.json` from a successful audit. Review mismatches against the original text and audio. Numeric formatting and names can confuse ASR. Never lower thresholds to force a release. These local records assume a trusted account, not hostile input files.
4. Stage: include every prior episode in the private JSON. Compare old and new GUIDs. The builder checks duplicates within the supplied inventory only. Keep a backup outside any synced folder. Never replace a shared file by rename if its provider binds URLs to file identity.
5. Remote: only after explicit authorization and rights clearance, use the chosen host. Do not upload the working folder. Check that the original feed URL returns RSS to the intended listener, each GUID occurs once and the enclosure matches the approved host, path and length. Use a request for bytes 0-31, require HTTP 206 with the correct total and compare bytes to the local MP3. Do not follow arbitrary feed URLs or send credentials to redirects. A range check is not full playback verification. For ambiguous retries compare a full download hash as well. Never print private URLs.

## Interruptions

Preserve partial outputs. Inspect active processes, timestamps, the last numbered WAV and any earlier publication receipts. If work is still running, do not start another copy. If stopped, verify the exact source and voice before a new attempt under a fresh name. Do not splice an interrupted generation into a new one. If only hosting failed, reconcile the existing episode remotely; do not narrate again. Restore from backup only with explicit authorization.

## If you automate this later

Keep a bounded local readiness window, log sanitized reasons per check, recheck the exact News window before making an exclusive daily claim, and serialize renderers. A claim means one attempt, not success. Keep independent durable states for capture, narration, audit and publication. Never remove an uncertain claim or retry an interrupted upload blindly. Report a deadline snapshot separately from the final outcome. No schedules are installed by this skill.

The renderer limits cached MLX allocations to 512 MiB, not total active memory. It can wait up to five minutes under sustained critical pressure. A SIGKILL does not establish memory pressure; correlate the exact PID and time with system logs. When updating MLX, test a separate environment with a multi-chunk sample, full decode and local audit before switching. Compare voices on the same passage and reference; measure time, peak allocation and listen for drift before replacing a model.
