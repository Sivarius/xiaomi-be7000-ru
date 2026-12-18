#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Xiaomi BE7000 (MiWiFi stock LuCI) Russian localization installer.

The stock web UI lives on a read-only squashfs root, so the localization is
installed as an override tree in /data/localization that is bind-mounted over
/usr/lib/lua/luci/{view,i18n} by apply.sh (re-armed after every boot by cron).

Templates are never bundled in this repository: the installer downloads the
templates from YOUR router, translates the hardcoded Chinese strings locally
with data/hard_translations.json, builds base.ru.lmo from
data/ru_translations.json and uploads the result back.
"""

import argparse
import base64
import io
import json
import os
import re
import shutil
import sys
import tarfile
import tempfile
import urllib.request
import warnings

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import lmogen  # noqa: E402
import patch_hard  # noqa: E402

VIEW_REMOTE = "/usr/lib/lua/luci/view"
I18N_REMOTE = "/usr/lib/lua/luci/i18n"
DATA_REMOTE = "/data/localization"
CRON_LINE = "* * * * * /data/localization/apply.sh >/dev/null 2>&1"
TARGET_ROM = "1.1.38"
MIN_FREE_MARGIN_KB = 2048
VERSION = "1.0.0"


def out(msg=""):
    print(msg, flush=True)


def warn(msg):
    print("! " + msg, flush=True)


def die(msg, code=2):
    print("ОШИБКА: " + msg, file=sys.stderr, flush=True)
    raise SystemExit(code)


# --------------------------------------------------------------------------
# SSH transport
# --------------------------------------------------------------------------

def connect(ip, port, password, timeout=20):
    warnings.filterwarnings("ignore")
    try:
        import paramiko
        import paramiko.transport as pt
    except Exception:
        die("Не установлен Python-модуль paramiko. Запускайте install.bat (он сам создаёт окружение).")
    # Xiaomi's dropbear only offers legacy key exchange methods.
    pt.Transport._preferred_kex = (
        "curve25519-sha256",
        "curve25519-sha256@libssh.org",
        "diffie-hellman-group14-sha1",
        "diffie-hellman-group-exchange-sha256",
        "diffie-hellman-group14-sha256",
    )
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            ip, port=port, username="root", password=password,
            timeout=timeout, banner_timeout=30, auth_timeout=30,
            look_for_keys=False, allow_agent=False,
        )
    except paramiko.AuthenticationException:
        die(f"Неверный пароль SSH (пользователь root, {ip}:{port}).")
    except Exception as exc:
        die(
            f"Не удалось подключиться к роутеру {ip}:{port} по SSH: {exc}\n"
            "  Проверьте IP, что SSH включён на роутере, и что адрес роутера доступен с этого ПК."
        )
    return client


def run(client, cmd, stdin_data=None, timeout=300):
    """Execute a command over SSH, optionally piping bytes to its stdin."""
    si, so, se = client.exec_command(cmd, timeout=timeout)
    if stdin_data is not None:
        if isinstance(stdin_data, str):
            stdin_data = stdin_data.encode("utf-8")
        si.write(stdin_data)
        si.flush()
        si.channel.shutdown_write()
    out_b = so.read()
    err_b = se.read()
    rc = so.channel.recv_exit_status()
    return rc, out_b.decode("utf-8", "replace"), err_b.decode("utf-8", "replace")


# --------------------------------------------------------------------------
# Router inspection
# --------------------------------------------------------------------------

def get_info(client):
    cmd = (
        f"test -d {VIEW_REMOTE}/web && test -d {I18N_REMOTE} && echo YES || echo NO\n"
        "echo ---VER\n"
        "for f in /usr/share/xiaoqiang/xiaoqiang_version /etc/xiaoqiang_version; do [ -f \"$f\" ] && cat \"$f\"; done 2>/dev/null || true\n"
        "echo ---LANG\n"
        "uci -q get luci.main.lang 2>/dev/null || true\n"
        "uci -q get xiaoqiang.common.ROUTER_LOCALE 2>/dev/null || true\n"
        "echo ---MNT\n"
        "mount | grep -E ' /usr/lib/lua/luci/(view|i18n) ' || true\n"
        "echo ---DATA\n"
        "df -k /data 2>/dev/null | awk 'NR>1 {print $4; exit}'\n"
        "echo ---CRON\n"
        "grep -c '/data/localization/apply.sh' /etc/crontabs/root 2>/dev/null || true\n"
        "echo ---STATE\n"
        f"cat {DATA_REMOTE}/state.env 2>/dev/null || true\n"
    )
    rc, o, e = run(client, cmd)
    sections = {}
    cur = "_head"
    for line in o.splitlines():
        if line.startswith("---"):
            cur = line[3:].strip()
            sections[cur] = []
        else:
            sections.setdefault(cur, []).append(line)
    ver = {}
    for m in re.finditer(r"option\s+(\w+)\s+'([^']*)'", "\n".join(sections.get("VER", []))):
        ver[m.group(1)] = m.group(2)
    lang = [x.strip() for x in sections.get("LANG", [])]
    cron_count = 0
    for x in sections.get("CRON", []):
        if x.strip().isdigit():
            cron_count = int(x.strip())
            break
    data_free = None
    for x in sections.get("DATA", []):
        if x.strip().isdigit():
            data_free = int(x.strip())
            break
    return {
        "has_luci": "YES" if "YES" in sections.get("_head", []) else "NO",
        "version": ver,
        "lang": lang[0] if len(lang) > 0 else "",
        "locale": lang[1] if len(lang) > 1 else "",
        "mounts": sections.get("MNT", []),
        "data_free_kb": data_free,
        "cron_count": cron_count,
        "state": "\n".join(sections.get("STATE", [])).strip(),
    }


# --------------------------------------------------------------------------
# Install
# --------------------------------------------------------------------------

def _extract_tar(tf, path):
    try:
        tf.extractall(path, filter="data")
    except TypeError:
        tf.extractall(path)


def build_payload(tmp):
    """Download nothing here (caller passes tmp with stock tree); returns payload dir."""
    src_view = os.path.join(tmp, "usr", "lib", "lua", "luci", "view")
    src_i18n = os.path.join(tmp, "usr", "lib", "lua", "luci", "i18n")
    if not os.path.isdir(src_view) or not os.path.isdir(src_i18n):
        die("Скачанный с роутера архив не содержит /usr/lib/lua/luci/{view,i18n}.")
    payload = os.path.join(tmp, "payload")
    os.makedirs(payload, exist_ok=True)

    hard_map = patch_hard.load_hard_map(os.path.join(ROOT, "data", "hard_translations.json"))
    stats = patch_hard.patch_view(src_view, os.path.join(payload, "view"), hard_map)
    out(f"Шаблоны: изменено файлов {stats['changed_files']}, замен {stats['replacements']}")
    if stats["leftover"]:
        n = sum(x[0] for x in stats["leftover"])
        warn(f"Осталось видимых иероглифов вне перевода: {n} (файлов {len(stats['leftover'])})")
        for cnt, rel in stats["leftover"][:5]:
            warn(f"    {cnt:4d}  {rel}")

    with open(os.path.join(ROOT, "data", "ru_translations.json"), encoding="utf-8") as fh:
        translations = json.load(fh)
    lmo_bytes = lmogen.build_from_dict(translations)
    entries = len(lmogen.read_lmo(lmo_bytes))
    i18n_out = os.path.join(payload, "i18n")
    os.makedirs(i18n_out, exist_ok=True)
    copied = 0
    for f in sorted(os.listdir(src_i18n)):
        if f.endswith(".lmo"):
            shutil.copy2(os.path.join(src_i18n, f), os.path.join(i18n_out, f))
            copied += 1
    with open(os.path.join(i18n_out, "base.ru.lmo"), "wb") as fh:
        fh.write(lmo_bytes)
    out(f"Словарь: base.ru.lmo — {entries} записей, {len(lmo_bytes)} байт (языковых файлов с роутера: {copied})")

    apply_src = os.path.join(ROOT, "assets", "apply.sh")
    shutil.copyfile(apply_src, os.path.join(payload, "apply.sh"))
    os.chmod(os.path.join(payload, "apply.sh"), 0o755)
    return payload, stats


def http_login_page(ip):
    try:
        req = urllib.request.Request(
            f"http://{ip}/cgi-bin/luci/web",
            headers={"User-Agent": f"xiaomi-be7000-ru-installer/{VERSION}"},
        )
        return urllib.request.urlopen(req, timeout=15).read().decode("utf-8", "replace")
    except Exception:
        return None


def cmd_install(client, args, info):
    if info["has_luci"] != "YES":
        die(
            "На роутере не найдена стоковая веб-панель Xiaomi LuCI "
            f"({VIEW_REMOTE}, {I18N_REMOTE}). Установка невозможна."
        )
    rom = info["version"].get("ROM", "?")
    hw = info["version"].get("HARDWARE", "?")
    out(f"Роутер: прошивка MiWiFi {rom} ({hw})")
    if rom != TARGET_ROM:
        warn(
            f"Перевод подготовлен для прошивки {TARGET_ROM}; на версии {rom} "
            "применится только совпадающий текст (частичная локализация)."
        )

    # Pull the *stock* templates: if an old localization is mounted, unmount it.
    run(client, f"umount {VIEW_REMOTE} 2>/dev/null || true; umount {I18N_REMOTE} 2>/dev/null || true; true")
    out("Скачиваю шаблоны и языковые файлы с роутера...")
    rc, o, e = run(
        client,
        f"tar -czf - -C / {VIEW_REMOTE.lstrip('/')} {I18N_REMOTE.lstrip('/')} | base64",
        timeout=300,
    )
    if rc != 0 or not o.strip():
        run(client, f"sh {DATA_REMOTE}/apply.sh 2>/dev/null || true")
        die(f"Не удалось выгрузить шаблоны с роутера: {e.strip()[:200]}")
    stock_gz = base64.b64decode("".join(o.split()))

    tmp = tempfile.mkdtemp(prefix="xiaomi-be7000-ru-")
    try:
        with tarfile.open(fileobj=io.BytesIO(stock_gz), mode="r:gz") as tf:
            _extract_tar(tf, tmp)
        payload, stats = build_payload(tmp)

        total = 0
        files = 0
        for dp, dn, fn in os.walk(payload):
            for f in fn:
                total += os.path.getsize(os.path.join(dp, f))
                files += 1
        out(f"Пакет: {files} файлов, {total / 1048576:.2f} МБ")

        free_kb = info.get("data_free_kb")
        need_kb = total // 1024 + MIN_FREE_MARGIN_KB
        if free_kb is not None and free_kb < need_kb:
            run(client, f"sh {DATA_REMOTE}/apply.sh 2>/dev/null || true")
            die(
                f"Недостаточно места в /data: свободно {free_kb} КБ, нужно около {need_kb} КБ. "
                "Освободите место на роутере и повторите установку."
            )

        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=9) as tf:
            for name in ("view", "i18n", "apply.sh"):
                tf.add(os.path.join(payload, name), arcname=name)
        gz = buf.getvalue()

        out("Загружаю пакет на роутер...")
        rc, o, e = run(client, "cat > /tmp/xiaomi-be7000-ru.tar.gz", stdin_data=gz, timeout=300)
        if rc != 0:
            run(client, f"sh {DATA_REMOTE}/apply.sh 2>/dev/null || true")
            die(f"Не удалось загрузить пакет на роутер: {e.strip()[:200]}")
        rc, o, e = run(client, "wc -c < /tmp/xiaomi-be7000-ru.tar.gz")
        if o.strip() != str(len(gz)):
            run(client, f"sh {DATA_REMOTE}/apply.sh 2>/dev/null || true")
            die(f"Размер загруженного пакета не совпал ({o.strip()} != {len(gz)}).")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    prev_locale_changed = "LOCALE_CHANGED=1" in (info.get("state") or "")
    out("Распаковываю и активирую...")
    deploy = f"""set -e
DATA={DATA_REMOTE}
umount {VIEW_REMOTE} 2>/dev/null || true
umount {I18N_REMOTE} 2>/dev/null || true
rm -f /tmp/localization.applied
rm -rf "$DATA"
mkdir -p "$DATA"
tar -xzf /tmp/xiaomi-be7000-ru.tar.gz -C "$DATA"
rm -f /tmp/xiaomi-be7000-ru.tar.gz
chmod 755 "$DATA/apply.sh"
[ -f /etc/config/luci.bak-xiaomi-ru ] || cp /etc/config/luci /etc/config/luci.bak-xiaomi-ru
sh "$DATA/apply.sh" || true
mount | grep -q ' {VIEW_REMOTE} ' || exit 11
mount | grep -q ' {I18N_REMOTE} ' || exit 12
grep -q '/data/localization/apply.sh' /etc/crontabs/root 2>/dev/null || echo '{CRON_LINE}' >> /etc/crontabs/root
(/etc/init.d/cron restart >/dev/null 2>&1 || /etc/init.d/crond restart >/dev/null 2>&1 || true)
echo DEPLOY_OK
"""
    rc, o, e = run(client, deploy, timeout=300)
    if rc != 0 or "DEPLOY_OK" not in o:
        die(f"Не удалось активировать локализацию (код {rc}): {e.strip()[-300:]}")

    # Optional: translate the router location label (家 -> Дом).
    manage_locale = bool(prev_locale_changed)
    if args.locale:
        rc, cur, _ = run(client, "uci -q get xiaoqiang.common.ROUTER_LOCALE")
        cur = cur.strip()
        if cur == "家":
            run(client, "uci set xiaoqiang.common.ROUTER_LOCALE='Дом'; uci commit xiaoqiang")
            out("Подпись расположения роутера: 家 → Дом")
            manage_locale = True
        elif cur == "Дом":
            out("Подпись расположения роутера уже «Дом».")
            manage_locale = True
        else:
            warn(f"Подпись расположения роутера сейчас «{cur}» — оставляю без изменений.")
    state_val = 1 if manage_locale else 0
    run(client, f"echo 'LOCALE_CHANGED={state_val}' > {DATA_REMOTE}/state.env")

    rc, o, e = run(client, "uci -q get luci.main.lang; uci -q get luci.languages.ru")
    langs = [x.strip() for x in o.splitlines()]

    ok_lang = langs[:2] == ["ru", "Русский"]
    rc, mnt, _ = run(client, f"mount | grep -c -E ' ({VIEW_REMOTE}|{I18N_REMOTE}) '")
    try:
        mnt_n = int(mnt.strip())
    except ValueError:
        mnt_n = 0

    out("")
    out("Проверка:")
    out("  язык LuCI: " + (", ".join(langs[:2]) if langs[:2] else "(не задан)") + (" — OK" if ok_lang else " — НЕ ПРИМЕНИЛСЯ"))
    out(f"  bind-монтирования: {mnt_n}/2 — {'OK' if mnt_n == 2 else 'ПРОБЛЕМА'}")
    out("  автозагрузка (cron): строка добавлена")
    page = http_login_page(args.ip)
    if page is None:
        warn("Не удалось проверить HTTP-страницу входа (нет доступа к веб-порту с этого ПК?)")
    elif "Маршрутизатор Xiaomi" in page or "Введите пароль" in page:
        out("  страница входа: отвечает по-русски — OK")
    else:
        warn("Страница входа пока без русского текста — обновите её в браузере (Ctrl+F5).")
    if not ok_lang or mnt_n != 2:
        die("Локализация установлена не полностью — смотрите сообщения выше.", code=3)

    out("")
    out("ГОТОВО. Откройте веб-панель роутера и обновите страницу (Ctrl+F5).")
    out("После перезагрузки роутера перевод включится автоматически в течение минуты (cron).")
    out("Откат: uninstall.bat")


# --------------------------------------------------------------------------
# Uninstall
# --------------------------------------------------------------------------

def cmd_uninstall(client, args, info):
    cmd = f"""DATA={DATA_REMOTE}
LC=0
[ -f "$DATA/state.env" ] && grep -q '^LOCALE_CHANGED=1' "$DATA/state.env" && LC=1
rm -f /tmp/localization.applied
umount {VIEW_REMOTE} 2>/dev/null || true
umount {I18N_REMOTE} 2>/dev/null || true
grep -v '/data/localization/apply.sh' /etc/crontabs/root > /tmp/root.cron 2>/dev/null && mv /tmp/root.cron /etc/crontabs/root || true
(/etc/init.d/cron restart >/dev/null 2>&1 || /etc/init.d/crond restart >/dev/null 2>&1 || true)
rm -rf "$DATA"
uci set luci.main.lang='zh_cn'
uci -q delete luci.languages.ru 2>/dev/null || true
uci commit luci
if [ "$LC" = "1" ] && [ "$(uci -q get xiaoqiang.common.ROUTER_LOCALE)" = "Дом" ]; then
  uci set xiaoqiang.common.ROUTER_LOCALE='家'
  uci commit xiaoqiang
  echo LOCALE_RESTORED
fi
if mount | grep -qE ' {VIEW_REMOTE} | {I18N_REMOTE} '; then echo STILL_MOUNTED; else echo UNMOUNTED; fi
"""
    rc, o, e = run(client, cmd, timeout=180)
    restored = "LOCALE_RESTORED" in o
    unmounted = "UNMOUNTED" in o
    out("Удаление русской локализации...")
    out(f"  bind-монтирования сняты: {'да' if unmounted else 'НЕТ (проверьте вручную)'}")
    out(f"  язык LuCI возвращён на китайский: {'да' if unmounted else '?'}")
    if restored:
        out("  подпись расположения роутера возвращена: Дом → 家")
    if not unmounted:
        die(f"Не удалось снять монтирования: {o.strip()[-200:]} {e.strip()[-200:]}")
    page = http_login_page(args.ip)
    if page is not None and ("小米路由器" in page or "密码" in page):
        out("  страница входа: снова на китайском — OK")
    elif page is not None:
        warn("Страница входа не содержит китайского текста — очистите кэш браузера (Ctrl+F5).")
    out("ГОТОВО. Локализация удалена из /data и из cron; бэкап /etc/config/luci.bak-xiaomi-ru оставлен.")


# --------------------------------------------------------------------------
# Check
# --------------------------------------------------------------------------

def cmd_check(args, info):
    out(f"Роутер {args.ip}:")
    out(f"  LuCI view/i18n: {info['has_luci']}")
    out(f"  прошивка: ROM {info['version'].get('ROM', '?')}, HARDWARE {info['version'].get('HARDWARE', '?')}, "
        f"CHANNEL {info['version'].get('CHANNEL', '?')}")
    out(f"  язык LuCI: {info['lang'] or '(не задан)'}")
    out(f"  расположение роутера: {info['locale'] or '(не задано)'}")
    out(f"  bind-монтирования: {len(info['mounts'])}/2")
    for line in info["mounts"]:
        out(f"    {line}")
    out(f"  свободно в /data: {info['data_free_kb']} КБ")
    out(f"  cron-строк локализации: {info['cron_count']}")
    out(f"  state: {info['state'] or '(нет)'}")
    page = http_login_page(args.ip)
    if page is None:
        warn("HTTP-страница входа недоступна с этого ПК")
    elif "Маршрутизатор Xiaomi" in page:
        out("  веб-страница входа: по-русски")
    elif "小米路由器" in page:
        out("  веб-страница входа: на китайском (локализация не активна)")
    else:
        warn("  веб-страница входа: не распознана")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(
        description="Русская локализация стоковой веб-панели Xiaomi BE7000 (MiWiFi 1.1.38).",
    )
    ap.add_argument("--ip", default="192.168.0.1", help="IP роутера (по умолчанию 192.168.0.1)")
    ap.add_argument("--port", type=int, default=22, help="порт SSH (по умолчанию 22)")
    ap.add_argument("--password", default=None, help="пароль root (не рекомендуется: виден в списке процессов)")
    ap.add_argument("--password-env", default=None, help="имя переменной окружения с паролем root")
    ap.add_argument("--locale", action="store_true", help="заменить подпись расположения «家» на «Дом»")
    ap.add_argument("--uninstall", action="store_true", help="удалить локализацию и вернуть китайский")
    ap.add_argument("--check", action="store_true", help="только показать состояние, ничего не менять")
    ap.add_argument("--version", action="version", version=f"xiaomi-be7000-ru {VERSION}")
    args = ap.parse_args()

    password = args.password
    if args.password_env:
        password = os.environ.get(args.password_env)
    if not password:
        import getpass
        password = getpass.getpass("Пароль root (SSH) роутера: ")
    if not password:
        die("Пароль не указан.")
    if not re.match(r"^[A-Za-z0-9_.:-]+$", args.ip):
        die("Некорректный IP-адрес роутера.")

    out(f"xiaomi-be7000-ru {VERSION} — подключение к {args.ip}:{args.port} ...")
    client = connect(args.ip, args.port, password)
    try:
        info = get_info(client)
        if args.check:
            cmd_check(args, info)
        elif args.uninstall:
            cmd_uninstall(client, args, info)
        else:
            cmd_install(client, args, info)
    finally:
        try:
            client.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
