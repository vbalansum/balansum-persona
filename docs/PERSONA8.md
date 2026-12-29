# Persona 8 · 29.12.2026
web/persona8/demo-tilda.html — автономный блок черновика Tilda 514831409. Данные во вкладке, платёж имитируется.
GitHub Actions в persona8-yandex тестирует Python и пакует API 7.4.2 и демо. Выкладки нет.
Следующий этап — адаптер к /live-brief для согласий, ответов и аудио. Вопросы совпадают, протоколы различаются. /live-payment и продажи не менять.

## Проверка доступа 29.12.2026
.github/workflows/yc-check.yml → федерация balansum-github → balansum-github-deploy → чтение метаданных balansum-persona-api. [Проверка успешна](https://github.com/vbalansum/balansum-persona/actions/runs/52566226251). Только ветка persona8-yandex. Версии не публиковались. Перед выкладкой проверить привязки шлюзов к $latest.

## Изолированная сборка
web/persona8/brief.mjs преобразует ответы и проверяет возврат аудио через переданную функцию request. test.mjs проверяет шесть веток с rules_v2.py и имитацией API. В демо Tilda модуль пока не активирован.
preview8.yml собирает только валидатор и вопросы. Цель зафиксирована в preview8.yml и yc-check.yml — balansum-persona8-test (d4eof4jtrcjth4veiumr). У аккаунта развёртывания снята роль functions.editor на balansum-persona-api и назначена на тестовую функцию. После изменения отслеживаемых файлов в persona8-yandex выполняются проверки, создание версии и вызов тестов с синтетическими данными. [Первый успешный запуск](https://github.com/vbalansum/balansum-persona/actions/runs/52595821159). Тесты проверяют принятие заполненной анкеты и отказ для неполной. Сохранение, доступ из Tilda и платежи не подключены.
