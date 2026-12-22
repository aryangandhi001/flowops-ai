# Off-site copies of the backups (Phase 13, gap P13): rclone (S3-compatible storage, client-side
# encryption) plus the PostgreSQL client to record each result. deploy/offsite.sh is mounted.
# CI runs its S3 stand-in from this same rclone image: it reads the FROM line below.
FROM rclone/rclone:1.76.1
# Unversioned on purpose: each Alpine release packages only the newest PostgreSQL majors, and psql
# works with older servers. It only records results here; dumps and restores use the pg16 image.
RUN apk add --no-cache postgresql-client
