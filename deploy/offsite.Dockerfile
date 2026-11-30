# Off-site copies of the backups (Phase 13, gap P13): rclone (S3-compatible storage, client-side
# encryption) plus the PostgreSQL client to record each result. deploy/offsite.sh is mounted.
FROM rclone/rclone:1.76.0
RUN apk add --no-cache postgresql16-client
