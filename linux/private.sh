#!/bin/bash
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin
unset PYTHONPATH PYTHONHOME
cd "$HOME/.local/share/oliseyenum-cloud"
url=http://127.0.0.3:9101
running(){
  [[ -s run/pid ]] && [[ $(<run/pid) =~ ^[1-9][0-9]*$ ]] && [[ -r /proc/$(<run/pid)/cmdline ]] &&
    grep -zFxq 'app/local.py' "/proc/$(<run/pid)/cmdline" &&
    [[ $(readlink "/proc/$(<run/pid)/cwd") == "$PWD" ]]
}
ready(){
  [[ -f run/server.lock ]] && ! flock -n run/server.lock true && curl --noproxy '*' --max-time 2 -fs "$url/api/v1/setup" | grep -q '"local":true'
}
case ${1:-open} in
 stop)
  if running;then kill -TERM "$(<run/pid)";fi
  exit;;
 reset|code) exec venv/bin/python app/local.py "$1";;
 login)
  if ready;then exit 0;fi
  exec venv/bin/python app/local.py serve >>run/server.log 2>&1;;
 open|start) ;;
 *) exit 2;;
esac
if ! ready && ! running;then
  nohup setsid venv/bin/python app/local.py serve >run/server.log 2>&1 </dev/null &
fi
for _ in {1..100};do
 if ready;then break;fi
 sleep .15
done
if ! ready;then
 echo "Console unavailable. Check $PWD/run/server.log"
 exit 1
fi
echo "OLISEYENUM CLOUD Alpha · $url"
if [[ ${1:-open} == open ]];then
 launch_url=$(venv/bin/python app/local.py launch-url)
 xdg-open "$launch_url" >/dev/null 2>&1 || echo "Open Oliseyenum Cloud from the application menu."
 unset launch_url
fi
