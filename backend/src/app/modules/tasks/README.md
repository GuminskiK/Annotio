# Task file storage

## Requester API keys

Only active requester (`requester` role), non-administrator accounts can create and
use API keys. Keys are shown once and are intended for server-side integrations;
never expose them in browser code or logs. Authenticate with `X-API-Key`.
Existing keys immediately lose access if the owner loses the requester role or
becomes an administrator.

API keys can create campaigns (`POST /api/campaigns`), create tasks
(`POST /api/tasks`, `POST /api/tasks/bulk`) in owned draft or paused campaigns,
and edit tasks only while their campaign is draft (`PATCH /api/tasks/{id}`).
Task-resource uploads use the `/api/uploads` multipart endpoints;
assignment-response uploads are not allowed.

Owners can retrieve completed results with `GET /api/export/campaign/{id}` and
`GET /api/export/task/{id}`, and progress with the corresponding `/api/stats`
endpoints. Result files can be downloaded from their response-file URLs after the
task's required assignments have been accepted. The exports include these URLs
and file metadata in a `files` array for each completed task. All existing ownership checks
apply. Campaign activation, task execution, account and API-key management,
financial operations, and administration require a session rather than an API
key. Activate campaigns in the application before collecting results.

Task input and response files are stored in SeaweedFS using its S3-compatible
API. The backend keeps file metadata in PostgreSQL and issues short-lived
presigned URLs; file bytes travel directly between the browser and SeaweedFS
through Nginx.

## Assignment encryption

The backend encrypts assignment results and drafts with AES-256-GCM before
storing them in PostgreSQL. Set `ASSIGNMENT_ENCRYPTION_KEY` in the deployment
environment or repository `.env` before running the application or Alembic.
It must be a new, random, base64-encoded 32-byte key, different from
`EMAIL_ENCRYPTION_KEY`. For example, generate it locally:

```powershell
python -c "import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

Keep the key secret and back it up separately from database backups; losing it
makes encrypted results and drafts unreadable. Do not change it without a
planned re-encryption of existing data and a way to restore older backups.
JSON exports, decrypted application memory, and other database columns are not
covered by this encryption.

## Local configuration

The backend also requires `TOTP_ENCRYPTION_KEY` in the repository `.env` or
deployment environment. Generate a separate random base64-encoded 32-byte key
using the command above; it must differ from the email and assignment keys.
TOTP secrets are encrypted with AES-256-GCM and bound to their user ID. Keep
the key secret and back it up separately from the database. Losing it prevents
verification of existing TOTP codes; changing it requires re-encryption of
existing secrets before switching keys.

Docker Compose requires `WEED_S3_SSE_KEK` in the repository `.env` file. Generate
a fresh 32-byte key locally, for example in PowerShell:

```powershell
$bytes = New-Object byte[] 32
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
[BitConverter]::ToString($bytes).Replace("-", "").ToLowerInvariant()
```

Set the resulting 64-character hexadecimal value as `WEED_S3_SSE_KEK`. Do not
commit it or share it. Back it up securely: losing the key makes encrypted
objects unreadable. Keep using the same key for the existing SeaweedFS data
volume; changing it requires a planned re-encryption/key-rotation procedure.

Set `MINIO_ACCESS_KEY` and `MINIO_SECRET_KEY` in the same `.env` file. These
legacy variable names are used by both the backend S3 client and SeaweedFS;
SeaweedFS requires them so unauthenticated S3 requests are rejected.

`S3_PUBLIC_ENDPOINT_URL` must be the browser-reachable URL ending in `/s3`
(default `https://localhost/s3`). Backend requests use the internal
`seaweedfs:8333` endpoint. The public endpoint's path prefix must be stripped by
the reverse proxy before forwarding to S3: URLs are signed for the forwarded
path and then prefixed for the browser. The SeaweedFS data volume is named
`seaweed_data`.

## Upload and playback

Uploads use authenticated `/uploads` session APIs to create, inspect, complete,
and abort multipart sessions. The browser uploads 16 MiB parts directly to S3
presigned URLs. It persists the session identifier and per-part SHA-256 hashes
in local storage, so reselecting the same file can resume safely after a reload.
After creating tasks, the task wizard also saves a per-user recovery record. If
the upload is interrupted, reopening the wizard prompts for the same files and
continues on the existing task IDs instead of creating duplicates.
The default per-file limit is 5 GiB; task resource and response quotas are
configured separately in backend settings. Part URLs are requested immediately
before a batch of up to four parts, and transient part failures are retried once
with a fresh URL. The Nginx `/s3/` request-body limit is 24 MiB; adjust it if
`S3_MULTIPART_PART_SIZE_BYTES` is raised beyond that limit.
Expired upload cleanup uses `UPLOAD_CLEANUP_BATCH_SIZE` (default 100) per
`UPLOAD_CLEANUP_INTERVAL_SECONDS` interval.

## ZIP exports

The backend worker builds the ZIP by streaming response files from and back to
SeaweedFS. Download requests authenticate with a session or requester API key,
then redirect to a short-lived S3 URL; the ZIP bytes no longer pass through the
backend. The URL is valid for at most one hour and no longer than the archive's
remaining lifetime. Treat the URL as a credential. The `/s3/` Nginx access log
is disabled to avoid recording its signed query parameters.

Archives remain available after confirmation until expiry: one hour for ZIPs
up to 1 GiB, six hours up to 10 GiB, and 24 hours for larger ZIPs. A client
must call `POST /api/export/jobs/{id}/confirm` after downloading to mark the
included answers as downloaded for the "only new" filter. Issuing a URL does
not mark them downloaded. Confirmation is an assertion by the client, not
proof that the full transfer completed. Expired archives can be generated again.
Export generation and cleanup poll every `EXPORT_WORKER_INTERVAL_SECONDS`
(default 5).
Range requests can be attempted against the S3 URL while it is valid; obtaining
a new URL does not itself guarantee that a browser resumes an existing download.

In the task wizard, selected files remain in the browser until task creation is
submitted. Removing a selected file therefore does not leave an object in
SeaweedFS. Questionnaire tasks pair the `QUESTIONNAIRE` content and response
types, and each question may include one optional image or video as reference
media. Task-resource uploads for questionnaires must include the corresponding
`question_key`; their resources retain this association when copied. Other
media task types can queue multiple input files.

File access routes continue to authorize the user and write access logs, then
redirect to a presigned object URL. Nginx streams S3 requests without buffering,
so media clients can use byte-range requests for seeking and playback.

Publishing a campaign requires at least one active task, sufficient available
funds, a resource file on each active image, video, or audio task, and no
pending task-resource uploads anywhere in the campaign. Published campaigns and
their tasks are read-only. Pausing immediately prevents new reservations while
existing assignments remain available to finish; unused budget is refunded and
the reserve for open assignments is retained.

Draft campaigns and tasks can be edited or deleted. In a paused campaign, the
requester can edit only the campaign title and description, add tasks, upload
files to active tasks, end tasks, or create a new task from an existing task.
Copies keep task types, content, settings, and references to source files, but
do not copy assignments or tokens. Ended tasks (`active=false`) are hidden from
worker discovery and cannot receive new reservations, while their existing
assignments can still finish. Tasks cannot be edited after publication.

A submitted assignment is automatically accepted after the campaign's
configured delay. The requester and assigned auditors may accept or reject it
earlier; a zero-hour delay means the next quality-worker run can auto-accept it.
The default delay is 48 hours and the configurable maximum
(`MAX_AUTO_ACCEPT_DELAY_HOURS`) defaults to 168 hours. Changing the delay while
paused also affects already-submitted assignments, using their original
submission time.
The auditor review queue includes `auto_accept_at`, calculated from the
submission time and the campaign's current delay. It is null if the submission
time is missing; the quality worker may process an eligible submission later.

A paused campaign can be resumed after rechecking its tasks and pending uploads,
and after locking funds for outstanding requirements and open assignments. In
paused state, the requester can also change the automatic approval delay. The
campaign reaches `finished` when its automatic or manually accepted work meets
the completion rule. To stop it permanently, end it while paused: it enters
`ending` until all open assignments settle, then becomes `finished`. Fully
completed active campaigns also become `finished` automatically. After the
configured 30-day retention
period, task and campaign data and associated files are purged; assignment
history remains without direct worker/task links, answer payloads, task names,
or reusable tokens. A stable per-worker history key is retained to correlate a
worker's anonymized assignment records. Apply schema changes with
`alembic upgrade head`; Docker Compose runs migrations before starting the
backend.

## Account closure and retention

Users must explicitly confirm that remaining wallet balances will pass to the
platform. The account is blocked and campaigns stop accepting new reservations.
At confirmation, the account is pseudonymized immediately: active sessions,
API keys, backup codes, avatar, quality metrics, private drafts, and direct file
access links are removed or detached. Closed-account processing continues in
the privacy worker until payments and campaign obligations settle.
After pending payments and running exports settle, the privacy worker transfers
available and locked balances separately, transfers published campaigns to a
blocked technical account, and removes account identifiers and private drafts.
Submitted answers and their files remain available under the campaign retention
policy; future payments for a deleted worker go to the platform wallet.
Campaign titles and descriptions are replaced with technical values. Open
disputes involving the technical account are decided for the other party.
Campaigns transferred to the platform close after their open assignments settle.

The worker retries failed object deletions using a persistent cleanup queue.
Payment operations stuck pending, exports stuck processing, negative balances,
or inconsistent locked funds require investigation before closure can finish.
Administrators can view the platform balance and transfers, but cannot initiate
a transfer of another user's funds. Existing unconfirmed deletion requests do
not imply consent to a transfer.

Connected Stripe accounts are closed separately after payout checks; outstanding problems
are retried and reported to administrators as described in the finance README.
This is pseudonymization, not a
guarantee that personal information is absent from task content, exports,
external services, backups, or logs.

## Media annotations

Tasks with `BOX_ANNOTATION` responses accept image or video media;
`RANGE_ANNOTATION` responses accept audio or video media. Both require 1-100
unique labels in `data_json.annotation_labels`. Image boxes are normalized
rectangles. Audio and video ranges may include optional `text` for transcription.
Video boxes use manually placed keyframes with `hold` or `linear`
interpolation—there is no automatic object tracking. Existing `ANNOTATION`
tasks remain supported, including video tasks containing both kinds.

The browser submits the versioned document under
`TaskAssignment.result_data_json.annotation`. Each item references the existing
task resource by ID; media bytes remain in SeaweedFS and are not duplicated in
the answer. Auditors review the submitted result using the same media and
annotation view as the worker.

The following examples illustrate different item types; each task uses only
items compatible with its media and response type.

```json
{
  "version": 1,
  "items": [
    {
      "id": "image-annotation-id",
      "resource_id": "task-resource-id",
      "kind": "image_box",
      "label": "Person",
      "box": { "x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4 }
    },
    {
      "id": "audio-annotation-id",
      "resource_id": "task-resource-id",
      "kind": "audio_region",
      "label": "Speech",
      "start_seconds": 1.25,
      "end_seconds": 3.5,
      "text": "Transcribed speech"
    },
    {
      "id": "video-track-id",
      "resource_id": "video-resource-id",
      "kind": "video_track",
      "label": "Person",
      "interpolation": "linear",
      "end_seconds": 5,
      "keyframes": [
        {
          "time_seconds": 1,
          "box": { "x": 0.1, "y": 0.2, "width": 0.3, "height": 0.4 }
        },
        {
          "time_seconds": 3,
          "box": { "x": 0.2, "y": 0.25, "width": 0.3, "height": 0.4 }
        }
      ]
    }
  ]
}
```
