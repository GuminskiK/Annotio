# Task file storage

## Requester API keys

Only active requester (`requester` role), non-administrator accounts can create and
use API keys. Keys are shown once and are intended for server-side integrations;
never expose them in browser code or logs. Authenticate with `X-API-Key`.
Existing keys immediately lose access if the owner loses the requester role or
becomes an administrator.

API keys can create campaigns (`POST /api/campaigns`), create tasks
(`POST /api/tasks`, `POST /api/tasks/bulk`) and edit tasks in owned draft or paused
campaigns (`PATCH /api/tasks/{id}`). Task-resource uploads use the `/api/uploads`
multipart endpoints; assignment-response uploads are not allowed.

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

## Local configuration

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
`seaweedfs:8333` endpoint. The SeaweedFS data volume is named `seaweed_data`.

## Upload and playback

Uploads use authenticated `/uploads` session APIs to create, inspect, complete,
and abort multipart sessions. The browser uploads 16 MiB parts directly to S3
presigned URLs. It persists the session identifier and per-part SHA-256 hashes
in local storage, so reselecting the same file can resume safely after a reload.
After creating tasks, the task wizard also saves a per-user recovery record. If
the upload is interrupted, reopening the wizard prompts for the same files and
continues on the existing task IDs instead of creating duplicates.
The default per-file limit is 5 GiB; task resource and response quotas are
configured separately in backend settings.

In the task wizard, selected files remain in the browser until task creation is
submitted. Removing a selected file therefore does not leave an object in
SeaweedFS. Questionnaire tasks pair the `QUESTIONNAIRE` content and response
types, and may include one optional image or video as reference media. Other
media task types can queue multiple input files.

File access routes continue to authorize the user and write access logs, then
redirect to a presigned object URL. Nginx streams S3 requests without buffering,
so media clients can use byte-range requests for seeking and playback.

Deleting a task also deletes its completed resource objects and aborts its
pending multipart uploads. Expired incomplete uploads are aborted by the upload
cleanup worker. Assignment records and their operational metadata remain for
history, while task response payloads and files are removed.

Campaigns require at least one task to publish. Active and finished campaigns
and their tasks cannot be edited or deleted. Pausing immediately stops new
reservations, then waits for existing assignments to close before refunding
unused budget; resuming locks funds for the remaining required assignments.
Tasks and campaigns can be edited or deleted while draft or paused. Apply
schema changes with `alembic upgrade head`; Docker Compose runs migrations
before starting the backend.

## Media annotations

Tasks with the `ANNOTATION` answer type require image, audio, or video media and
1-100 unique labels in `data_json.annotation_labels`. Image annotations are
normalized rectangles; audio and video annotations can label time ranges. Video
also supports manually placed rectangle keyframes with `hold` or `linear`
interpolation—there is no automatic object tracking.

The browser submits the versioned document under
`TaskAssignment.result_data_json.annotation`. Each item references the existing
task resource by ID; media bytes remain in SeaweedFS and are not duplicated in
the answer. Auditors review the submitted result using the same media and
annotation view as the worker.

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
      "end_seconds": 3.5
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
