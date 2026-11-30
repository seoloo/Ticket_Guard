// 2번: 같은 컴퓨터의 Compass ticketguard_raw 연결에서 실행합니다.
// Run ID와 개별 사용자·예매 시도 ID를 다시 입력하지 않습니다.
// DB 읽기 전용. 같은 이름의 로컬 출력 파일은 재실행 시 덮어씁니다.
// 시간·시험 계정으로 식별자를 발견하므로 정확한 Run 귀속을 보장하지 않습니다.
// 청크는 재조립하지 않습니다. 조회 완료는 파이프라인 처리 완료를 뜻하지 않습니다.
(() => {
  const fs = require("fs");
  const path = require("path");
  const Buffer = require("buffer").Buffer;

  const contextFile = path.join(
    require("os").homedir(), "qa-export", "booking-flow-context.json"
  );
  if (!fs.existsSync(contextFile)) {
    throw new Error("Run 정보 파일이 없습니다. QA 연결에서 1번을 먼저 실행하세요.");
  }
  const ctx = JSON.parse(fs.readFileSync(contextFile, "utf8"));
  const startMs = Date.parse(ctx.start || ctx.startedAt);
  const endMs = Date.parse(ctx.end || ctx.finishedAt);
  if (!ctx.runId || !ctx.dir || !Number.isFinite(startMs) ||
      !Number.isFinite(endMs) || startMs > endMs) {
    throw new Error("저장된 Run 정보가 올바르지 않습니다.");
  }

  const raw = db.getSiblingDB("ticketguard_raw");
  raw.runCommand({ ping: 1 });
  const cutoffMs = Date.now();
  const collections = [
    "auth_events", "behavior_events", "booking_events", "http_events",
    "performance_events", "browser_errors", "collector_events", "raw_chunks",
    "unclassified_events"
  ];
  const sourceFilter = {
    source: ctx.source || "aws-staging-v1",
    topic: ctx.topic || "ticketguard.events.v1"
  };
  const users = new Set();
  const attempts = new Set();
  const eventIds = new Set();
  const transportIds = new Set();
  const userCounts = new Map();

  function toIso(value) {
    if (value == null) return "";
    const date = new Date(value);
    return Number.isFinite(date.getTime()) ? date.toISOString() : "";
  }

  // offset 정밀도를 유지해 문자열로 바꾸고 Date 메서드 직접 호출을 피합니다.
  function rawCursor(name, filter) {
    return raw.getCollection(name).aggregate([
      { $match: filter },
      { $set: {
        offset: { $convert: {
          input: "$offset", to: "string", onError: null, onNull: null
        } },
        timestampMs: { $convert: {
          input: "$timestampMs", to: "string", onError: null, onNull: null
        } },
        ingestedAt: { $dateToString: {
          date: "$ingestedAt", format: "%Y-%m-%dT%H:%M:%S.%LZ",
          timezone: "UTC", onNull: null
        } }
      } }
    ]);
  }

  function decode(document) {
    // 문서 전체가 아닌 Binary value만 Extended JSON으로 변환합니다.
    const binary = JSON.parse(EJSON.stringify(document.value));
    if (typeof binary?.$binary?.base64 !== "string") {
      throw new Error("value에 Base64 바이너리가 없습니다.");
    }
    const event = JSON.parse(
      Buffer.from(binary.$binary.base64, "base64").toString("utf8")
    );
    if (!event || typeof event !== "object" || Array.isArray(event)) {
      throw new Error("이벤트가 JSON 객체가 아닙니다.");
    }
    return event;
  }

  function inRun(event) {
    const time = Date.parse(event?.occurredAt);
    return Number.isFinite(time) && time >= startMs && time <= endMs;
  }
  function isQaUser(event) {
    return typeof event?.userId === "string" && /^qa-user-[0-9]{4}$/.test(event.userId);
  }
  function remember(value, set) {
    if (typeof value === "string" && value) set.add(value);
  }
  function cell(value) {
    const text = value == null ? "" : typeof value === "object"
      ? EJSON.stringify(value) : String(value);
    return '"' + text.replace(/"/g, '""') + '"';
  }

  printjson({
    runId: ctx.runId, start: toIso(startMs), end: toIso(endMs),
    collectedAt: toIso(cutoffMs), ...sourceFilter
  });

  // ① 실행 시간에 발생한 시험 계정의 연결 식별자를 자동 확보합니다.
  let discoveryScanned = 0;
  let discoveryDecodeFailures = 0;
  let firstDiscoveryError = null;
  for (const name of collections) {
    const cursor = rawCursor(name, {
      ...sourceFilter,
      ingestedAt: { $gte: new Date(startMs), $lt: new Date(cutoffMs) }
    });
    while (cursor.hasNext()) {
      const document = cursor.next();
      discoveryScanned++;
      let event;
      try {
        event = decode(document);
      } catch (error) {
        discoveryDecodeFailures++;
        if (!firstDiscoveryError) {
          firstDiscoveryError = { collection: name, documentId: document._id, error: error.message };
        }
        continue;
      }
      if (!isQaUser(event) || !inRun(event)) continue;
      remember(event.userId, users);
      remember(event.bookingAttemptId, attempts);
      remember(event.eventId, eventIds);
    }
  }
  printjson({
    discoveryScanned, discoveryDecodeFailures, firstDiscoveryError,
    discoveredUsers: users.size, discoveredAttempts: attempts.size,
    discoveredEvents: eventIds.size
  });

  const columns = [
    "runId", "collection", "linkType", "userId", "bookingAttemptId",
    "eventId", "eventType", "occurredAt", "receivedAt", "ingestedAt",
    "result", "errorCode", "eventSource", "pageInstanceId", "pageViewId",
    "showId", "scheduleId", "kafkaSource", "topic", "partition", "offset",
    "details", "event", "rawDocument"
  ];
  fs.mkdirSync(ctx.dir, { recursive: true });
  const mainFd = fs.openSync(path.join(ctx.dir, "booking-flow.csv"), "w");
  let unknownFd;
  let errorFd;
  let scannedCount = 0;
  let matchedCount = 0;
  let unknownCount = 0;
  let decodeFailures = 0;
  let serializationFailures = 0;
  let completed = false;

  try {
    unknownFd = fs.openSync(path.join(ctx.dir, "unattributed.csv"), "w");
    errorFd = fs.openSync(path.join(ctx.dir, "extraction-errors.csv"), "w");
    const header = "\uFEFF" + columns.join(",") + "\r\n";
    fs.writeSync(mainFd, header);
    fs.writeSync(unknownFd, header);
    fs.writeSync(errorFd, "\uFEFFcollection,documentId,stage,error\r\n");

    function recordError(name, document, stage, error) {
      fs.writeSync(errorFd,
        [name, document._id, stage, error.message].map(value =>
          '"' + String(value ?? "").replace(/"/g, '""') + '"'
        ).join(",") + "\r\n"
      );
    }

    // ② 시도·이벤트 ID는 발생 시간 밖의 후속 이벤트도 연결합니다.
    for (const name of collections) {
      const cursor = rawCursor(name, {
        ...sourceFilter, ingestedAt: { $lt: new Date(cutoffMs) }
      });
      let collectionCount = 0;
      while (cursor.hasNext()) {
        const document = cursor.next();
        scannedCount++;
        let event = null;
        try {
          event = decode(document);
        } catch (error) {
          decodeFailures++;
          recordError(name, document, "decode", error);
        }
        const byAttempt = typeof event?.bookingAttemptId === "string" && attempts.has(event.bookingAttemptId);
        const byEvent = typeof event?.eventId === "string" && eventIds.has(event.eventId);
        const byUserTime = users.has(event?.userId) && inRun(event);
        const matched = byAttempt || byEvent || byUserTime;
        const ingestedMs = Date.parse(document.ingestedAt);
        const unresolved = !matched && (!event || !event.userId) &&
          Number.isFinite(ingestedMs) && ingestedMs >= startMs && ingestedMs < cutoffMs;
        if (!matched && !unresolved) continue;

        const linkType = byAttempt ? "attempt_linked" : byEvent ? "event_linked"
          : byUserTime ? "user_time_candidate" : "unattributed_ingest_window";
        const row = [
          ctx.runId, name, linkType, event?.userId, event?.bookingAttemptId,
          event?.eventId, event?.eventType, event?.occurredAt, event?.receivedAt,
          document.ingestedAt, event?.result, event?.errorCode, event?.source,
          event?.pageInstanceId, event?.pageViewId, event?.showId, event?.scheduleId,
          document.source, document.topic, document.partition, document.offset,
          event?.details, event, document
        ];
        let line;
        try {
          line = row.map(cell).join(",") + "\r\n";
        } catch (error) {
          serializationFailures++;
          recordError(name, document, "serialize", error);
          continue;
        }
        // 파일 쓰기 실패는 숨기지 않고 중단합니다.
        fs.writeSync(matched ? mainFd : unknownFd, line);
        if (matched) {
          matchedCount++;
          collectionCount++;
          remember(event?.eventId, eventIds);
          if (typeof event?.userId === "string" && event.userId) {
            userCounts.set(event.userId, (userCounts.get(event.userId) || 0) + 1);
          }
          if (document.topic != null && document.partition != null && document.offset != null) {
            transportIds.add(`${document.topic}:${document.partition}:${document.offset}`);
          }
        } else {
          unknownCount++;
        }
      }
      print(name + ": 관련 이벤트 " + collectionCount + "건");
    }
    completed = true;
  } finally {
    fs.closeSync(mainFd);
    if (unknownFd !== undefined) fs.closeSync(unknownFd);
    if (errorFd !== undefined) fs.closeSync(errorFd);
    fs.writeFileSync(path.join(ctx.dir, "extraction-status.json"), JSON.stringify({
      runId: ctx.runId, completed, scannedCount, matchedCount, unknownCount,
      decodeFailures, serializationFailures, discoveryScanned,
      discoveryDecodeFailures, firstDiscoveryError,
      collectedAt: toIso(cutoffMs),
      attribution: "run_time_and_qa_user_candidates",
      pipelineCompletionVerified: false,
      chunksReassembled: false
    }, null, 2), "utf8");
  }

  fs.writeFileSync(path.join(ctx.dir, "users.csv"),
    "\uFEFFuserId,eventCount\r\n" + [...userCounts.entries()]
      .map(row => row.map(cell).join(",")).join("\r\n"), "utf8");
  Object.assign(ctx, {
    userIds: [...users], attemptIds: [...attempts], eventIds: [...eventIds],
    transportIds: [...transportIds], collectedAt: toIso(cutoffMs),
    attribution: "run_time_and_qa_user_candidates"
  });
  fs.writeFileSync(contextFile, JSON.stringify(ctx, null, 2), "utf8");
  fs.writeFileSync(path.join(ctx.dir, "identifiers.json"), JSON.stringify(ctx, null, 2), "utf8");
  printjson({
    runId: ctx.runId, scannedCount, userCount: users.size, attemptCount: attempts.size,
    extractedCount: matchedCount, unattributedCount: unknownCount,
    decodeFailureCount: decodeFailures, serializationFailureCount: serializationFailures,
    status: decodeFailures || serializationFailures
      ? "오류가 포함된 부분 결과 — extraction-errors.csv 확인"
      : matchedCount ? "조회 결과 저장 완료" : "관련 이벤트 0건",
    directory: ctx.dir
  });
})();
