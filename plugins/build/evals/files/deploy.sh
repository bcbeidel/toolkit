#!/usr/bin/env bash
# Deploy the current build to a server.
# Usage: deploy.sh <host>
set -e

HOST=$1
APP_DIR=/srv/app

tar -czf build.tgz dist
scp build.tgz "$HOST:/tmp/"
ssh "$HOST" "rm -rf $APP_DIR/* && tar -xzf /tmp/build.tgz -C $APP_DIR && systemctl restart app"
echo "Deployed to $HOST"
