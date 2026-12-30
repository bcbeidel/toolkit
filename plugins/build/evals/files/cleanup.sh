#!/bin/bash
# Remove build output and old logs.

BUILD_DIR=$1

cd $BUILD_DIR
rm -rf dist tmp

find logs -name "*.log" -mtime +30 -delete
echo "Cleanup done"
