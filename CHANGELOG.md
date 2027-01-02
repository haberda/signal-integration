# Changelog

## Unreleased

- Add an opt-in Assist setting, **Answer voice messages**: in all-direct-messages mode, recorded Signal voice messages are converted to text with the selected pipeline's speech-to-text engine and answered like typed messages. Replies start with what was heard. Recordings are limited to 2 minutes; recordings that cannot be used get an explanatory reply and are never executed. Requires a `json-rpc` execution mode and signal-cli 0.14.8+.
- Add `voice_failed` to the states of the Assist last error entity.
- Fix Assist on Home Assistant 2027.1: every message got "Assist could not complete this request" because the pipeline classes are no longer importable from `assist_pipeline.pipeline`. They are now imported from the `assist_pipeline` package, which works on all supported releases. With local handling disabled, the pipeline's internal routing flag is also set again after 2027.1 resets it, so sentence triggers still cannot answer instead of the selected agent.

## 0.6.4

- Point the documentation and issue tracker links shown in Home Assistant to the public GitHub repository.

## 0.6.3

- Fix the motion camera blueprint never capturing when a group is selected as a blocking entity. Each selected entity's own state is now checked. Reimport the blueprint to apply this.
- Fix **Use default pipeline (remove override)** and an unselected Assist pipeline being rejected by the frontend as an unfilled required field, which prevented removing an override or saving Assist settings while disabled.
- Reload once instead of twice after reconfiguring or reauthenticating, and stop triggering Home Assistant's update-listener deprecation warning.
- Accept the Assist prefix in any capitalization and when followed by a line break, so `/Assist` from a phone keyboard is no longer ignored.
- Add `mentions` to incoming message events with the number, UUID and text position of each @mentioned person, so automations can tell who was mentioned. Existing event fields are unchanged.

## 0.6.2

- Fix every send being reported as failed with "Send returned no message reference" although the message was delivered. Current signal-cli-rest-api releases answer `v2/send` with a list holding one object per recipient type; the client accepted only a single object. Both shapes are now accepted, and a response without any message reference remains an uncertain failure that is never retried.
- Fix group sends being reported as failed when the message was sent but signal-cli-rest-api 0.101+ reported a failure for individual members. Such sends are now `partial`: they count as successful, update the last successful send, and no longer stop notify entities, Assist replies, or group alerts and their reminders.
- Accept the account list format from signal-cli-rest-api 0.102, which returns account objects instead of phone numbers. Numberless accounts are identified by their ACI.
- Fix Assist on Home Assistant 2026.10: with local handling disabled, sentence triggers could answer instead of the selected agent because the pipeline's internal routing flag moved. The bridge now sets it in either location and declines the request if it cannot.
- The optional test message in setup and options no longer fails for a group when only individual members could not be reached.
- Make **Do not send a test message** selectable in setup and options; it previously had an empty value, which the selector shows as no selection.
- Keep receiving when a single incoming event cannot be handled; count such events in diagnostics as `dispatch_errors` and log only the error type.
- Recheck camera blockers before captures and sends; preserve cooldown after runtime failures and let video proceed after a failed snapshot.
- Preserve phone-number quote authors in command replies.
- Add `status` to each send result, `failed_members` with failure types and shortened identifiers for partial sends, and a top-level `partial` flag. Existing response keys are unchanged.
- Log one content-free warning per send with member-failure counts, include the last send outcome in diagnostics, and raise a repair notice when a contact's safety number changed. Identities are never trusted automatically.
- Add an opt-in Assist setting, **Leave slash commands to automations**: in all-direct-messages mode, direct messages starting with `/` go to message automations instead of Assist, except the Assist prefix and `/reset`. Event permissions still apply. The troubleshooting screen shows the setting as part of the activation mode.
- Add `voice_note` to incoming message event attachments when the backend reports it (signal-cli 0.14.8+), so automations can tell recorded voice messages from other audio.
- Add a snapshot-then-video mode to the motion blueprint, retaining snapshot-only and video-only modes.
- Limit one send action to five minutes overall, covering the wait for earlier sends, attachment preparation and all destinations. Destinations not reached are reported as not attempted and an interrupted send as uncertain; nothing is retried.
- Document that restarts, reloads and option changes cancel pending acknowledgment alerts and the waiting automation run.
- Clarify Assist/event permissions, alert unavailable-state behavior and camera blueprint migration.
- Use the renamed camera blueprint filename in documentation and tests.
- Exercise blueprint triggers, failure paths, blocking changes and acknowledgment cancellation with Home Assistant automation tests.
- Test against the latest Home Assistant release in CI as well as the pinned minimum.

## 0.6.1

- Update the motion camera blueprint to send attachments with the integration's rich send action.
- Add selectable JPEG snapshots or MP4 recordings, clip duration/lookback, output directory and optional blocking entities.
- Validate both capture branches by executing their Home Assistant scripts with mocked services.

## 0.6.0

- Add an Assist troubleshooting screen with pipeline/agent information and safe clearing of conversation references.
- Support up to 64 destination-specific pipeline assignments without changing authorization or silently falling back from unavailable agents.
- Add opt-in quoted message context, limited to 2,000 characters and explicitly disclosed as input to the selected agent/provider.
- Keep new-message permissions, activation and reset behavior unchanged when quoted context is enabled.

## 0.5.4

- Add an optional typing indicator while Assist processes and replies in direct or group chats.
- Refresh indicators during longer requests and attempt to stop them on success, failure and unload.
- Bound indicator operations and isolate failures from Assist responses.

## 0.5.3

- Add an opt-in Send read receipts setting for incoming messages accepted by event permissions or Assist.
- Send receipts to the original sender for direct and group messages in polling and WebSocket modes.
- Bound receipt work, suppress duplicates, cancel pending receipts on unload and expose content-free delivery counters in diagnostics.

## 0.5.2

- Explain busy, oversized and expired Assist requests with quoted, rate-limited replies.
- Bound feedback work separately from pipeline work and cancel both on unload; never retry failed notices.
- Add content-free diagnostic sensors for Assist status, queue length, completed runs, errors, rejected requests, suppressed feedback and last error.
- Include rejection reason counters in downloaded diagnostics.

## 0.5.1

- Honor disabled local handling by using the selected agent without sentence-trigger interception.
- Start fresh conversation context when a pipeline's agent, language or local-handling preference changes, preventing retained follow-ups from using the old agent.
- Add content-free routing diagnostics for saved/running activation, pipeline selection consistency and the last completed response's local-processing status.
- Cover repeated non-local replies, intentional local handling and mid-conversation agent switching with real Home Assistant pipeline tests.

## 0.5.0

- Add direct text conversations with a selected Assist pipeline, without user-created automations.
- Configure separate Assist allowlists, direct-chat activation, a mandatory group prefix, idle timeout and optional event publishing.
- Isolate conversation references per account/chat/sender and support a reset command.
- Bound queued work, input/output sizes, session references and execution time; cancel work on unload and never automatically retry uncertain operations.
- Reply to the originating chat and quote group commands.
- Preserve Assist options when updating notification destinations and add content-free Assist diagnostics.
- Validate text-only operation against Home Assistant's real Assist pipeline.

## 0.4.0

- Guide setup through existing-account selection or in-dialog QR linking, including empty backends and account-list refresh.
- Reuse QR credentials during a linking attempt, hide expired codes, and require explicit regeneration.
- Offer Note to self during destination setup before contacts synchronize.
- Add an account overview and QR linking in options without switching the entry's bound account.
- List linked devices with timestamps and provide confirmed addition/removal, subject to backend account-role permissions.
- Keep provisioning credentials out of saved entries and avoid automatic mutation retries.

## 0.3.2

- Add an optional notification-destination checkbox when creating a group; confirmation saves the returned group ID and reloads notification entities.
- Preserve existing destinations and incoming permissions.
- Clarify that the supported backend's delete endpoint leaves the group rather than deleting it for everyone.

## 0.3.1

- Include explicit labels in both options menus so buttons remain visible when frontend translations are stale or unavailable.
- After updating, restart Home Assistant and refresh the browser to reload page titles and field translations.

## 0.3.0

- Discover running production and edge Signal add-ons and connect through Supervisor-reported internal DNS on port 8080.
- Retain manual backend configuration and selection when multiple add-ons are running.
- Add an options menu for notification settings and group management.
- Create groups, view group details, edit names/descriptions/timers/invite links/permissions, manage members and administrators, and leave groups.
- Require confirmation for group changes and avoid automatic retries after uncertain failures.
- Preserve existing notification destination IDs and incoming permissions.

## 0.2.0

- Send and remove reactions through dedicated actions.
- Receive authorized reaction events with original-message references, emoji and removal status.
- Send expiring alerts with reminders and acknowledgment matching; listeners are installed before sending and cleaned up on cancellation/unload.
- Add a binary-sensor alert blueprint that stops on acknowledgment, sensor resolution or expiry.
- Select incoming permissions from named contacts/groups; retain manual identifiers.
- Optionally send one deliberate setup test without persisting or automatically retrying that choice.
- Add filtered-event and pending-alert diagnostic counts.
- Keep message event schema version 1 and existing configuration entries compatible.

Live Signal/add-on acceptance and HACS installation remain pending; automated tests use synthetic fixtures and loopback servers.

## 0.1.0

First local release candidate; live Signal acceptance testing is still required.

- UI setup, account selection, named destinations, options, reconfiguration and proxy credential recovery.
- Modern notification entities and a rich send action with attachments, formatting, quoted replies and per-destination response data.
- WebSocket receiving in JSON-RPC modes and polling in normal/native modes.
- Authorized incoming message events, content-free event entities, deduplication and automatic reconnect.
- Separate API/receiver connectivity diagnostics and message timestamps.
- HACS packaging, local brand assets, an automation blueprint and validation workflows.
