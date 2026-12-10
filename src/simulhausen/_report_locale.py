# ruff: noqa: RUF001
"""Language catalogs for human-readable SDK reports.

English source strings are message IDs. Keep whole phrases together so a
translation can reorder fields. Machine status codes and evidence stay as data.
"""

from __future__ import annotations

from string import Formatter

REPORT_LOCALES = ("en", "ru")

_RUSSIAN = {
    # Shared labels and gate decisions.
    "Simulations": "Симуляции",
    "Scenario": "Сценарий",
    "Status": "Статус",
    "Criteria": "Критерии",
    "Turns": "Реплики",
    "Time": "Время",
    "Tools (in order)": "Инструменты по порядку",
    "Criteria and judge verdicts": "Критерии и оценки судьи",
    "Dialogue": "Диалог",
    "Summary": "Итоги",
    "Pass rate": "Доля успешных",
    "Trials": "Попытки",
    "Judge summary": "Вывод судьи",
    "Judge score": "Оценка судьи",
    "Tools": "Инструменты",
    "Agent usage": "Расход ресурсов агента",
    "Reliability": "Стабильность",
    "Metric": "Показатель",
    "Value": "Значение",
    "Script/runtime errors": "Ошибки скрипта или выполнения",
    "CI job: {url}": "Задание CI: {url}",
    "Suite gate: {status}": "Проверка набора: {status}",
    "Pytest exit code before gate: {code}": "Код выхода pytest до проверки набора: {code}",
    "Verification: {verified}/{total} cases (min_verification={minimum:g})": (
        "Проверено сценариев: {verified}/{total} (min_verification={minimum:g})"
    ),
    "Ordinary scenarios: {passed}/{verified} verified cases passed (fail_below={fail:g}, warn_below={warn:g})": (
        "Обычные сценарии: успешно {passed}/{verified} проверенных (fail_below={fail:g}, warn_below={warn:g})"
    ),
    "Required suite release unavailable (unverified)": "Выпуск обязательного набора недоступен, проверка не выполнена",
    "Incomplete pinned verification: the scheduled attempts were not executed exactly once": (
        "Проверка закреплённого набора неполная: часть запланированных попыток пропущена или выполнена повторно"
    ),
    "No scenarios verified": "Нет проверенных сценариев",
    "Verification coverage below min_verification": "Доля проверенных сценариев ниже min_verification",
    "Ordinary pass rate below fail_below": "Доля успешных обычных сценариев ниже fail_below",
    "Ordinary pass rate below warn_below": "Доля успешных обычных сценариев ниже warn_below",
    "All gate thresholds met": "Все пороги проверки набора соблюдены",
    "Critical scenario {test} / {name}: {reason}": "Критический сценарий {test} / {name}: {reason}",
    "product failure": "сбой продукта",
    "unverified": "проверка не выполнена",
    "UNVERIFIED": "НЕ ПРОВЕРЕНО",
    "Critical product failure": "Критический сбой продукта",
    "Insufficient judged attempts": "Недостаточно оценённых попыток",
    "No attempts recorded": "Нет записанных попыток",
    "Pinned attempt inventory incomplete or repeated": "Попытки из закреплённого набора пропущены или повторены",
    "Trial pass threshold met": "Достигнут порог успешных попыток",
    "Below trial pass threshold": "Доля успешных попыток ниже порога",
    "Critical case unverified": "Критический сценарий не проверен",
    "Critical case failed": "Критический сценарий завершился с ошибкой",
    "Case requires review": "Сценарий требует проверки",
    "Case {index}": "Сценарий {index}",
    "(outside pytest)": "(вне pytest)",
    "(no scenario recorded)": "(сценарий не записан)",
    "critical": "критический",
    "ordinary": "обычный",
    "Case decisions": "Решения по сценариям",
    "[attempts: {passed} PASS, {failed} FAIL, {warned} WARN, {missing} missing; "
    "trial_pass_rate={rate:g}, min_judged_fraction={minimum:g}]": (
        "[попытки: {passed} PASS, {failed} FAIL, {warned} WARN, пропущено {missing}; "
        "trial_pass_rate={rate:g}, min_judged_fraction={minimum:g}]"
    ),
    # Scenario reports.
    "{name} (trial {trial}/{total})": "{name} (попытка {trial}/{total})",
    "{total:,} tokens ({input:,} in / {output:,} out)": "{total:,} ток. (вход: {input:,} / выход: {output:,})",
    "{count} model request(s)": "запросов к модели: {count}",
    "{seconds:.1f}s": "{seconds:.1f} с",
    "Simulations: {passed}/{judged} passed ({rate:.0f}%)": "Симуляции: успешно {passed}/{judged} ({rate:.0f}%)",
    "judge score {score}/10 (threshold {threshold})": "оценка судьи {score}/10 (порог {threshold})",
    "{score}/10 (threshold {threshold})": "{score}/10 (порог {threshold})",
    "[bold]Summary:[/bold] pass rate {rate:.0f}% "
    "([green]{passed} passed[/green] / [red]{failed} failed[/red] of {judged} judged); "
    "[yellow]{warned} not verified (WARN)[/yellow] of {total} total; "
    "criteria {criteria_passed}/{criteria_total} passed ({inconclusive} inconclusive); "
    "turns {turns}; tool calls {calls} ({tools} unique); script/runtime errors {errors}; "
    "time {time:.1f}s (agent {agent:.1f}s, judge {judge:.1f}s, simulator {simulator:.1f}s)": (
        "[bold]Итоги:[/bold] доля успешных — {rate:.0f}% "
        "([green]{passed} успешно[/green] / [red]{failed} не пройдено[/red] из {judged} оценённых); "
        "[yellow]не проверено: {warned} (WARN)[/yellow] из {total}; "
        "критерии: соблюдено {criteria_passed}/{criteria_total} (без оценки: {inconclusive}); "
        "реплик: {turns}; вызовов инструментов: {calls} (разных инструментов: {tools}); ошибок выполнения: {errors}; "
        "время: {time:.1f} с (агент {agent:.1f} с, судья {judge:.1f} с, симулятор {simulator:.1f} с)"
    ),
    "agent usage {usage}": "расход ресурсов агента: {usage}",
    "Reliability over trials ({flaky} flaky)": "Стабильность по попыткам (нестабильных сценариев: {flaky})",
    "Reliability over trials": "Стабильность по попыткам",
    "{scenarios} scenario(s), {flaky} flaky": "сценариев: {scenarios}, нестабильных: {flaky}",
    "flaky": "нестабильный",
    "… (truncated)": "… (текст сокращён)",
    "Harness failure (WARN, not an agent failure)": "Сбой системы тестирования (WARN, результат агента не оценён)",
    "Script/runtime error": "Ошибка скрипта или выполнения",
    "attempt {identifier}": "попытка {identifier}",
    "Verified {verified}/{total} cases (minimum {minimum:g}). Ordinary scenarios passed {passed}/{ordinary} "
    "(FAIL below {fail:g}, WARN below {warn:g}).": (
        "Проверено сценариев: {verified}/{total} (минимум {minimum:g}). "
        "Обычные сценарии: успешно {passed}/{ordinary} (FAIL ниже {fail:g}, WARN ниже {warn:g})."
    ),
    "Simulation results": "Результаты симуляций",
    "Attempts: {passed} PASS, {failed} FAIL, {warned} WARN.": "Попытки: {passed} PASS, {failed} FAIL, {warned} WARN.",
    "{count} additional cases in the full report": "Другие сценарии в полном отчёте: {count}",
    "Scenario overview": "Обзор сценариев",
    "Detailed results": "Подробные результаты",
    "{count} turn(s)": "реплик: {count}",
    "pass^k is the chance that k trials in a row all pass (k = judged trials); 🎲 marks a flaky scenario.": (
        "pass^k — вероятность успеха в k попытках подряд (k — число оценённых попыток). "
        "🎲 отмечает нестабильный сценарий."
    ),
    "**{rate:.0f}%** (PASS {passed} / FAIL {failed} of {judged} judged)": (
        "**{rate:.0f}%** (PASS {passed} / FAIL {failed} из {judged} оценённых)"
    ),
    "⚠️ WARN (not verified)": "⚠️ WARN (не проверено)",
    "{warned} of {total}: harness failure or inconclusive criteria; not counted in the pass rate": (
        "{warned} из {total}: сбой системы тестирования или критерии без оценки. "
        "Эти сценарии исключены из расчёта доли успешных"
    ),
    "Judge criteria": "Критерии судьи",
    "{passed}/{total} passed, {inconclusive} inconclusive": "соблюдено {passed}/{total}, без оценки: {inconclusive}",
    "Dialogue turns": "Реплики в диалоге",
    "Tool calls": "Вызовы инструментов",
    "{total:.1f}s total: {agent:.1f}s in the agent, {judge:.1f}s in the judge, "
    "{simulator:.1f}s in the user simulator": (
        "{total:.1f} с всего: агент {agent:.1f} с, судья {judge:.1f} с, симулятор пользователя {simulator:.1f} с"
    ),
    "{scenarios} scenario(s) played in trials, {flaky} flaky": (
        "Сценариев в серии попыток: {scenarios}, нестабильных: {flaky}"
    ),
    # Baseline comparison.
    "{passed}/{judged} passed": "успешно {passed}/{judged}",
    "not verified": "не проверено",
    "new: {result}": "новый сценарий: {result}",
    "new": "новый сценарий",
    "removed (was {result})": "удалён (было: {result})",
    "{change} (gate {status}{reason})": "{change} (проверка набора: {status}{reason})",
    "Changed": "Изменилось",
    "Unknown provenance": "Неизвестны условия проверки",
    "scenario": "сценарий",
    "criteria": "критерии",
    "judge": "судья",
    "inputs": "входные данные",
    "Newly failing": "Начали падать",
    "Fixed": "Исправлены",
    "Pass rate fell": "Доля успешных снизилась",
    "Pass rate rose": "Доля успешных выросла",
    "Gate decision changed": "Решение по проверке изменилось",
    "New": "Новые",
    "Removed": "Удалённые",
    "Unverified": "Непроверенные",
    "Verified": "Проверенные",
    "Basis changed": "Изменились условия проверки",
    "Unchanged": "Без изменений",
    "{count} newly failing": "начали падать: {count}",
    "{count} fixed": "исправлено: {count}",
    "{count} with a lower pass rate": "со снижением доли успешных: {count}",
    "{count} with a higher pass rate": "с ростом доли успешных: {count}",
    "{count} with a gate change": "с изменённым решением по проверке: {count}",
    "{count} new": "новых: {count}",
    "{count} removed": "удалено: {count}",
    "{count} unverified": "не проверено: {count}",
    "{count} verified": "проверено: {count}",
    "{count} with a changed basis": "с изменёнными условиями проверки: {count}",
    "{count} unchanged": "без изменений: {count}",
    "no scenarios": "нет сценариев",
    "pass rate {base} -> {head}; {counts}": "доля успешных {base} -> {head}; {counts}",
    "Unknown provenance for {count} matched case(s).": (
        "Неизвестны условия проверки для {count} сопоставленных сценариев."
    ),
    "Compared with baseline": "Сравнение с базовым запуском",
    "{count} additional cases in the full comparison": "Другие сценарии в полном сравнении: {count}",
    "Simulations vs baseline": "Сравнение симуляций с базовым запуском",
    "failed criterion: {criterion}": "критерий не соблюдён: {criterion}",
    "Baseline": "Базовый запуск",
    "This run": "Текущий запуск",
    "Change": "Изменение",
    " pt": " п. п.",
    "s": " с",
    "Agent tokens": "Токены агента",
    "{count} scenario(s) unchanged.": "Сценариев без изменений: {count}.",
    # Harbor transcripts and outcomes.
    "Outcome: {status}": "Результат: {status}",
    "Checks": "Проверки",
    "(checkpoint script[{step}])": "(точка проверки script[{step}])",
    "(script[{step}])": "(шаг script[{step}])",
    "{score}/10, threshold {threshold}": "{score}/10, порог {threshold}",
    "Turns: {turns}, stop reason: `{reason}`": "Реплик: {turns}, причина остановки: `{reason}`",
    "Time: {total:.1f}s ({agent:.1f}s in the agent)": "Время: {total:.1f} с (агент: {agent:.1f} с)",
    "Error (harness)": "Сбой системы тестирования",
    "Error": "Ошибка",
    "No messages were recorded.": "Сообщения не записаны.",
    "checkpoint: script[{step}] ({kind})": "точка проверки: script[{step}] ({kind})",
    "checkpoint: script[{step}] (wait_condition: {status})": (
        "точка проверки: script[{step}] (wait_condition: {status})"
    ),
    "User": "Пользователь",
    "Agent": "Агент",
    "event": "событие",
    "(injected by the script)": "(добавлено скриптом)",
    "unknown": "без имени",
}


class _RussianFormatter(Formatter):
    _separators = str.maketrans(",.", "\u202f,")

    def format_field(self, value: object, format_spec: str) -> str:
        rendered = super().format_field(value, format_spec)
        return rendered.translate(self._separators) if isinstance(value, (int, float)) else rendered


_RUSSIAN_FORMATTER = _RussianFormatter()


class ReportMessages:
    """Format presentation text for one report without setting process-wide state."""

    def __init__(self, locale: str) -> None:
        if locale not in REPORT_LOCALES:
            raise ValueError(f"unsupported report locale {locale!r}; expected 'en' or 'ru'")
        self._catalog = _RUSSIAN if locale == "ru" else {}
        self._formatter = _RUSSIAN_FORMATTER if locale == "ru" else None

    def text(self, source: str) -> str:
        # Legacy reports may have custom reasons. Only translate known labels.
        return self._catalog.get(source, source)

    def __call__(self, source: str, **fields: object) -> str:
        message = self.text(source)
        return self._formatter.format(message, **fields) if self._formatter is not None else message.format(**fields)

    def number(self, value: int | float, spec: str) -> str:
        return self._formatter.format_field(value, spec) if self._formatter is not None else format(value, spec)
