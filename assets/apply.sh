#!/bin/sh
# Idempotent activation hook for the Russian localization package.
# Installed to /data/localization/apply.sh and run from cron every minute, so
# the bind mounts survive reboots (the root filesystem is read-only squashfs).
BASE=/data/localization
MARK=/tmp/localization.applied

if [ -f "$MARK" ]; then
  mount | grep -q ' /usr/lib/lua/luci/view ' && mount | grep -q ' /usr/lib/lua/luci/i18n ' && exit 0
fi

[ -d "$BASE/i18n" ] || exit 0

if ! mount | grep -q ' /usr/lib/lua/luci/i18n '; then
  mount --bind "$BASE/i18n" /usr/lib/lua/luci/i18n
fi
if [ -d "$BASE/view" ] && ! mount | grep -q ' /usr/lib/lua/luci/view '; then
  mount --bind "$BASE/view" /usr/lib/lua/luci/view
fi

if mount | grep -q ' /usr/lib/lua/luci/view ' && mount | grep -q ' /usr/lib/lua/luci/i18n '; then
  touch "$MARK"
fi

CHANGED=0
[ "$(uci -q get luci.main.lang)" = "ru" ] || { uci set luci.main.lang=ru; CHANGED=1; }
[ "$(uci -q get luci.languages.ru)" = "Русский" ] || { uci set luci.languages.ru='Русский'; CHANGED=1; }
[ "$CHANGED" = "1" ] && uci commit luci

exit 0
