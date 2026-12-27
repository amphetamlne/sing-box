#!/bin/bash

if [[ ${1:-} == h2mux ]]; then
    shift
    exec python3 /etc/sing-box/sh/src/h2mux.py "$@"
fi
args=$@
is_sh_ver=v1.20

. /etc/sing-box/sh/src/init.sh