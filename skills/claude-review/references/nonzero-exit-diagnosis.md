# Existing routed procedures

### diagnose-claude-review-nonzero-exit

> Original trigger/description: Диагностировать nonzero_exit/exit1 штатного claude-review без сырых stderr, приватных сессий, смены модели или ложного принятия ревью; fixed failure_category и честный unknown.

## When to Use
Штатный внешний Claude review-runner завершился до публикации заключения; receipt содержит nonzero_exit, а причина не сохранена или классифицирована как unknown.

## Procedure
1. Прочитать claude-review skill, failure metadata и поддерживаемые флаги установленного CLI. Сохранить пакет, requested model/effort и receipt; не повторять неизменённый вызов.
2. Использовать штатный read-only resolver. Если необходима правка глобального runner вне исходного scope, получить отдельное разрешение; сохранять только фиксированную безопасную категорию, не raw provider output.
3. Перед правкой сохранить runner и тесты. Независимый tests-only автор проверяет настоящий subprocess с fake CLI: frozen-baseline RED, тот же тестовый revision GREEN, отсутствие утечки и сохранение failure/no-publication поведения.
4. После affected checks выполнить только обоснованный разрешённый повтор через тот же штатный runner с прежними model/effort и новым output path.
5. Unknown означает отсутствие распознанного маркера, а не отсутствие ошибки авторизации. При разрешённой диагностике штатный claude auth status можно проверить с stdin/stdout/stderr в DEVNULL и коротким timeout; exit0 не доказывает доступ к модели, квоту или серверную валидность токена.
6. Провести независимое ревью правки. Если причина остаётся неизвестной, прекратить повторы и явно оставить внешнюю review-группу incomplete; обозначить недостающую конкретную ошибку и необходимую отдельную authority для безопасного получения.

## Pitfalls
- Не считать успешный auth status доказательством исправности внешнего review-route.
- Не добавлять маркеры наугад после unknown и не читать приватные Claude transcripts/credentials.
- Категория эвристическая и не должна становиться маршрутизирующим или acceptance gate.
- Native reviewer acceptance не закрывает отсутствующий обязательный внешний lane.
- stdin_io_error может обходить классификацию nonzero_exit: проверять оба пути раннего raise и завершение pipe-reader потоков. Сохранять исходную ошибку; не давать разбору malformed result замаскировать её.
- Для fake-CLI RED использовать пакет больше pipe buffer и выход до чтения stdin; RED должен быть отсутствием безопасной категории, а не неожиданным таймингом. Межпоточные ошибки framing/stdin могут конкурировать — не выдавать один порядок за универсальный.
- После обоснованного повтора с категорией unknown остановить автоповторы. Владелец может локально диагностировать тот же CLI с коротким несекретным вводом и прежними model/effort/изоляцией; это не сокращённое ревью, успех не доказывает проблему размера исходного пакета. Агенту передаётся только обезличенная причина, не сырые логи.
## Verification
1. Failure metadata содержит только фиксированный diagnostic token; raw sentinels отсутствуют в stdout/stderr/artifacts.
2. Ошибка по-прежнему возвращает nonzero и не публикует review; успех не получает failure_category.
3. Сохранены исходные packet/output hashes и каждый failure receipt; skipped/failed review не назван passed.
4. При stdin_io_error измерить исходный packet и привязать SHA256 к receipt. Claude Code 2.1.310 отвергает большой plain stdin сообщением «piped stdin input exceeds 10MB». Подтверждённый случай: 15 794 144 байта, exit1 до stdout; это закрывает stdin runner и маскируется unknown.
5. Не считать stream-json универсальным исправлением: в диагностике полный идентичный текст обошёл 10MB text-stdin, но получил Prompt is too long. Отдельно доказать transport smoke небольшим пакетом через неизменённый штатный runner; результат smoke не является code-review acceptance.
6. Для переполненного full-packet предложить владельцу согласованную декомпозицию с полным покрытием исходников/diff/межобластных контрактов и одинаковыми байтами для reviewers каждой группы. Не усекать пакет, не заменять код хешами и не включать Read в tools-off route автоматически.
