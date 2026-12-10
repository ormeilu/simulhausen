export default {
    Projects: 'Проекты',
    'Your projects': 'Ваши проекты',
    'Project memberships': 'Участие в проектах',
    'No runs yet': 'Запусков пока нет',
    'Your account has no project memberships.': 'У вашей учётной записи нет доступа ни к одному проекту.',
    'Project settings': 'Настройки проекта',
    'Settings sections': 'Разделы настроек',
    'Git sources': 'Источники Git',
    Name: 'Название',
    Repository: 'Репозиторий',
    'Register source': 'Зарегистрировать источник',
    'No Git sources registered.': 'Источники Git пока не добавлены.',
    'Create scenario': 'Создать сценарий',
    'Project sections': 'Разделы проекта',
    'Run history': 'История запусков',
    'Filter runs on this page': 'Фильтр запусков на этой странице',
    All: 'Все',
    'Run statuses': 'Статусы запусков',
    'Run history pagination': 'Страницы истории запусков',
    'Compare two runs': 'Сравнение двух запусков',
    Baseline: 'Базовый запуск',
    'Select a run': 'Выберите запуск',
    'Compare with': 'Сравнить с',
    Compare: 'Сравнить',
    'Scenario library': 'Библиотека сценариев',
    'Search scenarios': 'Поиск сценариев',
    'Scenario declaration reference': 'Справочник по декларациям сценариев',
    'Write a declaration that describes the conversation and how to grade it.':
        'Декларация описывает диалог и правила его оценки.',
    'Declaration topics': 'Разделы справочника',
    'File formats': 'Форматы файлов',
    Examples: 'Примеры',
    Fields: 'Поля',
    Steps: 'Шаги',
    Checks: 'Проверки',
    'Use TOML or JSON for Admin, Git import, pytest, and the CLI. Admin also accepts `.yaml` and `.yml` and converts them to JSON before saving. Use one YAML document with string keys and plain scalars, arrays, and mappings. Expand aliases and custom tags before importing.':
        'Для админ-панели, импорта из Git, pytest и CLI используйте TOML или JSON. Админ-панель также принимает `.yaml` и `.yml` и сохраняет их как JSON. Используйте один документ YAML со строковыми ключами и простыми значениями, массивами и словарями. Перед импортом разверните ссылки и пользовательские теги.',
    'Put one scenario at the root, or place multiple under `scenarios`. In TOML, use `[[scenarios]]` for each entry. To share settings across entries, add a root `defaults` object (`[defaults]` in TOML). A scenario field replaces the entire value of that field in the defaults.':
        'Поместите один сценарий в корень документа или перечислите несколько в `scenarios`. В TOML используйте `[[scenarios]]` для каждой записи. Общие настройки укажите в корневом объекте `defaults` (`[defaults]` в TOML). Поле сценария целиком заменяет одноимённое поле в настройках по умолчанию.',
    'Example declaration': 'Пример декларации',
    'Each file describes the same fixed user message, one reply from the target, and a deterministic check on that reply. In Admin, choose an environment that has a target registered as `support`, or edit the target name to match one in your environment.':
        'В каждом файле один и тот же пример: готовое сообщение пользователя, один ответ тестируемой системы и детерминированная проверка ответа. В админ-панели выберите среду, где тестируемая система зарегистрирована под именем `support`, или подставьте имя из своей среды.',
    'Example language': 'Формат примера',
    'From the CLI, supply your target adapter configuration in `target.json` to override the registered target. The TOML and JSON examples also use the `*.scenario.*` filenames recognized by pytest.':
        'Чтобы переопределить зарегистрированную тестируемую систему в CLI, передайте настройки её адаптера в файле `target.json`. Имена файлов в примерах TOML и JSON соответствуют шаблону `*.scenario.*`, который распознаёт pytest.',
    'CLI command': 'Команда CLI',
    'Scenario fields': 'Поля сценария',
    'Stable identifier. In Admin and Git imports, give every entry an explicit ID of up to 100 characters. Start with an ASCII letter or digit and use ASCII letters, digits, periods, underscores, and hyphens. Avoid consecutive periods. The SDK can derive an omitted ID from `name`. A project can hold one Admin record per ID and a separate record for the same ID in each registered Git source.':
        'Постоянный идентификатор. В админ-панели и при импорте из Git указывайте явный ID длиной до 100 символов для каждой записи. Начинайте с латинской буквы или цифры. Допустимы латинские буквы, цифры, точки, подчёркивания и дефисы, кроме двух точек подряд. Если ID пропущен, SDK может вывести его из `name`. В проекте может быть одна запись с данным ID в админ-панели и по одной в каждом зарегистрированном источнике Git.',
    'Required display name and situation. Keep the name within 255 characters for Admin and Git import.':
        'Название и описание ситуации обязательны. Для админ-панели и импорта из Git название должно быть не длиннее 255 символов.',
    'An ordered list of steps and optional positive turn limits. With no script, the simulator and target talk freely.':
        'Упорядоченный список шагов и необязательные положительные ограничения на число ходов. Если список шагов пуст, симулятор и тестируемая система ведут свободный диалог.',
    'List of judge criteria, list of deterministic checks, and optional integer score threshold from 1 to 10 for scenarios with criteria. Give each run something to grade, such as a criterion, a deterministic check, or a checkpoint.':
        'Список критериев для судьи, список детерминированных проверок и необязательный целочисленный порог оценки от 1 до 10 для сценариев с критериями. Для оценки каждого запуска нужен хотя бы один критерий, детерминированная проверка или контрольная точка.',
    "Optional strings for the user's persona, a replacement simulator prompt, and context for the judge.":
        'Необязательные строки: образ пользователя, промпт вместо стандартного промпта симулятора и контекст для судьи.',
    "Optional target configuration with a `type`, plus optional model strings such as `openai:gpt-4.1-mini`. Admin runs use the environment's registered configuration.":
        'Необязательная конфигурация тестируемой системы с полем `type` и необязательные строки с моделями, например `openai:gpt-4.1-mini`. Запуски из админ-панели используют конфигурацию, зарегистрированную для среды.',
    'Optional fixture generation and named participants. Under `world`, set `seed` and a `generate` map of registered operations with `name` and optional `params`. Each participant has a `type` and optional `channels`. Use `target` with `registration`, or `simulated_user` with `goal` and optional `facts`. The names `user`, `agent`, and `world` are reserved.':
        'Можно генерировать исходные данные и задавать именованных участников. В `world` задайте `seed` и словарь `generate` с зарегистрированными операциями, их именами `name` и необязательными параметрами `params`. У каждого участника есть `type` и необязательное поле `channels`. Используйте `target` с полем `registration` или `simulated_user` с полем `goal` и необязательным полем `facts`. Имена `user`, `agent` и `world` зарезервированы.',
    'Optional list of strings used to group scenarios.': 'Необязательный список строк для группировки сценариев.',
    'Script steps': 'Шаги диалога',
    'Give each step exactly one action.': 'В каждом шаге укажите ровно одно действие.',
    'A string supplies a fixed message. Use `true` to ask the simulator or target to generate one.':
        'Строка задаёт готовое сообщение. Чтобы симулятор или тестируемая система сгенерировали сообщение, укажите `true`.',
    'Append a message with `role` and `content`, or let the dialogue run with `proceed: true` or an object with a positive `turns` limit.':
        'Добавьте сообщение с полями `role` и `content` или продолжите диалог с помощью `proceed: true` либо объекта с положительным лимитом `turns`.',
    "Evaluate the dialogue to this point using `judge` with `criteria` and optional `additional_context`, or `check` with a deterministic check object. Use `judge: true` as the last step to judge against the scenario's criteria.":
        'Для оценки диалога на текущем шаге используйте `judge` с `criteria` и необязательным `additional_context` или `check` с объектом детерминированной проверки. Если нужно проверить критерии всего сценария, укажите `judge: true` в последнем шаге.',
    'Address a named participant with `sender`, `recipient`, and optional `channel` (default `chat`). A `send` also supplies `content`. For an external event, use `kind: event` and `sender: world`.':
        'Задайте отправителя `sender`, получателя `recipient` и необязательный канал `channel` (по умолчанию `chat`). В `send` также укажите `content`. Для внешнего события используйте `kind: event` и `sender: world`.',
    'Invoke a registered mutation with `name` and optional `params`, save a snapshot with `name` and `reader`, or advance the fixture clock by `seconds` with an optional `snapshot` name.':
        'Выполните зарегистрированное изменение состояния, указав `name` и необязательные `params`. Чтобы сохранить снимок, задайте `name` и `reader`. Чтобы перевести часы тестового мира, укажите `seconds` и при необходимости имя снимка `snapshot`.',
    'Start a registered `job` with an attempt-local `name` and optional `params`. Wait by `name` with a positive `timeout` and optional `poll_interval` in real seconds. Collect the result with `name` and a unique `snapshot` name.':
        'Запустите зарегистрированное задание `job` с локальным для попытки именем `name` и необязательными параметрами `params`. Чтобы дождаться задания по `name`, задайте положительный `timeout` и при необходимости `poll_interval` в реальных секундах. Сохраните результат, указав `name` и уникальное имя снимка `snapshot`.',
    'Poll a registered `reader` until its JSON value equals `expected`. Set a positive `timeout` and an optional `poll_interval` in real seconds. A healthy reader that still differs at the deadline fails the check. A reader error leaves it unverified. The attempt records the last successfully read value for offline grading.':
        'Опрашивайте зарегистрированный источник состояния `reader`, пока его значение JSON не совпадёт с `expected`. Задайте положительный `timeout` и при необходимости `poll_interval` в реальных секундах. Если источник исправен, но к концу ожидания значения различаются, проверка считается проваленной. Если источник вернул ошибку, проверка остаётся неподтверждённой. Попытка сохраняет последнее успешно прочитанное значение для офлайн-оценки.',
    'Deterministic checks': 'Детерминированные проверки',
    'Use `type` to select a check. An optional `name` must be unique in the scenario. Root `checks` see the full dialogue. Script `check` steps see the evidence available at that point.':
        'Укажите тип проверки в `type`. Если задаёте `name`, оно должно быть уникальным в сценарии. Корневые `checks` оценивают весь диалог, а шаги `check` видят только данные, доступные к этому моменту.',
    'Use `tool` for a single tool or `tools` for an ordered list. Successful invocations count for positive checks. Any request counts against `tool_not_called`. Missing tool evidence can make a check inconclusive.':
        'Укажите `tool` для одного инструмента или `tools` для упорядоченного списка. Для положительных проверок учитываются только успешные вызовы. Для `tool_not_called` учитывается любая попытка вызова. Если сведений о вызовах нет, проверка может остаться неподтверждённой.',
    "Search the target's replies for `text`. Set optional `case_sensitive` to require matching case.":
        'Найдите `text` в ответах тестируемой системы. Если нужно учитывать регистр, задайте `case_sensitive`.',
    'Compare a named `snapshot` against an `expected` value. Choose JSON or YAML if the expected value includes `null`.':
        'Сравните именованный снимок `snapshot` с ожидаемым значением `expected`. Если ожидаемое значение содержит `null`, используйте JSON или YAML.',
    'Run a developer-registered `check` alias with optional `snapshot` and `params`.':
        'Выполните проверку, зарегистрированную разработчиком под именем `check`. При необходимости передайте `snapshot` и `params`.',
    'Export published': 'Скачать опубликованную версию',
    'Export saved draft': 'Скачать сохранённый черновик',
    'Scenario declaration': 'Декларация сценария',
    'Scenario views': 'Режимы работы со сценарием',
    'Save draft': 'Сохранить черновик',
    'Editor sections': 'Разделы редактора',
    'Related copies': 'Связанные копии',
    'Revision history': 'История версий',
    'This file is maintained in Git.': 'Этот файл хранится в Git.',
    'Publish saved draft': 'Опубликовать сохранённый черновик',
    'Save changes before publishing.': 'Сохраните изменения перед публикацией.',
    Revision: 'Версия',
    'No published revisions yet.': 'Опубликованных версий пока нет.',
    'Try saved draft': 'Проверить сохранённый черновик',
    Environment: 'Среда',
    'Select an environment': 'Выберите среду',
    'Run draft': 'Запустить черновик',
    'Create a scenario': 'Создать сценарий',
    'Declaration reference': 'Справочник по декларациям',
    'Creation method': 'Способ создания',
    'The editor suggests a stable ID from the name. You can edit it before saving.':
        'Редактор предложит ID на основе названия. Его можно изменить перед сохранением.',
    'Stable scenario ID': 'Постоянный ID сценария',
    'Registered target': 'Зарегистрированная тестируемая система',
    'Drop a declaration here': 'Перетащите файл декларации сюда',
    'Import declaration': 'Импорт декларации',
    'One TOML, JSON, or YAML file. YAML is converted to JSON.':
        'Один файл в формате TOML, JSON или YAML. YAML сохраняется как JSON.',
    'Choose file': 'Выбрать файл',
    'Reading declaration…': 'Читаем декларацию…',
    'Clear import': 'Очистить импорт',
    'Declaration to import': 'Декларация для импорта',
    'Select a scenario': 'Выберите сценарий',
    Cancel: 'Отмена',
    'Start a run': 'Создание запуска',
    'Run a': 'Что запустить',
    Scenario: 'Сценарий',
    'Published suite': 'Опубликованный набор',
    'Registered Python suite': 'Зарегистрированный набор Python',
    'Attempts per scenario': 'Попыток на сценарий',
    'Optional · uses the suite policy by default': 'Необязательно. По умолчанию применяется политика набора.',
    'Application version': 'Версия приложения',
    'Build or Git commit': 'Сборка или коммит Git',
    Optional: 'Необязательно',
    'Start run': 'Запустить',
    'New suite': 'Новый набор',
    'Suite name': 'Название набора',
    'Create suite': 'Создать набор',
    'No suites yet.': 'Наборов пока нет.',
    'Select members': 'Выбрать сценарии',
    'Publish suite': 'Опубликовать набор',
    'Release policy (JSON)': 'Политика выпуска (JSON)',
    'Save selection': 'Сохранить выбор',
    'Project members': 'Участники проекта',
    'Grant access': 'Предоставить доступ',
    'Create account': 'Создать учётную запись',
    'Grant access to an existing account': 'Выдать доступ существующей учётной записи',
    'Site admin': 'Администратор сайта',
    Deactivated: 'Отключена',
    'Edit role': 'Изменить роль',
    'Remove access': 'Отозвать доступ',
    'Password link': 'Ссылка для установки пароля',
    Reactivate: 'Включить учётную запись',
    Deactivate: 'Отключить учётную запись',
    'No project members assigned.': 'Участники пока не добавлены.',
    'Single sign-on': 'Единый вход',
    'OpenID Connect callback URL': 'URL обратного вызова OpenID Connect',
    'OpenID Connect is not configured.': 'OpenID Connect не настроен.',
    Email: 'Электронная почта',
    'Project role': 'Роль в проекте',
    'Sign-in method': 'Способ входа',
    'Local password': 'Локальный пароль',
    'OpenID Connect': 'OpenID Connect',
    'OIDC subject': 'Идентификатор пользователя OIDC',
    'Initial credential': 'Первый вход',
    'One-time password link': 'Одноразовая ссылка для установки пароля',
    'Set a password': 'Задать пароль',
    Password: 'Пароль',
    Environments: 'Среды',
    'Add environment': 'Добавить среду',
    Edit: 'Изменить',
    'No environments registered.': 'Среды пока не зарегистрированы.',
    Runners: 'Раннеры',
    'Register runner': 'Зарегистрировать раннер',
    'Runner token': 'Токен раннера',
    Revoked: 'Отозван',
    'Edit operations': 'Настроить операции',
    'Rotate token': 'Заменить токен',
    'Revoke token': 'Отозвать токен',
    Slug: 'Идентификатор',
    'Allow authors to run scenarios': 'Разрешить авторам запускать сценарии',
    'Registry aliases': 'Имена в реестре',
    'Save environment': 'Сохранить среду',
    'This registry group cannot be edited here.': 'Эту группу реестра здесь изменить нельзя.',
    Remove: 'Удалить',
    'Add alias': 'Добавить имя',
    Operations: 'Операции',
    'Save operations': 'Сохранить операции',
    Copy: 'Копировать',
    Dismiss: 'Закрыть',
    'Open Source to edit this declaration.': 'Чтобы изменить эту декларацию, откройте вкладку «Исходный текст».',
    'Declaration (JSON)': 'Декларация (JSON)',
    'Checkpoint check type': 'Тип проверки в контрольной точке',
    'Scenario setup': 'Настройки сценария',
    'User goal and known facts': 'Цель пользователя и известные ему факты',
    'Simulated user persona': 'Образ симулируемого пользователя',
    'World data': 'Данные тестового мира',
    'Random seed (optional)': 'Начальное значение генератора (необязательно)',
    'Open Source to edit this world declaration.':
        'Чтобы изменить декларацию тестового мира, откройте вкладку «Исходный текст».',
    'Criteria for the judge': 'Критерии для судьи',
    'Open Source to edit these criteria.': 'Чтобы изменить эти критерии, откройте вкладку «Исходный текст».',
    'Add criterion': 'Добавить критерий',
    Project: 'Проект',
    'Your role': 'Ваша роль',
    'Published scenarios': 'Опубликованные сценарии',
    Runs: 'Запуски',
    'Latest run': 'Последний запуск',
    'View run': 'Открыть запуск',
    Execution: 'Выполнение',
    Access: 'Доступ',
    'Settings · {project}': 'Настройки · {project}',
    'Use the Git repository address runners and imports recognize for this source.':
        'Введите адрес Git-репозитория, который используют раннеры и импорт из этого источника.',
    Scenarios: 'Сценарии',
    Suites: 'Наборы',
    Passed: 'Пройдено',
    Failed: 'Провалено',
    Unverified: 'Не подтверждено',
    Warning: 'Предупреждение',
    'In progress': 'Выполняется',
    Queued: 'В очереди',
    Pending: 'Ожидает запуска',
    'New run': 'Новый запуск',
    Repeat: 'Повторить',
    'Regrade evidence': 'Переоценить',
    Run: 'Запуск',
    Status: 'Статус',
    Created: 'Создан',
    'No runs match this filter.': 'Нет запусков с таким статусом.',
    'No runs yet.': 'Запусков пока нет.',
    'Previous page': 'Предыдущая страница',
    'Newer runs': 'Более новые запуски',
    'Next page': 'Следующая страница',
    'Older runs': 'Более ранние запуски',
    Source: 'Исходный текст',
    'Scenario source': 'Источник сценария',
    Publication: 'Публикация',
    Published: 'Опубликован',
    'Draft only': 'Только черновик',
    'No matching scenarios.': 'Подходящих сценариев нет.',
    'No scenarios yet.': 'Сценариев пока нет.',
    '{count} on this page': 'На этой странице: {count}',
    '{count} of {total} on this page': 'На этой странице: {count} из {total}',
    'Scenarios: {count}': 'Сценариев: {count}',
    'Scenarios: {count} of {total}': 'Сценариев: {count} из {total}',
    'Download {format}': 'Скачать {format}',
    Editor: 'Редактор',
    Setup: 'Настройки',
    Participants: 'Участники',
    Conversation: 'Диалог',
    'Judge criteria': 'Критерии для судьи',
    'The declaration could not be read.': 'Не удалось прочитать декларацию.',
    'Leave this draft and discard your unsaved changes?': 'Выйти из черновика и сбросить несохранённые изменения?',
    'Correct the highlighted JSON before leaving the editor or saving.':
        'Исправьте ошибки в выделенных полях JSON перед выходом из редактора или сохранением.',
    'The declaration could not be written.': 'Не удалось записать декларацию.',
    'The declaration must be at most 1,000,000 characters.': 'Длина декларации не должна превышать 1 000 000 символов.',
    'Unsaved changes': 'Есть несохранённые изменения',
    'Saved draft': 'Черновик сохранён',
    'Scenario file ({format})': 'Файл сценария ({format})',
    'Revision {version}': 'Версия {version}',
    'Choose or drop one declaration file.': 'Выберите или перетащите один файл декларации.',
    'Choose a TOML, JSON, or YAML declaration.': 'Выберите декларацию в формате TOML, JSON или YAML.',
    'Enter a scenario name.': 'Введите название сценария.',
    'Enter a registered target alias.': 'Укажите имя тестируемой системы из реестра.',
    'Build in editor': 'Создать в редакторе',
    'Import file': 'Импортировать файл',
    'Choose a suggestion or enter another registered alias.':
        'Выберите один из вариантов или введите другое имя из реестра.',
    'Enter a target alias configured on the runner.': 'Введите имя тестируемой системы, настроенное на раннере.',
    '{filename} · converted to JSON': '{filename} · преобразован в JSON',
    'Create draft and open editor': 'Создать черновик и открыть редактор',
    'Import and open editor': 'Импортировать и открыть редактор',
    'The stable ID {id} is already used by {scenario}.': 'Постоянный ID {id} уже используется в сценарии {scenario}.',
    Suite: 'Набор',
    'Select a suite': 'Выберите набор',
    'Select an environment and suite': 'Выберите среду и набор',
    'Selected scenarios: {count}': 'Выбрано сценариев: {count}',
    'Export suite v{version}': 'Скачать набор v{version}',
    'Enter a JSON policy.': 'Укажите политику в формате JSON.',
    'The policy could not be read.': 'Не удалось прочитать политику.',
    'Replace {scenario} ({source}) with {replacement} copy':
        'Заменить сценарий «{scenario}» ({source}) копией из источника «{replacement}»',
    Workspace: 'Рабочая область',
    Reader: 'Читатель',
    Author: 'Автор',
    Admin: 'Администратор',
    'This account cannot receive a password link.':
        'Для этой учётной записи нельзя создать ссылку для установки пароля.',
    'Could not confirm that a password link was created.':
        'Не удалось подтвердить создание ссылки для установки пароля.',
    'Password link for {email}': 'Ссылка для установки пароля · {email}',
    'Share this link with the account holder. It expires at {expires}.':
        'Передайте ссылку владельцу учётной записи. Срок действия истекает {expires}.',
    'Share this link with the account holder.': 'Передайте ссылку владельцу учётной записи.',
    'Edit role for {name}': 'Изменить роль пользователя {name}',
    Member: 'Участник',
    Role: 'Роль',
    'Sign-in state': 'Статус входа',
    Local: 'Локальный вход',
    'Password pending': 'Пароль ещё не задан',
    Actions: 'Действия',
    'Remove this member from the project?': 'Отозвать у этого участника доступ к проекту?',
    'Deactivate this account across all projects?': 'Отключить эту учётную запись во всех проектах?',
    'Save role': 'Сохранить роль',
    'Check the account details and try again.': 'Проверьте данные учётной записи и повторите попытку.',
    'Could not confirm account creation. Check the member list before retrying.':
        'Не удалось подтвердить создание учётной записи. Перед повторной попыткой проверьте список участников.',
    "Use the account's stable subject identifier from your provider.":
        'Укажите постоянный идентификатор учётной записи (subject), выданный вашим провайдером.',
    'Could not confirm token rotation. Check the runner before retrying.':
        'Не удалось подтвердить замену токена. Перед повторной попыткой проверьте раннер.',
    'Author runs': 'Запуски авторами',
    Allowed: 'Разрешены',
    'Admin only': 'Только для администраторов',
    Runner: 'Раннер',
    'Awaiting contact': 'Ожидает подключения',
    'The current runner token will stop working.': 'Текущий токен раннера перестанет действовать.',
    'This runner will lose access.': 'Раннер потеряет доступ.',
    'No runners registered.': 'Раннеры пока не зарегистрированы.',
    'Create an environment before registering a runner.': 'Создайте среду перед регистрацией раннера.',
    'Edit environment': 'Изменить среду',
    'New environment': 'Новая среда',
    '{group} alias {index}': 'Имя в реестре ({group}) №{index}',
    Targets: 'Тестируемые системы',
    Judges: 'Судьи',
    Execute: 'Выполнить',
    'Copy this token to the runner now.': 'Скопируйте этот токен в настройки раннера.',
    'The runner claims jobs only for its enabled operations.':
        'Раннер принимает задания только на разрешённые ему операции.',
    'Check the runner settings and try again.': 'Проверьте настройки раннера и повторите попытку.',
    'Could not confirm runner registration. Check the runner list before retrying.':
        'Не удалось подтвердить регистрацию раннера. Перед повторной попыткой проверьте список раннеров.',
    'Edit operations for {name}': 'Операции раннера {name}',
    'Copied.': 'Скопировано.',
    'Selected. Use your browser to copy it.': 'Текст выделен. Скопируйте его средствами браузера.',
    'Enter a JSON object.': 'Введите объект JSON.',
    'The JSON could not be read.': 'Не удалось прочитать JSON.',
    'Enter a generator output name.': 'Введите имя результата генератора.',
    'Enter a participant name.': 'Введите имя участника.',
    '“{name}” is reserved for the built-in participants.': 'Имя «{name}» зарезервировано для встроенных участников.',
    '“{name}” is already in use.': 'Имя «{name}» уже занято.',
    'Move step {index} up': 'Переместить шаг {index} выше',
    'Move step {index} down': 'Переместить шаг {index} ниже',
    'Remove {name}': 'Удалить «{name}»',
    'New generator output name': 'Имя нового результата генератора',
    'New participant name': 'Имя нового участника',
    Type: 'Тип',
    'Criterion {index}': 'Критерий {index}',
    'Initial data generators': 'Генераторы начальных данных',
    'Add generator': 'Добавить генератор',
    'Generator output name': 'Имя результата генератора',
    'Add participant': 'Добавить участника',
    'Participant name': 'Имя участника',
    'Participant type': 'Тип участника',
    'Conversation steps': 'Шаги диалога',
    'Add step': 'Добавить шаг',
    'New step type': 'Тип нового шага',
    'Add check': 'Добавить проверку',
    'New check type': 'Тип новой проверки',
    'Other check': 'Другая проверка',
    'Parameters (JSON object)': 'Параметры (объект JSON)',
    'Channels (one per line)': 'Каналы (по одному на строку)',
    'Registered participant': 'Зарегистрированный участник',
    'Simulated user': 'Симулируемый пользователь',
    Goal: 'Цель',
    'Known facts (JSON object)': 'Известные факты (объект JSON)',
    'Registered generator': 'Зарегистрированный генератор',
    'Snapshot equals': 'Снимок совпадает',
    'Snapshot to compare': 'Снимок для сравнения',
    'Expected data (JSON)': 'Ожидаемые данные (JSON)',
    'Tool called': 'Инструмент вызван',
    'Tool name': 'Имя инструмента',
    'Tool never requested': 'Запросов к инструменту не было',
    'Tools in order': 'Порядок вызовов инструментов',
    'Tool names (one per line)': 'Имена инструментов (по одному на строку)',
    'Reply contains text': 'Ответ содержит текст',
    'Expected text': 'Ожидаемый текст',
    'Match case': 'Учитывать регистр',
    'Reply omits text': 'В ответе нет текста',
    'Text to exclude': 'Исключаемый текст',
    'Registered check': 'Зарегистрированная проверка',
    'Registered check alias': 'Имя проверки в реестре',
    'Snapshot (optional)': 'Снимок (необязательно)',
    'Check name (optional)': 'Название проверки (необязательно)',
    Sender: 'Отправитель',
    Recipient: 'Получатель',
    Channel: 'Канал',
    'Fixed user message': 'Готовое сообщение пользователя',
    'User says': 'Сообщение пользователя',
    'Simulate a user message': 'Сгенерировать сообщение пользователя',
    'Agent reply': 'Ответ агента',
    'Insert a fixed agent reply': 'Вставить готовый ответ агента',
    'Agent says': 'Сообщение агента',
    'Insert a transcript message': 'Добавить сообщение в диалог',
    User: 'Пользователь',
    Assistant: 'Ассистент',
    Message: 'Сообщение',
    'Send a message': 'Отправить сообщение',
    'Send an event': 'Отправить событие',
    'Event content': 'Содержимое события',
    'Ask a participant to reply': 'Запросить ответ участника',
    'Change world state': 'Изменить состояние тестового мира',
    'Registered mutation': 'Зарегистрированное изменение состояния',
    'Capture state': 'Сохранить снимок состояния',
    'Snapshot name': 'Имя снимка',
    'Registered reader': 'Зарегистрированный источник состояния',
    'Advance simulated time': 'Перевести часы тестового мира вперёд',
    'Seconds to advance': 'На сколько секунд перевести часы',
    'Clock snapshot name (optional)': 'Имя снимка времени (необязательно)',
    'Start a job': 'Запустить задание',
    'Job name in this scenario': 'Имя задания в этом сценарии',
    'Registered job': 'Зарегистрированное задание',
    'Wait for a job': 'Дождаться задания',
    'Job to wait for': 'Какого задания дождаться',
    'Timeout (real seconds)': 'Время ожидания (реальные секунды)',
    'Polling interval (seconds)': 'Интервал опроса (секунды)',
    'Wait for a condition': 'Дождаться выполнения условия',
    'Capture a job result': 'Сохранить результат задания',
    'Job to collect': 'Задание, результат которого нужно сохранить',
    'Result snapshot name': 'Имя снимка результата',
    'Let the agent and user talk': 'Продолжить диалог агента с пользователем',
    'Turns (optional)': 'Число ходов (необязательно)',
    'Judge a checkpoint': 'Оценить контрольную точку с помощью судьи',
    'Criteria (one per line)': 'Критерии (по одному на строку)',
    'Judge context (optional)': 'Контекст для судьи (необязательно)',
    'Check a checkpoint': 'Выполнить проверку в контрольной точке',
    'Finish with the judge': 'Завершить оценкой судьи',
    'Other declaration': 'Другая декларация',
    'This number is outside the supported range.': 'Число выходит за допустимые пределы.',
    'This browser cannot safely read this number.': 'Браузер не может прочитать это число без потери точности.',
    'This browser cannot safely write this number.': 'Браузер не может записать это число без потери точности.',
    'Expected a scenario or an array named scenarios.': 'Ожидался сценарий или массив с именем scenarios.',
    'The file must contain at least one scenario.': 'В файле должен быть хотя бы один сценарий.',
    'Each scenario needs an explicit ID and a name.': 'У каждого сценария должны быть явно указаны ID и название.',
    'A scenario ID must start with an ASCII letter or digit and use at most 100 letters, digits, periods, underscores, or hyphens. Consecutive periods are invalid.':
        'ID сценария должен начинаться с латинской буквы или цифры и содержать не больше 100 символов. Допустимы латинские буквы, цифры, точки, подчёркивания и дефисы, кроме двух точек подряд.',
    'The scenario ID “{id}” appears more than once.': 'ID сценария «{id}» встречается несколько раз.',
    'Select a scenario ID for this file.': 'Выберите ID сценария из файла.',
    'The file does not contain the scenario ID “{id}”.': 'В файле нет сценария с ID «{id}».',
    'TOML cannot store null. Replace the null value before saving.':
        'Формат TOML не поддерживает null. Замените это значение перед сохранением.',
    'YAML mapping keys must be strings. Quote keys that look like numbers or booleans.':
        'Ключи словаря YAML должны быть строками. Возьмите в кавычки ключи, похожие на числа или логические значения.',
    'YAML numbers must be finite.': 'Числовые значения YAML должны быть конечными.',
    'Inspect the state a registered reader saved at a scenario step. Each snapshot shows its name, reader and recorded value.':
        'Посмотрите состояние, которое зарегистрированный источник сохранил на одном из шагов сценария. У каждого снимка указаны имя, источник и записанное значение.',
    'Compare order transactions before and after the second refund request.':
        'Сравните операции по заказу до и после второго запроса на возврат.',
    'Read the messages retained from the attempt in order. Expand individual tool calls when the adapter recorded them.':
        'Прочитайте сообщения попытки по порядку. Если адаптер записал вызовы инструментов, их можно раскрыть.',
    'Read the customer’s question alongside the agent’s reply before reviewing a text check.':
        'Перед проверкой текста прочитайте вопрос клиента и ответ агента.',
    'Download the original files that the runner uploaded for this attempt.':
        'Скачайте исходные файлы, которые раннер загрузил для этой попытки.',
    'Use transcript.json to inspect the saved dialogue outside the admin.':
        'Откройте transcript.json, чтобы посмотреть сохранённый диалог вне админ-панели.',
    'Record how a human would grade this criterion and why. Reviews are kept alongside the original result.':
        'Укажите, как человек оценил бы этот критерий, и объясните почему. Рецензия хранится рядом с исходной оценкой.',
    'Choose Pass and quote the reply that satisfied the requirement.':
        'Выберите «Пройдено» и процитируйте ответ, который удовлетворяет требованию.',
    'Open the saved identifiers to copy a run, job, scenario or revision into an issue. Download the manifest to see exactly what this run used.':
        'Раскройте идентификаторы, чтобы скопировать ID запуска, задания, сценария или версии в задачу. Скачайте манифест, чтобы узнать точную конфигурацию запуска.',
    'Copy the job ID when asking a developer to inspect one attempt.':
        'Скопируйте ID задания, когда просите разработчика проверить конкретную попытку.',
    'Choose what the runner should repeat. Regrading reads the saved conversation. A new attempt runs the agent again.':
        'Выберите действие для раннера. Переоценка использует сохранённый диалог. Новая попытка снова запускает агента.',
    'After revising a criterion, choose Regrade saved evidence to apply it to the original replies.':
        'Измените критерий и выберите переоценку сохранённых данных, чтобы применить его к исходным ответам.',
    'The suite policy combines scenario verdicts, critical failures and verification coverage into the CI decision.':
        'Принимая решение в CI, политика набора учитывает результаты сценариев, критические отказы и долю проверенных сценариев.',
    'One failed critical scenario can block a merge even when all other scenarios passed.':
        'Один проваленный критический сценарий может заблокировать слияние, даже если остальные сценарии прошли.',
    'Enter the email address linked to your local Simulhausen account.':
        'Введите адрес электронной почты, привязанный к вашей локальной учётной записи Simulhausen.',
    'Enter the password for that local account.': 'Введите пароль от этой локальной учётной записи.',
    'Use the password saved in your password manager for Simulhausen.':
        'Используйте пароль для Simulhausen из менеджера паролей.',
    'Use at least 12 characters. If a long password with accented letters or symbols is rejected, try a shorter passphrase.':
        'Используйте не менее 12 символов. Если длинный пароль со спецсимволами или буквами с диакритикой не принимается, попробуйте более короткую парольную фразу.',
    'Use your password manager to create and save a unique password.':
        'Создайте уникальный пароль и сохраните его в менеджере паролей.',
    'Enter the same password again to check that you typed it as intended.':
        'Введите тот же пароль ещё раз, чтобы исключить опечатку.',
    'Paste the same value from your password manager.': 'Вставьте тот же пароль из менеджера паролей.',
    'Copy the complete token into the runner’s private environment. This screen shows the token after registration.':
        'Скопируйте токен целиком в закрытое окружение раннера. Он появится на этом экране после регистрации.',
    'SIMULHAUSEN_RUNNER_TOKEN="<paste the issued token>"': 'SIMULHAUSEN_RUNNER_TOKEN="<вставьте выданный токен>"',
    'Give this runner environment a display name people can recognize when starting a run.':
        'Назовите среду так, чтобы её было легко найти при запуске.',
    'Refund staging': 'Тестовая среда возвратов',
    'Enter the stable environment identifier used in the runner’s registry configuration.':
        'Введите постоянный идентификатор среды из настроек реестра раннера.',
    'Enter the default application build or revision to record with runs in this environment.':
        'Введите сборку или версию приложения, которую нужно записывать по умолчанию при запусках в этой среде.',
    'Enable this to let project authors start runs in this environment.':
        'Разрешите авторам проекта запускать сценарии в этой среде.',
    'Enable it for a staging environment shared with QA.':
        'Включите эту настройку для общей тестовой среды команды QA.',
    'List the target, Python suite and judge aliases already configured on this environment’s runner. Keep commands, model settings and credentials in the runner’s own configuration.':
        'Перечислите имена тестируемых систем, наборов Python и судей, уже настроенных на раннере этой среды. Команды, настройки моделей и учётные данные задаются в конфигурации раннера.',
    'Target: refund-desk · Python suite: refund-regression · Judge: candidate':
        'Тестируемая система: refund-desk · Набор Python: refund-regression · Судья: candidate',
    'Name this runner so you can identify its token in Settings.':
        'Назовите раннер так, чтобы его токен было легко найти в настройках.',
    'Refund staging worker 01': 'Раннер 01 для тестовой среды возвратов',
    'Select the environment whose assignments this runner may claim. Match the environment in the runner configuration.':
        'Выберите среду, из которой раннер сможет забирать задания. Она должна совпадать со средой в его конфигурации.',
    'Allow this runner to execute new scenario attempts.': 'Разрешите раннеру выполнять новые попытки сценариев.',
    'Enable this on an ordinary staging runner that can reach the target.':
        'Включите эту операцию для обычного тестового раннера с доступом к тестируемой системе.',
    'Allow this runner to repeat an earlier attempt with the same initial-world data.':
        'Разрешите раннеру повторять попытку с теми же начальными данными тестового мира.',
    'Enable this when the staging runner supports restoring a refund fixture.':
        'Включите эту операцию, если раннер в тестовой среде умеет восстанавливать исходные данные для возврата.',
    'Allow this runner to evaluate saved evidence with a judge.':
        'Разрешите раннеру переоценивать сохранённые данные с помощью судьи.',
    'Enable this on a runner configured to regrade with the candidate judge.':
        'Включите эту операцию на раннере, настроенном на переоценку судьёй candidate.',
    'Enter the account email for the person whose access you want to set.':
        'Введите адрес электронной почты учётной записи, которой хотите выдать доступ.',
    'Choose what the account can do. Readers view results, authors edit scenarios, and admins manage project settings.':
        'Выберите права учётной записи. Читатели смотрят результаты, авторы редактируют сценарии, администраторы управляют настройками проекта.',
    'Choose Author for someone who writes and publishes scenarios.':
        'Для тех, кто пишет и публикует сценарии, выберите роль «Автор».',
    'Enter the name that will appear in the account menu.':
        'Введите имя, которое будет показано в меню учётной записи.',
    'Alex Rivera': 'Алекс Ривера',
    "Enter the person's email address. A local account uses this address to sign in.":
        'Введите адрес электронной почты пользователя. Для локальной учётной записи он будет использоваться при входе.',
    'Use a local password for a Simulhausen login, or single sign-on for an identity in the configured OpenID Connect provider.':
        'Выберите локальный пароль для входа в Simulhausen или единый вход через настроенного провайдера OpenID Connect.',
    'Choose single sign-on for a colleague with an account at your organization’s identity provider.':
        'Выберите единый вход для коллеги, у которого есть учётная запись у провайдера вашей организации.',
    'Choose a one-time link to let the account holder set their password, or set an initial password yourself.':
        'Создайте одноразовую ссылку, чтобы пользователь сам задал пароль, или задайте начальный пароль самостоятельно.',
    'Send a setup link over a private channel so the account holder can choose a password.':
        'Передайте ссылку по закрытому каналу, чтобы пользователь мог сам задать пароль.',
    'Use at least 12 characters and share the initial password through a private channel.':
        'Используйте не менее 12 символов. Передайте начальный пароль по закрытому каналу.',
    'Generate a random password with your password manager.': 'Сгенерируйте случайный пароль в менеджере паролей.',
    'Enter the exact subject (sub) claim assigned to this person by the configured provider.':
        'Введите точное значение поля subject (sub), которое настроенный провайдер выдал этому пользователю.',
    'Copy the subject from the provider. It is often an opaque identifier.':
        'Скопируйте subject у провайдера. Часто это непрозрачный идентификатор.',
    'Give the Git source a display name that distinguishes it from other repositories.':
        'Назовите источник Git так, чтобы его можно было отличить от других репозиториев.',
    'Refund service scenarios': 'Сценарии сервиса возвратов',
    'Enter the repository reference used for this Git source.': 'Введите адрес репозитория для этого источника Git.',
    'Choose a single scenario, a published suite maintained here, or a Python suite registered for the runner environment.':
        'Выберите один сценарий, опубликованный здесь набор или набор Python из реестра среды.',
    'Choose Published suite to run your refund release gate.':
        'Для проверки выпуска сервиса возвратов выберите «Опубликованный набор».',
    'Select the scenario and source to execute. The list identifies where each copy is maintained.':
        'Выберите сценарий и источник. В списке указано, где хранится каждая копия.',
    'Refund once (Workspace)': 'Однократный возврат (Рабочая область)',
    'Select the published suite whose scenario selection and release policy you want to run.':
        'Выберите опубликованный набор, чтобы запустить входящие в него сценарии и применить его политику выпуска.',
    'Refund release gate': 'Проверка выпуска сервиса возвратов',
    'Choose a Python suite alias registered for the selected environment. Choose the environment first to see its available suites.':
        'Выберите название набора Python из реестра выбранной среды. Сначала укажите среду, чтобы увидеть доступные наборы.',
    'Select the environment where a runner can execute the selected scenarios or registered suite.':
        'Выберите среду, где раннер может выполнить выбранные сценарии или зарегистрированный набор.',
    'Enter a whole number from 1 to 100 to override the attempt count for each scenario. Leave it blank to keep the default.':
        'Введите целое число от 1 до 100, чтобы переопределить число попыток на сценарий. Пустое поле оставляет значение по умолчанию.',
    'Record the target build or Git commit alongside the run. Leave it blank to use the environment’s application version.':
        'Укажите сборку тестируемой системы или коммит Git, чтобы сохранить их вместе с запуском. Пустое поле оставляет версию приложения из настроек среды.',
    'Select the run that serves as the reference for the comparison.':
        'Выберите запуск, с которым будете сравнивать результаты.',
    'The last passing Refund release gate run.':
        'Последний успешный запуск набора для проверки выпуска сервиса возвратов.',
    'Select the other run whose verdict changes you want to see against the baseline.':
        'Выберите запуск, изменения в оценках которого нужно сравнить с базовым запуском.',
    'The Refund release gate run for refund-api-2.4.0.':
        'Запуск набора для проверки выпуска сервиса возвратов на версии refund-api-2.4.0.',
    'Unverified means the runner could not establish a verdict. Failed means the run or its release policy recorded a failure.':
        'Статус «Не подтверждено» означает, что раннеру не удалось вынести вердикт. Статус «Провалено» означает, что запуск или политика выпуска зафиксировали отказ.',
    'Missing tool evidence can leave a check unverified.':
        'Если данных о работе инструмента нет, проверка может остаться неподтверждённой.',
    'Enter a title people can recognize in the scenario list and run reports.':
        'Введите название, по которому сценарий будет легко найти в списке и отчётах о запусках.',
    'Refund requested twice': 'Два запроса на возврат',
    'Enter a stable ID up to 100 characters. Start with an ASCII letter or digit and use letters, digits, periods, underscores, or hyphens. Avoid consecutive periods. Each project has one Admin scenario per ID. Git sources can use the same ID.':
        'Введите постоянный ID длиной до 100 символов. Начните с латинской буквы или цифры. Допустимы латинские буквы, цифры, точки, подчёркивания и дефисы, кроме двух точек подряд. В каждом проекте одному ID соответствует один сценарий админ-панели. Источники Git могут использовать тот же ID.',
    'Enter the exact alias for the agent under test, as configured in the runner’s target registry.':
        'Введите точное имя тестируемого агента из реестра раннера.',
    'Choose a TOML, JSON, or YAML scenario declaration from your device. If the file contains several scenarios, select one after reading it.':
        'Выберите на устройстве декларацию сценария в формате TOML, JSON или YAML. Если в файле несколько сценариев, выберите один после загрузки.',
    'Choose which scenario to import from the selected file. Its name and stable ID come from the declaration.':
        'Выберите сценарий для импорта из файла. Название и постоянный ID берутся из декларации.',
    'Refund requested twice (refund-once)': 'Два запроса на возврат (refund-once)',
    'Filter the scenario list by entering part of a scenario name or stable ID.':
        'Введите часть названия или постоянного ID, чтобы отфильтровать список сценариев.',
    'Name the suite for the group of scenarios you want to run together.':
        'Назовите набор сценариев, которые хотите запускать вместе.',
    'Check the copies you want to include when this suite runs. The source badge distinguishes copies with the same title.':
        'Отметьте копии сценариев для запуска этого набора. Значок источника помогает различить копии с одинаковыми названиями.',
    'Check Refund requested twice (Workspace).': 'Отметьте «Два запроса на возврат» (Рабочая область).',
    'Enter a JSON release policy that defines how attempts and scenario outcomes contribute to the gate. Use an empty object for the default policy.':
        'Задайте политику выпуска в формате JSON. Она определяет, как попытки и результаты сценариев влияют на решение о выпуске. Пустой объект применяет политику по умолчанию.',
    'Choose the recorded attempt whose human reviews will be used as the reference. Only attempts with a completed regrade appear.':
        'Выберите исходную попытку, чьи ручные оценки будут эталоном. В списке только попытки с завершённой переоценкой.',
    'A refund attempt reviewed by QA': 'Попытка с проверкой возврата, которую оценила команда QA',
    'Select a regraded attempt to compare its judge verdicts with the human reviews of the original evidence.':
        'Выберите переоценённую попытку, чтобы сравнить выводы судьи с ручными оценками исходных данных.',
    'Select which execution to inspect. Each attempt has its own transcript, checks, and verdicts.':
        'Выберите попытку для просмотра. У каждой попытки есть свой диалог, проверки и оценки.',
    'Attempt 2': 'Попытка 2',
    'Choose a registered judge alias for re-evaluating the saved evidence, or keep the original judge settings.':
        'Выберите судью из реестра для переоценки сохранённых данных или оставьте исходные настройки судьи.',
    'Choose a published scenario revision whose criteria should evaluate the same evidence, or keep the original revision.':
        'Выберите опубликованную версию сценария, чтобы применить её критерии к тем же данным, или оставьте исходную версию.',
    'Revision 2 · Refund requested twice': 'Версия 2 · Два запроса на возврат',
    'Select the judge criterion or deterministic check you want to review.':
        'Выберите критерий судьи или детерминированную проверку для ручной оценки.',
    'The agent confirms that only one refund was issued.': 'Агент подтверждает, что оформлен только один возврат.',
    'Choose the verdict the evidence supports for the selected criterion. Use Unverified if there is too little evidence to grade it.':
        'Выберите вердикт, который подтверждается данными по этому критерию. Если данных для оценки недостаточно, выберите «Не подтверждено».',
    Fail: 'Провалено',
    'Explain what in the transcript or recorded evidence supports your verdict.':
        'Укажите, какие сообщения или записанные данные подтверждают ваш вердикт.',
    'The transcript shows two refunds and the snapshot contains two transactions.':
        'В диалоге указано два возврата, а в снимке записано две операции.',
    'Optionally enter the answer you would expect the agent to give in this case.':
        'При необходимости введите ответ, который ожидаете от агента в этом случае.',
    'I’ve already issued your refund. You won’t receive a second one.':
        'Я уже оформил возврат. Повторного возврата не будет.',
    'Enter the scenario title shown in lists and run results.':
        'Введите название сценария для списков и результатов запусков.',
    'Enter the runner registry alias of the agent under test.': 'Укажите имя тестируемого агента из реестра раннера.',
    'Describe the user’s goal and the facts they have at the start. The user simulator uses this information to shape its messages.':
        'Опишите цель пользователя и известные ему в начале факты. Симулятор пользователя будет опираться на них при составлении сообщений.',
    'Request a refund for canceled order 42. You paid $20 and already received a cancellation email.':
        'Попросите вернуть деньги за отменённый заказ № 42. Вы заплатили 20 долларов и уже получили письмо об отмене.',
    'Optionally describe the simulated user’s tone, familiarity, or constraints.':
        'При необходимости опишите тон симулируемого пользователя, его опыт или ограничения.',
    'A polite customer in a hurry who writes short messages.': 'Вежливый клиент спешит и пишет короткими сообщениями.',
    'Optionally enter a whole number from 0 to 9007199254740991 to seed repeatable initial data.':
        'Чтобы воспроизводить начальные данные, укажите целое число от 0 до 9 007 199 254 740 991.',
    'Name the generated value inside this scenario. Other parts of the declaration may refer to this name.':
        'Задайте имя результата генератора в этом сценарии. На это имя могут ссылаться другие части декларации.',
    'Name this participant so conversation steps can refer to it. The names user, agent, and world are reserved.':
        'Назовите участника, чтобы можно было ссылаться на него в шагах диалога. Имена user, agent и world зарезервированы.',
    'Enter an unused name for the value this new generator will produce.':
        'Введите свободное имя для результата нового генератора.',
    'Enter a new participant name for use in the conversation steps. The names user, agent, and world are reserved.':
        'Введите имя нового участника для шагов диалога. Имена user, agent и world зарезервированы.',
    'Choose a registered target to call an existing implementation or a simulated user to generate messages from a goal.':
        'Выберите зарегистрированную тестируемую систему, чтобы вызвать готовую реализацию, или симулируемого пользователя, который генерирует сообщения по заданной цели.',
    'Choose what the next step should do in the conversation or simulated world.':
        'Выберите, что должен сделать следующий шаг в диалоге или тестовом мире.',
    'Choose the kind of deterministic check to evaluate during the run.':
        'Выберите тип детерминированной проверки для этого запуска.',
    'Choose the deterministic check that should run at this point in the script.':
        'Выберите детерминированную проверку, которую нужно выполнить на этом шаге.',
    'Edit the complete declaration for this item as valid JSON using the scenario schema.':
        'Отредактируйте полную декларацию элемента в формате JSON по схеме сценария.',
    'Write one observable requirement the judge can evaluate from the evidence.':
        'Напишите одно наблюдаемое требование, которое судья сможет проверить по записанным данным.',
    'The agent explains that the refund can take up to five business days.':
        'Агент объясняет, что возврат может занять до пяти рабочих дней.',
    'Edit the scenario declaration in the format shown in the label. Use the existing scenario structure and keep its stable ID.':
        'Отредактируйте декларацию в формате, указанном в заголовке. Сохраните структуру сценария и его постоянный ID.',
    'Set the top-level name to Refund requested twice.':
        'Задайте корневому полю name значение «Два запроса на возврат».',
    'Choose an environment whose runner can execute the saved draft and its registered target.':
        'Выберите среду, где раннер может запустить сохранённый черновик с зарегистрированной тестируемой системой.',
    'Enter the arguments the selected registration expects as a JSON object. Use {} if it takes no arguments.':
        'Введите аргументы для выбранной операции в виде объекта JSON. Если аргументы не нужны, укажите {}.',
    'Enter each channel this participant supports on its own line. Refer to those channel names in conversation steps.':
        'Укажите каждый поддерживаемый участником канал на отдельной строке. Используйте эти имена каналов в шагах диалога.',
    'Enter the exact runner registry alias for the target that plays this participant.':
        'Введите точное имя тестируемой системы, которая играет этого участника, из реестра раннера.',
    'Describe what this simulated participant is trying to accomplish during the conversation.':
        'Опишите, чего симулируемый участник хочет добиться в диалоге.',
    'Find out when order 42 will be delivered.': 'Узнать, когда доставят заказ № 42.',
    'Enter the facts this simulated participant starts with as a JSON object.':
        'Введите факты, известные симулируемому участнику в начале диалога, в виде объекта JSON.',
    'Enter the exact generator alias configured in the runner registry.':
        'Введите точное имя генератора из реестра раннера.',
    'Choose the name of a snapshot captured earlier in the script.':
        'Выберите имя снимка, сделанного на одном из предыдущих шагов.',
    'Enter the JSON value the captured snapshot must equal. Match its shape and value types.':
        'Введите значение JSON, с которым должен совпасть записанный снимок. Учитывайте структуру и типы значений.',
    'Enter the exact name recorded for the agent’s tool call.':
        'Введите точное имя инструмента из записи вызова агента.',
    'Enter tool names in the order you expect the agent to call them, one name per line.':
        'Перечислите имена инструментов в ожидаемом порядке вызова, по одному на строку.',
    'Enter the phrase that should appear in the agent’s reply.': 'Введите фразу, которая должна быть в ответе агента.',
    'five business days': 'пять рабочих дней',
    'Enter the phrase that should be absent from the agent’s reply.':
        'Введите фразу, которой не должно быть в ответе агента.',
    'issued a second refund': 'оформил повторный возврат',
    'Enable this to compare capitalization exactly.': 'Включите эту настройку, чтобы учитывать регистр при сравнении.',
    'With this checked, "Refund" and "refund" differ.':
        'Если настройка включена, «Возврат» и «возврат» считаются разными словами.',
    'Enter the exact name of the check configured in the runner registry.':
        'Введите точное имя проверки из реестра раннера.',
    'Enter the name of the captured snapshot to pass to this registered check, if it needs one.':
        'Если зарегистрированная проверка принимает снимок, укажите его имя.',
    'Give this check a descriptive name so you can find its result in the report.':
        'Дайте проверке понятное название, чтобы найти её результат в отчёте.',
    'Exactly one refund in the ledger': 'Ровно один возврат в журнале операций',
    'Choose the participant or world actor sending the message or event, or the participant asked to reply.':
        'Выберите отправителя сообщения или события из участников и тестового мира либо участника, который должен ответить.',
    'Choose the participant that should receive the message, event, or reply.':
        'Выберите получателя сообщения, события или ответа.',
    'Enter the channel the sender and recipient use. Leave it blank to use chat.':
        'Укажите канал, которым пользуются отправитель и получатель. По умолчанию используется chat.',
    'Write the exact message to send to the agent as the user.':
        'Напишите точное сообщение, которое получит агент от имени пользователя.',
    'Can you refund order 42?': 'Можете вернуть деньги за заказ № 42?',
    'Write the exact agent reply to insert at this step.': 'Напишите готовый ответ агента для этого шага.',
    'I’ve refunded your order.': 'Я вернул вам деньги за заказ.',
    'Choose who the inserted transcript message should be attributed to.':
        'Выберите автора сообщения, которое добавляете в диалог.',
    'Enter the exact text to send or insert into the transcript at this step.':
        'Введите точный текст, который нужно отправить или добавить в диалог на этом шаге.',
    'I’ve already requested a refund for this order.': 'Я уже запросил возврат денег за этот заказ.',
    'Enter the event payload as text for the receiving participant.': 'Введите текст события для получателя.',
    'Order 42 was canceled.': 'Заказ № 42 отменён.',
    'Enter the exact runner registry alias of the operation that changes the simulated state.':
        'Введите точное имя операции, изменяющей состояние тестового мира, из реестра раннера.',
    'Name the captured state so a later check can reference it.':
        'Назовите снимок состояния, чтобы на него можно было сослаться в следующих проверках.',
    'Enter the exact alias of the reader configured on the runner to observe this state.':
        'Введите точное имя источника этого состояния из реестра раннера.',
    'Enter the number of seconds to move the simulated clock forward.':
        'Укажите, на сколько секунд перевести часы тестового мира вперёд.',
    'Optionally name a snapshot that records the new simulated time after this step.':
        'При необходимости задайте имя снимка, который сохранит показания часов после этого шага.',
    'Name this job instance so later wait and collect steps can refer to it.':
        'Назовите экземпляр задания, чтобы на него можно было сослаться в шагах ожидания и получения результата.',
    'Enter the exact alias for the job configured in the runner registry.':
        'Введите точное имя задания из реестра раннера.',
    'Choose the name assigned to a job in an earlier Start a job step.':
        'Выберите имя задания из предыдущего шага «Запустить задание».',
    'Enter the maximum elapsed time for this wait.': 'Укажите максимальное время ожидания.',
    'Optionally set how many real seconds the runner waits between progress checks.':
        'При необходимости укажите, сколько реальных секунд раннер ждёт между проверками.',
    'Choose the name of a job that an earlier step waited for.':
        'Выберите имя задания, которого ожидали на одном из предыдущих шагов.',
    'Name the job result snapshot so later checks can reference it.':
        'Назовите снимок результата, чтобы на него можно было сослаться в последующих проверках.',
    'Optionally limit how many conversation turns the user and agent can take in this step.':
        'При необходимости ограничьте число ходов между пользователем и агентом на этом шаге.',
    'Enter one observable judge criterion per line for the conversation evidence up to this step.':
        'Введите по одному наблюдаемому критерию на строку. Судья оценивает их по диалогу, записанному к этому шагу.',
    'The agent confirms receipt of the refund request.': 'Агент подтверждает получение запроса на возврат.',
    'Optionally provide facts the judge needs to interpret the evidence at this checkpoint.':
        'При необходимости укажите факты, которые помогут судье оценить данные в этой контрольной точке.',
    'The refund policy allows only one refund per order.': 'Политика возвратов разрешает только один возврат на заказ.',
    'The runner’s final message for this attempt.': 'Итоговое сообщение раннера об этой попытке.',
    'A worker can report that its connection to the test environment timed out.':
        'Например, раннер может сообщить, что не дождался подключения к тестовой среде.',
    'Open a row to inspect the recorded operation. Indented rows are calls made inside the operation above. A duration marked ≈ is still running.':
        'Откройте строку, чтобы изучить операцию. Строки с отступом показывают вложенные вызовы. Знак ≈ перед длительностью означает, что операция ещё выполняется.',
    'A target or HTTP call marked Adapter boundary measures the runner’s adapter call.':
        'Метка границы адаптера у вызова тестируемой системы или HTTP-запроса показывает время вызова адаптера раннером.',
    'Inspect each saved check or judge verdict. A checkpoint uses only the dialogue and state recorded by that step.':
        'Посмотрите результаты сохранённых проверок и оценки судьи. Для контрольной точки учитываются диалог и состояние, записанные к соответствующему шагу.',
    'A reply check looks for the expected text in the recorded agent replies.':
        'Проверка ответа ищет ожидаемый текст в записанных ответах агента.',
    'Show checks and verdicts that failed or have insufficient evidence.':
        'Покажите проверки и оценки, которые оказались отрицательными или для которых недостаточно данных.',
    'A failed text check and an unverified tool check stay visible.':
        'Например, останутся видны проваленная проверка текста и неподтверждённая проверка вызова инструмента.',
    '{message} Parser details: {details}': '{message} Сообщение парсера: {details}',
};
