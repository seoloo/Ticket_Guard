"""Suite 실행 · 소요 시간 · 합격 기준과 최종 상태 계산"""
import time
from collections.abc import Callable
from dataclasses import replace

from ticket_guard_qa.domain.enums import RunStatus, SuiteOutcome
from ticket_guard_qa.domain.models import RunSummary, SuiteResult
from ticket_guard_qa.domain.pass_criteria import evaluate_pass_criteria
from ticket_guard_qa.test_runs.run_cancellation import RunCancelledError
from ticket_guard_qa.test_suites.suite_interface import QaSuite, SuiteContext
from ticket_guard_qa.test_suites.suite_registry import get_suite


def decide_run_status(summary: RunSummary, is_cancelled: bool) -> RunStatus:
    if is_cancelled:
        return RunStatus.CANCELLED
    suite_outcomes = {result.outcome for result in summary.suite_results}
    if SuiteOutcome.ERROR in suite_outcomes:
        return RunStatus.ERROR
    has_failed_criterion = any(result.is_passed is False for result in summary.criterion_results)
    if SuiteOutcome.FAILED in suite_outcomes or has_failed_criterion:
        return RunStatus.FAILED
    return RunStatus.PASSED


def run_one_suite(suite: QaSuite, context: SuiteContext) -> SuiteResult:
    """실제 소요 시간 기록 · 다음 Live Run 예상 시간 보정"""
    started_at = time.monotonic()
    try:
        result = suite.run(context)
    except NotImplementedError as error:
        result = SuiteResult(suite.suite_name, SuiteOutcome.SKIPPED, message=str(error))  # 실패 아님
    except RunCancelledError:
        result = SuiteResult(suite.suite_name, SuiteOutcome.SKIPPED, message="Run 중지로 중단")  # Run 상태 = CANCELLED
    except Exception as error:  # noqa: BLE001 · 한 묶음 오류가 실행 전체를 멈추지 않게
        result = SuiteResult(suite.suite_name, SuiteOutcome.ERROR, message=f"{type(error).__name__}: {error}")
    return replace(result, duration_sec=round(time.monotonic() - started_at, 1))


def execute_suites(
    context: SuiteContext, results: list[SuiteResult], is_cancelled: Callable[[], bool],
) -> None:
    for suite_name in context.run_config.suite_names:
        if is_cancelled():
            break
        suite = get_suite(suite_name)
        context.report_progress(f"{suite.title} 시작", suite_name=suite.suite_name)
        results.append(run_one_suite(suite, context))


def evaluate_run(summary: RunSummary, is_cancelled: Callable[[], bool]) -> None:
    measured_metrics = {
        name: value for result in summary.suite_results for name, value in result.metrics.items()
    }
    summary.criterion_results = evaluate_pass_criteria(measured_metrics)
    summary.status = decide_run_status(summary, is_cancelled())
