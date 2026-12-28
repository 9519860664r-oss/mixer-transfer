# Mixer Transfer

Переносит микшер FL Studio из одного проекта в другой вместе со всеми посылами. Сама FL умеет сохранять только один канал, и посылы при этом теряются.

*Moves FL Studio mixer tracks between projects with all their sends. [English below](#english).*

![Окно Mixer Transfer](docs/window.png)

## Скачать

[**Mixer Transfer для Windows**](https://github.com/9519860664r-oss/mixer-transfer/releases/latest): один файл, установка не нужна.

Программа не подписана, поэтому при первом запуске Windows может показать предупреждение. Нажми «Подробнее» → «Выполнить в любом случае».

## Как пользоваться

1. Перетащи в окно проект, из которого берёшь микшер: `.flp` или `.zip`. Лишние каналы сними галочкой.
2. Выбери внизу, куда вставить. Если этот проект открыт в FL, сначала сохрани его.
3. Нажми «Вставить», потом «Открыть в FL».

Новые каналы встают после последнего занятого, посылы ведут на их новые номера. Старые каналы не меняются. Исходные проекты тоже: результат сохраняется рядом новым файлом.

Набор каналов можно сохранить как пресет. Пресеты лежат в `Документы/Mixer Transfer`.

## Что переносится

- плагины с настройками
- громкость, панорама, эквалайзер, имена и цвета
- посылы с уровнями и сайдчейны
- мастер, если нужно

## Ограничения

- Автоматизация не переносится: ни клипы, ни привязки ручек.
- Звуки на новые каналы нужно направить самому.
- В проектах из FL 24 и старше только 127 каналов.
- Сайдчейн внутри Patcher и родных плагинов FL может сбиться, если перенести не все каналы, которые в него шлют. Программа назовёт такие каналы.

Чтение проверено на проектах FL Studio 20–26, перенос на проектах FL 24–26. Windows 11.

## Сборка

Нужны Windows и Python 3.11.

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
.venv\Scripts\pyinstaller --noconfirm "Mixer Transfer.spec"
```

Третья команда запускает программу, четвёртая собирает `dist/Mixer Transfer.exe`.

- `flmix.py`: чтение и сборка `.flp`, пресеты, вставка
- `flpfile.py`: проекты в `.zip`, сэмплы в архиве остаются как были
- `app.py`, `ui/index.html`: окно
- `tests/roundtrip.py ПАПКА…`: каждый проект собирается обратно байт в байт
- `tests/transfer.py A.flp B.flp…`: переносы между проектами, свои каналы не меняются
- `tests/zips.py ОТКУДА КУДА…`: перенос из архива и в архив
- `tests/compare.py НАШ.flp ПЕРЕСОХРАНЁННЫЙ.flp`: сверка с тем, что сохранила сама FL

## Лицензия

Код открыт: пользуйся, изучай, меняй и делись бесплатно. **Продавать программу и убирать имя разработчика нельзя.** Музыку, сделанную с её помощью, можно продавать без ограничений. Полный текст: [LICENSE.md](LICENSE.md). Лицензии библиотек внутри `.exe`: [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).

Разработчик: **Goth Angel (Mikhail Mikhalchenko)** · [Telegram](https://t.me/GothAngelsss) · [GitHub](https://github.com/9519860664r-oss)

---

## English

FL Studio can save a single mixer track, but its sends are lost. Mixer Transfer copies whole groups of tracks from one project to another: plugins with their settings, levels, EQ, names, colors, sends with their amounts, and sidechains.

[**Download for Windows**](https://github.com/9519860664r-oss/mixer-transfer/releases/latest): a single file, no installation. It isn't code-signed, so Windows may warn you on first start: click «More info» → «Run anyway».

1. Drop the source project (`.flp` or `.zip`) into the window and untick the tracks you don't need.
2. Pick the target project at the bottom. Save it in FL first if it is open.
3. Click «Вставить» (Insert), then «Открыть в FL» (Open in FL).

New tracks go after the last used one, and sends point to their new numbers. Existing tracks stay as they are, and both original projects are left untouched: the result is a new file next to the target. Automation is not transferred. The interface is in Russian. Windows only.

The source is available to use, study, modify and share for free. **Selling the program or removing the developer's credit is not allowed.** Music made with it is yours to sell. See [LICENSE.md](LICENSE.md).

FL Studio is a trademark of Image-Line. This project is not affiliated with Image-Line.
