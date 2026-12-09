#!/bin/sh
# Every night at about 02:30 server time: the whole database (every workspace's schema) and the uploaded files,
# into /backups (./backups on the server); older than KEEP_DAYS are removed. Copy ./backups off the server too
# (an S3 bucket, Azure Blob storage, or a snapshot of the disk): a backup on the same disk does not survive the disk.
set -eu
KEEP_DAYS="${KEEP_DAYS:-14}"
once() {
  day=$(date +%F)
  pg_dump -h postgres -U vajra -d vajra -Fc -f "/backups/vajra-$day.dump.part" && mv "/backups/vajra-$day.dump.part" "/backups/vajra-$day.dump"
  tar -C /data -czf "/backups/files-$day.tar.gz.part" . && mv "/backups/files-$day.tar.gz.part" "/backups/files-$day.tar.gz"
  find /backups -name 'vajra-*.dump' -mtime +"$KEEP_DAYS" -delete
  find /backups -name 'files-*.tar.gz' -mtime +"$KEEP_DAYS" -delete
  echo "backup $day done: $(du -sh /backups | cut -f1) kept"
}
if [ "${1:-}" = "now" ]; then once; exit 0; fi
while true; do
  now=$(date +%s); next=$(date -d "$(date +%F) 02:30" +%s 2>/dev/null || echo $((now + 86400)))
  [ "$next" -le "$now" ] && next=$((next + 86400))
  sleep $((next - now))
  once || echo "backup failed: it is tried again tomorrow"
done
