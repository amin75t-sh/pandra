# Minimal image whose only job is to POST the daily-challenge generation
# endpoint once a day. No crond: run.sh IS the container's process, so the
# auth token stays a plain env var instead of needing to be templated into a
# crontab file.
FROM alpine:3.20
RUN apk add --no-cache curl
COPY run.sh winback.sh /
RUN chmod +x /run.sh /winback.sh
ENTRYPOINT ["/run.sh"]
