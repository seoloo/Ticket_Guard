"""
[홍석환]

TicketGuard 실험 데이터 시각화 (단일 파일).

설치: pip install matplotlib numpy
실행: python ticketguard_visualization.py --input "매크로봇 실험 결과-20261127T140535Z-1-001.zip"
옵션: --output figures --font "C:/Windows/Fonts/malgun.ttf"

입력 ZIP의 booking-flow.csv만 실험 집계에 사용한다.
청크는 개수·크기·SHA-256 검증 후 복원한다.
이상 그래프는 실제 서버 정책 사건과 확정 수신 빈도를 표시한다.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np

BLUE, GREEN, ORANGE, RED = "#287da5", "#51a9a2", "#e19a43", "#c65c62"


def timestamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def p95(values):
    values = sorted(values)
    return values[math.ceil(0.95 * len(values)) - 1] if values else float("nan")


def set_font(custom=None):
    candidates = [custom] if custom else [
        "C:/Windows/Fonts/malgun.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    ]
    for name in candidates:
        if name and Path(name).exists():
            font_manager.fontManager.addfont(name)
            plt.rcParams["font.family"] = font_manager.FontProperties(fname=name).get_name()
            break
    else:
        raise FileNotFoundError("한글 폰트를 --font 옵션으로 지정하세요.")
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.unicode_minus": False,
                         "text.color": "#17384f", "axes.labelcolor": "#40576c"})


def read_events(archive):
    """원본 이벤트 중복 제거 및 capture_chunk 복원."""
    with ZipFile(archive) as z:
        def member(basename):
            names = [n for n in z.namelist() if n.rsplit("/", 1)[-1] == basename]
            if len(names) != 1:
                raise ValueError(f"파일을 유일하게 찾을 수 없음: {basename}")
            return z.read(names[0])
        metadata = json.loads(member("identifiers.json"))
        rows = list(csv.DictReader(io.StringIO(member("booking-flow.csv").decode("utf-8-sig"))))
    unique, chunks = {}, defaultdict(list)
    for row in rows:
        event = json.loads(row["event"])
        ident = event["eventId"]
        if ident in unique and unique[ident] != event:
            raise ValueError(f"동일 eventId의 내용 충돌: {ident}")
        unique[ident] = event
    events = []
    for event in unique.values():
        if event["eventType"] == "capture_chunk":
            chunks[event["details"]["recordId"]].append(event["details"])
        else:
            events.append(event)
    for ident, pieces in chunks.items():
        first = pieces[0]
        if len({(d["count"], d["totalBytes"], d["sha256"]) for d in pieces}) != 1:
            raise ValueError(f"청크 메타데이터 충돌: {ident}")
        indexed = {d["index"]: d for d in pieces}
        if len(indexed) != len(pieces) or set(indexed) != set(range(first["count"])):
            raise ValueError(f"청크 누락 또는 중복: {ident}")
        raw = b"".join(base64.b64decode(indexed[i]["data"], validate=True) for i in range(first["count"]))
        if len(raw) != first["totalBytes"] or hashlib.sha256(raw).hexdigest() != first["sha256"]:
            raise ValueError(f"청크 길이·해시 불일치: {ident}")
        events.append(json.loads(raw))
    result = {}
    for event in events:
        ident = event["eventId"]
        if ident in result and result[ident] != event:
            raise ValueError(f"복원 후 eventId 충돌: {ident}")
        result[ident] = event
    return list(result.values()), metadata


def save(fig, output, name):
    fig.tight_layout(pad=1.6)
    fig.savefig(output / f"{name}.png", dpi=180, bbox_inches="tight")
    plt.close(fig)


def flow(events, output):
    server = [e for e in events if e.get("source") == "server"]
    specs = [("예매 시작", {"queue_enter", "queue_register"}),
             ("입장 허용", {"queue_admitted"}), ("보안문자 통과", {"captcha_success"}),
             ("확정 요청", {"booking_confirm_request"}), ("구매 성공", {"booking_confirm_success"})]
    counts = [len({e["bookingAttemptId"] for e in server
                   if e["eventType"] in kinds and e.get("bookingAttemptId")}) for _, kinds in specs]
    fig, ax = plt.subplots(figsize=(10, 4))
    ax.barh([s[0] for s in specs][::-1], counts[::-1], color=BLUE)
    for i, n in enumerate(counts[::-1]):
        ax.text(n + 0.4, i, str(n), va="center")
    ax.set(xlabel="고유 예매 시도 수", title="#flow · 단계별 진입", xlim=(0, max(counts, default=1) * 1.15 + 1))
    save(fig, output, "01_flow_stages")
    by_user = defaultdict(list)
    for e in server:
        if e["eventType"] == "booking_confirm_request":
            by_user[e["userId"]].append(e)
    successful = {e["userId"] for e in server if e["eventType"] == "booking_confirm_success"}
    recovered = sum(u in successful and len(v) > 1 for u, v in by_user.items())
    first = sum(u in successful and len(v) == 1 for u, v in by_user.items())
    incomplete = sum(u not in successful for u in by_user)
    fig, ax = plt.subplots(figsize=(9, 3.5))
    ax.bar(["첫 확정 성공", "재시도 후 성공", "최종 미성공"], [first, recovered, incomplete], color=[BLUE, GREEN, RED])
    ax.set(ylabel="계정 수", title=f"#flow · 구매 회복 (확정 참여 {len(by_user)}계정)")
    save(fig, output, "02_flow_recovery")
    return dict(stage_attempts=dict(zip([s[0] for s in specs], counts)),
                first_success=first, recovered=recovered, final_unsuccessful=incomplete)


def network(events, metadata, output):
    observations = {}
    for e in events:
        if e["eventType"] != "server_request" or e.get("source") != "server":
            continue
        d = e["details"]
        ident = d["requestId"]
        row = (timestamp(e["occurredAt"]), d["response"]["status"], d.get("timing", {}).get("headersReadyMs"))
        if ident in observations and observations[ident] != row:
            raise ValueError(f"동일 요청 ID의 관측 충돌: {ident}")
        observations[ident] = row
    rows = list(observations.values())
    codes = Counter(str(r[1]) for r in rows)
    measured = [r[2] for r in rows if isinstance(r[2], (int, float)) and math.isfinite(r[2]) and r[2] >= 0]
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.7))
    keys = sorted(codes)
    axes[0].bar(keys, [codes[k] for k in keys], color=BLUE)
    axes[0].set(xlabel="HTTP 상태 코드", ylabel="요청 수", title=f"#network · {len(rows)}요청")
    axes[1].hist(np.array(measured) / 1000, bins=20, color=ORANGE, edgecolor="white")
    axes[1].set(xlabel="서버 헤더 준비 시간 (초)", ylabel="표본 수", title=f"N={len(measured)} / p95={p95(measured)/1000:.3f}초")
    save(fig, output, "03_network_status_latency")
    start, end = timestamp(metadata["start"]), timestamp(metadata["end"])
    buckets = defaultdict(list)
    for row in rows:
        buckets[math.floor((row[0] - start) / 5)].append(row)
    x = np.arange(math.ceil((end - start) / 5))
    n = [len(buckets[i]) if buckets[i] else np.nan for i in x]
    latency = [p95([r[2] for r in buckets[i] if isinstance(r[2], (int, float)) and math.isfinite(r[2]) and r[2] >= 0]) / 1000 for i in x]
    fig, axes = plt.subplots(2, 1, figsize=(10, 4.5), sharex=True)
    axes[0].bar(x * 5, n, width=4, color=BLUE)
    axes[0].set_ylabel("관측 요청 / 5초")
    axes[1].plot(x * 5, latency, "o-", color=ORANGE, markersize=3)
    axes[1].set(xlabel="실험 시작 후 경과 (초)", ylabel="헤더 준비 p95 (초)")
    axes[0].set_title("#network · 시간별 관측량과 지연 (미관측 구간은 공백)")
    save(fig, output, "04_network_timeline")
    return dict(requests=len(rows), status=dict(codes), headers_p95_ms=p95(measured))


def anomaly(events, output):
    kinds = ["prevention_evaluated", "prevention_detected", "prevention_applied", "prevention_rejected"]
    counts = Counter(e["eventType"] for e in events if e.get("source") == "server")
    fig, ax = plt.subplots(figsize=(9, 3.5))
    values = [counts[k] for k in kinds]
    ax.bar(["정책 평가", "위반 탐지", "제한 적용", "제한 중 거절"], values, color=[BLUE, ORANGE, RED, RED])
    for i, n in enumerate(values):
        ax.text(i, n + max(values, default=1) * .02, str(n), ha="center")
    ax.set(ylabel="관측 정책 이벤트 수", title="#anomaly · 실제 서버 정책 사건")
    save(fig, output, "05_anomaly_policy")
    groups = defaultdict(dict)
    for e in events:
        if e.get("source") != "server" or e["eventType"] != "ticketing_action_received":
            continue
        d = e["details"]
        if d.get("action") != "confirm" or d.get("contextKnown") is not True:
            continue
        scope = (e.get("userId"), e.get("bookingAttemptId"), e.get("showId"), e.get("scheduleId"), e.get("isSimulation"))
        req = d.get("observationRequestId")
        if not all(scope[:4]) or type(scope[4]) is not bool or not req:
            continue
        groups[scope][req] = timestamp(e["occurredAt"])
    maxima, hits = [], 0
    for group in groups.values():
        times = sorted(group.values())
        window_sizes = [sum(t - 3 <= s <= t for s in times) for t in times]
        maxima.append(max(window_sizes, default=0))
        hits += sum(n >= 10 for n in window_sizes)
    hist = Counter(maxima)
    fig, ax = plt.subplots(figsize=(9, 3.5))
    keys = sorted(hist)
    ax.bar([str(k) for k in keys], [hist[k] for k in keys], color=BLUE)
    ax.set(xlabel="동일 시도의 3초 내 최대 확정 수신 수", ylabel="예매 시도 수", title=f"#anomaly · E1 기본 조건 재계산 (3초 10회), 신호 {hits}건")
    save(fig, output, "06_anomaly_confirm_frequency")
    return dict(server_policy={k: counts[k] for k in kinds}, early_default_signals=hits)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("ticketguard_figures"))
    parser.add_argument("--font", type=str)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    set_font(args.font)
    events, metadata = read_events(args.input)
    summary = {"runId": metadata["runId"], "logical_events": len(events),
               "flow": flow(events, args.output),
               "network": network(events, metadata, args.output),
               "anomaly": anomaly(events, args.output)}
    (args.output / "metrics.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"시각화 완료: {args.output.resolve()} (PNG 6개 + 집계 JSON)")


if __name__ == "__main__":
    main()
