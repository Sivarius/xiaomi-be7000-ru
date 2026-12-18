# Русская локализация веб-панели Xiaomi BE7000 (MiWiFi 1.1.38)

Неофициальная русификация **стокового веб-интерфейса** роутера Xiaomi BE7000
(он же Xiaomi Router 7000; прошивка MiWiFi `1.1.38`, LuCI на порту 80,
работает и на стоке, и на Enodia).

Установка — один запуск `install.bat` на Windows: скрипт спрашивает адрес
роутера и пароль root (SSH), сам скачивает шаблоны с **вашего** роутера,
переводит их и кладёт готовую локализацию на роутер. Переживает перезагрузку.

> Проект не связан с Xiaomi. Шаблоны веб-интерфейса Xiaomi в репозитории не
> распространяются — установщик берёт их с вашего собственного устройства.

## Что переводится

- **Каталог LuCI `.lmo`** — 1659 записей (из 1718 строк прошивки; технические
  термины вроде `WAN1`, `WPA3`, `DNS`, `IPTV` оставлены как есть).
- **Жёстко зашитые строки в шаблонах** — 191 фраза / 464 замены в 45 файлах
  (меню, подписи кнопок, подсказки, JS-строки, статусы, диалоги).
- **Вёрстка под русский** — верхнее меню (`Состояние · Хранилище · Настройки ·
  Расширенные`) не наезжает на правый блок, поправлены пробелы после двоеточий.
- Опционально (вопрос `y/N` при установке): подпись расположения роутера
  `家` → `Дом` (отображается на главной как `Имя (Дом)`).

Что сознательно **не** переводится:

- Юридические страницы `agreement*.htm` / `privacy*.htm`.
- Мобильный SPA `/www/static/js/*` (`/main.html`) — он отдаётся телефонам,
  на ПК используется классический LuCI.

## Требования

- Роутер **Xiaomi BE7000** с прошивкой MiWiFi `1.1.38` (stock или Enodia) и
  **включённым SSH** (root). На стоковой прошивке SSH обычно открывают
  [xmir-patcher](https://github.com/openwrt-xiaomi/xmir-patcher) или аналогичным
  способом.
- Windows 10/11, доступ к роутеру по SSH (порт 22) и HTTP (порт 80).
- Python 3 и интернет для первого запуска (установщик сам создаёт venv и
  ставит `paramiko==2.12.0`; при отсутствии Python попробует установить его
  через `winget`).
- На других моделях/версиях прошивки установка формально пройдёт, но применится
  только совпадающий текст (перевод рассчитан на 1.1.38).

## Установка

1. Скачайте репозиторий (`Code → Download ZIP`) или
   `git clone https://github.com/Sivarius/xiaomi-be7000-ru.git`.
2. Распакуйте и запустите **`install.bat`**.
3. Введите:
   - адрес роутера (Enter = `192.168.0.1`),
   - пароль `root` по SSH (ввод отображается в консоли; пароль нигде не
     сохраняется и передаётся только по SSH),
   - `y`, если хотите заодно заменить подпись `家` на `Дом`.
4. Дождитесь `ГОТОВО` и обновите веб-панель: `Ctrl+F5`.

Неинтерактивный запуск (для скриптов):

```bat
set BE7000_NO_PAUSE=1
install.bat 192.168.0.1 ПАРОЛЬ y
```

Откат — **`uninstall.bat`** (снимает монтирования, удаляет `/data/localization`,
возвращает `luci.main.lang=zh_cn`, удаляет cron-строку, возвращает `家`, если
установщик её менял). Бэкап исходного `/etc/config/luci` остаётся в
`/etc/config/luci.bak-xiaomi-ru`.

## Как это устроено

Корень роутера — squashfs только для чтения, поэтому локализация ставится
зеркалом в `/data`:

```
/data/localization/
  view/      ← копия /usr/lib/lua/luci/view с пропатченными шаблонами
  i18n/      ← штатные zh-*.lmo + наш base.ru.lmo
  apply.sh   ← идемпотентный активатор
  state.env  ← служебная информация (менялась ли подпись расположения)
```

`apply.sh` делает `mount --bind /data/localization/{view,i18n}` на
`/usr/lib/lua/luci/{view,i18n}` и выставляет `uci luci.main.lang=ru`,
`luci.languages.ru=Русский`. В `/etc/crontabs/root` добавляется строка
`* * * * * /data/localization/apply.sh`, поэтому после перезагрузки роутера
перевод включается автоматически в течение первой минуты (сразу после старта
пару секунд может быть китайский — подождите и обновите страницу).

Установщик не хранит шаблоны Xiaomi в репозитории: он выгружает `view/` и
`i18n/` с вашего роутера, локально применяет `data/hard_translations.json`
(только вне Lua-блоков `<% ... %>`), собирает `base.ru.lmo` из
`data/ru_translations.json` (свой генератор `installer/lmogen.py`) и загружает
готовый tar-пакет обратно. Проверка: после установки скрипт читает
`http://<ip>/cgi-bin/luci/web` и убеждается, что страница входа отвечает
по-русски.

Структура репозитория:

```
install.bat / uninstall.bat     — установка и откат (Windows)
installer/install.py            — основной сценарий (SSH, загрузка, активация)
installer/lmogen.py             — сборка .lmo (SuperFastHash + формат LuCI)
installer/patch_hard.py         — замена жёстко зашитых строк в шаблонах
installer/requirements.txt      — paramiko==2.12.0
assets/apply.sh                 — активатор на роутере
data/ru_translations.json       — перевод msgid (gettext-каталог LuCI)
data/hard_translations.json     — словарь жёстко зашитых строк
```

## Ограничения и предостережения

- После обновления прошивки роутера (смена `view/` в squashfs) переустановите
  локализацию — в `/data` останется копия от старой версии.
- При нехватке места в `/data` (нужно ~2 МБ + запас) установщик откажется
  ставить и подскажет освободить место.
- Хост-ключ SSH не проверяется (у dropbear Xiaomi он самоподписанный).
- Пароль в интерактивном режиме вводится видимым — не запускайте установку
  перед чужими глазами; в скриптах используйте `install.bat <ip> <пароль>`
  или `--password-env`.

## Источники и благодарности

- [4pda: Xiaomi Router 7000/BE7000 — обсуждение](https://4pda.to/forum/index.php?showtopic=1070166) —
  разбор железа и прошивок, на основе которого проверялась локализация.
- [openwrt-xiaomi/xmir-patcher](https://github.com/openwrt-xiaomi/xmir-patcher) —
  идея и механизм перевода LuCI через `.lmo`/PO (`po2lmo`); его русский словарь
  для прошивки 1.1.38 устарел (совпадало 9 msgid из 1718), поэтому каталог
  переводов собран заново.
- [Axel173/enodia](https://github.com/Axel173/enodia) — прошивка/веб-панель
  Enodia для роутеров Xiaomi; на ней проверялась работа локализации.
- [openwrt/luci](https://github.com/openwrt/luci) — движок LuCI и формат
  `.lmo`/`i18n`.
- [Paul Hsieh, SuperFastHash](http://www.azillionmonkeys.com/qed/hash.html) —
  алгоритм хеширования ключей msgid, используемый LuCI.

## English (short)

Unofficial Russian localization for the stock Xiaomi BE7000 (MiWiFi 1.1.38)
LuCI web UI. Run `install.bat` on Windows, enter the router IP (default
`192.168.0.1`) and root SSH password. The installer pulls templates from your
own router, applies the translations, uploads a read-only-safe override to
`/data/localization` and re-activates it after reboots via cron.
`uninstall.bat` reverts everything. The repo contains only translation data
and scripts — no Xiaomi templates.

## Лицензия

MIT — см. [LICENSE](LICENSE). Переводы и скрипты — собственная работа автора;
права на оригинальный веб-интерфейс Xiaomi принадлежат Xiaomi Inc.
