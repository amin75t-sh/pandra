FROM alpine:3.20
RUN apk add --no-cache curl
COPY run.sh winback.sh campaign.sh freecredit.sh /
RUN chmod +x /run.sh /winback.sh /campaign.sh /freecredit.sh
ENTRYPOINT ["/run.sh"]
