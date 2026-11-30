// 1번: Compass의 ticketguard_qa 연결에서 실행합니다.
// Run ID만 변경하세요. DB에는 쓰지 않고 로컬에 조회 조건을 저장합니다.
(() => {
  const fs = require("fs");
  const path = require("path");
  const runId = "run-20261127-080252-911a";

  const run = db.getSiblingDB("ticketguard_qa").runs.findOne(
    { _id: runId },
    {
      _id: 1,
      target_kind: 1,
      started_at: 1,
      finished_at: 1,
      "run_config.suite_names": 1,
      "suite_results.suite_name": 1,
      "suite_results.outcome": 1,
      "suite_results.metrics": 1
    }
  );

  if (!run) {
    throw new Error("Run을 찾을 수 없습니다. QA 연결과 Run ID를 확인하세요.");
  }
  if (!run.finished_at) throw new Error("아직 종료되지 않은 Run입니다.");

  const result = (run.suite_results || []).find(
    item => item.suite_name === "booking_flow"
  );
  if (!result) throw new Error("이 Run에는 예매 흐름 테스트 결과가 없습니다.");
  if (run.target_kind && String(run.target_kind).toLowerCase() !== "live") {
    throw new Error("Live Run이 아닙니다. Mock 실행은 운영 이벤트를 생성하지 않습니다.");
  }

  const start = new Date(run.started_at);
  const end = new Date(run.finished_at);
  if (!Number.isFinite(start.getTime()) || !Number.isFinite(end.getTime()) || start > end) {
    throw new Error("Run의 시작·종료 시각이 올바르지 않습니다.");
  }

  const base = path.join(require("os").homedir(), "qa-export");
  const dir = path.join(base, runId);
  fs.mkdirSync(dir, { recursive: true });

  const context = {
    runId,
    dir,
    start: start.toISOString(),
    end: end.toISOString(),
    source: "aws-staging-v1",
    topic: "ticketguard.events.v1",
    suiteNames: run.run_config?.suite_names || [],
    attribution: "run_time_and_qa_user_candidates"
  };

  const file = path.join(base, "booking-flow-context.json");
  fs.writeFileSync(file, JSON.stringify(context, null, 2), "utf8");
  printjson({ ...context, outcome: result.outcome, metrics: result.metrics });
  if (context.suiteNames.some(name => name !== "booking_flow")) {
    print("주의: 여러 Suite를 실행한 Run입니다. 다른 Suite의 이벤트가 포함될 수 있습니다.");
  }
  print("Run 정보 저장 완료: " + file);
  print("같은 컴퓨터의 ticketguard_raw 연결에서 2번을 실행하세요.");
})();
