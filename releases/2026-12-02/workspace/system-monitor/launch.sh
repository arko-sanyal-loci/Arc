#!/bin/sh
set -eu
umask 077
cd /home/arko-sanyal/Downloads/arc/system-monitor
exec /usr/bin/python3 -B monitor.py
