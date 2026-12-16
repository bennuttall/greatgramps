#!/bin/sh
set -e

# Link the mounted databases to where Gramps looks for them, so "grgr config" can list them
if [ -n "$GRAMPSDB" ]; then
    ln -sfn "$GRAMPSDB" "$GRAMPSHOME/gramps/grampsdb"
fi

exec grgr "$@"
