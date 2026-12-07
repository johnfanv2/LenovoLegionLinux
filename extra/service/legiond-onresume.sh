#!/bin/sh
# Works as both an elogind/systemd-sleep hook (/lib/elogind/system-sleep/)
# where $1 is "pre"/"post", and a Void Linux zzz resume hook
# (/etc/zzz.d/resume/) where no arguments are passed.
case "${1:-post}" in
post)
	/usr/bin/legiond-ctl fanset 3
	;;
esac
