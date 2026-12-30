#!/bin/bash
HOST=$1
for dir in docs images data
do
  rsync -az --delete $dir/ $HOST:/srv/files/$dir
  if [ $? != 0 ]; then
    echo "sync failed"
  fi
done
ssh $HOST "chmod -R 755 /srv/files"
echo done
