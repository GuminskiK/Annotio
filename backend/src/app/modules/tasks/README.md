# Task file storage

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
The default per-file limit is 5 GiB; task resource and response quotas are
configured separately in backend settings.

File access routes continue to authorize the user and write access logs, then
redirect to a presigned object URL. Nginx streams S3 requests without buffering,
so media clients can use byte-range requests for seeking and playback.

Apply the upload-session and file-size schema migration with
`alembic upgrade head`; Docker Compose runs migrations before starting the
backend.
