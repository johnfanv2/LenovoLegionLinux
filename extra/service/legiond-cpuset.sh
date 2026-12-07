#!/bin/sh
trap 'exit 0' INT TERM
while true; do
	/usr/bin/legiond-ctl cpuset
	sleep 30 &
	wait $!
done
