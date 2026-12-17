# Тест по правилам IPSC (веб-версия)

Веб-тренажёр, собранный из двух Windows-тестов MyTestXPro (БФПС, «Учебный тест по правилам IPSC. Пистолет. Версия 1.2019»).
Оба exe содержат один и тот же банк из 309 вопросов в 12 темах. Различаются только настройки:

| Страница | Откуда | Вопросов | Время | Зачёт |
|---|---|---|---|---|
| `/` (для всех) | `test_uchebny.2019.exe` | 60, квоты по темам | без лимита | 80% |
| экзамен (только локально) | `test_exam1.2019.exe` | 30, квоты по темам | 20 мин | 80% |

Публичная копия без экзаменационной страницы — на GitHub Pages: https://andr81.github.io/ipsc-test/ (репозиторий https://github.com/andr81/ipsc-test, локально `pages/`, свой git).
На главной есть ссылка на шпаргалку `cheatsheet.html`, она собирается из `web/cheatsheet.md` (копия заметки `second-brain/IPSC/Rules/20261210-rules-test-prep-cheatsheet.md` без внутренних ссылок).
Карта «вопрос → пункт правил IPSC 2019» по всем 309 вопросам — `docs/rules-map/`.

Экзамен никуда не публикуется: Андрей просил его не выкладывать. Путь к экзаменационной странице лежит в `.exam-path` (в git не попадает).

## Сборка

```sh
python3 -I extract/build.py --train <test_uchebny.2019.exe> --exam <test_exam1.2019.exe> \
  --exam-path "$(cat .exam-path)" --out site
```

Цепочка: exe → ресурс `RCData/TEST` (XOR с обратной связью, ключ подбирается по сигнатуре `MyTestX`) → `.mtx` →
внутренний XOR (a=0xD0, b=0x1D) + zlib → Delphi-поток → `parse_mtx.py` (схема записей, разобрал Codex) →
`rvf2html.py` (тексты TRichView в HTML, поля пропусков из `TEdit.Text`) → `site/`.

- `web/index.html` — приложение (один файл, без библиотек): тест, учебный режим с ответом после каждого вопроса, темы, работа над ошибками. Прогресс в localStorage.
- `extract/` — разбор формата и сборка.
- `Dockerfile` + `Caddyfile` — статика на Caddy, если снова понадобится свой сервер.

## Деплой

Сервер на Railway удалён 17.12.2026. Экзамен запускается локально:

```sh
python3 -I extract/build.py --train <test_uchebny.2019.exe> --exam <test_exam1.2019.exe> \
  --exam-path "$(cat .exam-path)" --out site
python3 -m http.server -d site 8000   # http://localhost:8000/<exam-path>/
```

GitHub Pages (только учебный банк, без `--exam`; коммиты от `andr81` с адресом noreply):

```sh
python3 -I extract/build.py --train <test_uchebny.2019.exe> --out /tmp/pages-build
rsync -a --delete --exclude .git --exclude README.md --exclude .nojekyll /tmp/pages-build/ pages/
git -C pages add -A && git -C pages commit -m "..." && git -C pages push
```
