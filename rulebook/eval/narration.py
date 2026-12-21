# 서술 평가 세트: 실제 플레이에서 출력 모델에 들어간 입력을 녹화하고, 같은 입력으로 다시 생성해 자동 검사
# 순서: attach(api) → 웹 게임을 평소처럼 플레이 → 녹화 파일 생김 → replay(api, "이름")으로 설정마다 비교
# 출력 코드(outputs/)는 고치지 않는다. 팀 API의 두 함수를 감싸서 입력을 저장만 한다.
import os
import re
import json
import time
from collections import Counter
import pandas as pd

from common import config as base

CASES = "narration_cases.jsonl"     # 녹화 파일 (한 줄 = 서술 요청 하나)
LOG = "narration_log.csv"           # 평가할 때마다 한 줄씩 쌓이는 기록
KINDS = {"action": "generate_action_result", "talk": "generate_from_handoff"}   # 녹화할 팀 API 함수


def place(name):                    # 파일 경로 (Colab이면 /content)
    return os.path.join(base.LOCAL, name)


STAGE = ("stage", "seconds", "load_seconds", "prompt_seconds", "decode_seconds",
         "input_tokens", "output_tokens", "done_reason")      # 모델 호출 한 번의 시간 내역


def summary(result):                # 결과에서 비교에 쓸 값만 (모델 호출마다 시간 내역 포함)
    if not isinstance(result, dict):
        return {}
    keys = ("text", "response_origin", "model_generated", "actual_model_calls", "input_tokens", "output_tokens", "seconds")
    out = {key: result.get(key) for key in keys}
    out["stages"] = [{key: row.get(key) for key in STAGE} for row in result.get("stage_metrics") or []
                     if isinstance(row, dict)]
    return out


def attach(api, path=None):         # 팀 API의 서술 함수 두 개를 감싸 입력을 녹화 (게임 동작은 그대로)
    path = path or place(CASES)
    for kind, key in KINDS.items():
        original = api.get(key)
        original = getattr(original, "original", original)   # 이미 녹화 중이면 원래 함수로 벗겨 새 코드로 다시 감쌈 (켜 둔 게임도 바로 반영)
        if not callable(original):
            continue

        def wrapper(payload, *args, _kind=kind, _original=original, **options):
            odd = []                               # JSON으로 못 옮겨 글로 바꾼 값의 종류
            try:                                   # 생성 전에 입력부터 글로 (생성 중에 바뀌지 않게)
                line = {"kind": _kind, "payload": payload, "args": list(args), "options": options}
                text = json.dumps(line, ensure_ascii=False, default=lambda o: odd.append(type(o).__name__) or repr(o))
            except Exception as error:             # 녹화가 실패해도 게임은 그대로 진행
                print("서술 녹화 실패 (게임은 계속):", repr(error)[:200])
                text = None
            began = time.perf_counter()
            result = _original(payload, *args, **options)
            wall = round(time.perf_counter() - began, 2)    # 서술 함수 전체 시간 (모델 대기·검사·고쳐 쓰기 포함)
            if text is not None:
                try:
                    line = json.loads(text)
                    line["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
                    line["odd"] = sorted(set(odd))         # 비어 있지 않으면 다시 생성할 때 입력이 달라질 수 있음
                    line["live"] = json.loads(json.dumps(summary(result), ensure_ascii=False, default=str))
                    line["live"]["wall"] = wall
                    with open(path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(line, ensure_ascii=False) + "\n")
                except Exception as error:
                    print("서술 녹화 실패 (게임은 계속):", repr(error)[:200])
            return result

        wrapper.recorded = True
        wrapper.original = original                # 다시 생성할 때는 녹화 없이 원래 함수로
        api[key] = wrapper
    print("서술 입력 녹화 중:", path)


def load(path=None):                # 녹화 파일 → 케이스 목록 (번호 붙임)
    path = path or place(CASES)
    rows = []
    if not os.path.exists(path):
        print("아직 녹화된 서술이 없어요:", path)
        print("  게임 화면에서 NPC와 대화하거나 행동해 서술이 한 번 이상 나온 뒤 다시 실행하세요.")
        return rows
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if line.strip():
                row = json.loads(line)
                row["id"] = n
                rows.append(row)
    return rows


def cast():                         # 시나리오 데이터의 인물 이름 (인물 카드 "이름 — 설명" · 일행 캐릭터)
    try:
        from game.content import Content     # 출력 런타임 폴더가 경로에 있을 때만 (웹 게임을 준비하면 있음)
    except ImportError:
        return set()
    content = Content()
    names = {name for _, name, _ in content.characters()}
    for card in content.cards.values():
        if card.get("kind") == "npc" and " — " in card.get("text", ""):
            names.add(card["text"].split(" — ")[0].strip())
    return names


def slow(rows=None, top=5):         # 녹화에서 오래 걸린 서술 → 표 (어느 단계에서 시간이 갔나)
    rows = load() if rows is None else rows
    table = []
    for row in rows:
        live = row.get("live") or {}
        stages = live.get("stages") or []
        table.append({"번호": row["id"], "종류": row["kind"],
                      "플레이어 입력": row["payload"].get("player_input", ""),
                      "걸린 초": live.get("wall"),
                      "모델 시간": round(sum(s.get("seconds") or 0 for s in stages), 2),
                      "호출 수": len(stages),
                      "단계": " → ".join(str(s.get("stage")) for s in stages),
                      "모델 올리기": round(sum(s.get("load_seconds") or 0 for s in stages), 2),
                      "입력 읽기": round(sum(s.get("prompt_seconds") or 0 for s in stages), 2),
                      "글 쓰기": round(sum(s.get("decode_seconds") or 0 for s in stages), 2),
                      "입력 토큰": sum(s.get("input_tokens") or 0 for s in stages),
                      "출력 토큰": sum(s.get("output_tokens") or 0 for s in stages),
                      "길이 끊김": any(s.get("done_reason") == "length" for s in stages),
                      "출처": live.get("response_origin")})
    frame = pd.DataFrame(table)
    if frame.empty:
        return frame
    print(f"녹화 {len(frame)}개 · 걸린 초 평균 {frame['걸린 초'].mean():.1f} / 최대 {frame['걸린 초'].max():.1f}")
    return frame.sort_values("걸린 초", ascending=False).head(top)


def people(rows):                   # 검사할 인물 이름: 시나리오 인물 + 녹화에서 화자로 나온 인물
    names = cast()
    for row in rows:
        for speaker in row["payload"].get("allowed_speakers", []):
            if isinstance(speaker, dict) and isinstance(speaker.get("name"), str) and len(speaker["name"]) >= 2:
                names.add(speaker["name"])
    return names


def check(row, result, names):      # 결과 하나 자동 검사 → 지표 dict
    text = result.get("text") or ""
    given = json.dumps(row["payload"], ensure_ascii=False) + json.dumps(row["options"], ensure_ascii=False)
    stages = result.get("stage_metrics") or []
    first = stages[0] if stages else {}
    options = first.get("request_options") or result.get("request_options") or {}
    window = options.get("num_ctx")
    limit = result.get("generation_token_limit") or 0
    tokens = first.get("input_tokens") or 0
    guard = result.get("response_guard") or {}
    codes = [issue.get("code") for issue in guard.get("warnings", []) if isinstance(issue, dict)]
    others = sorted(name for name in names if name in text and name not in given)
    codes2 = sorted(set(re.findall(r"[A-Za-z]+_[A-Za-z0-9_]+", text)))    # 서술에 새어 나온 내부 ID (armor_corner 등)
    return {"출처": result.get("response_origin"),
            "모델 생성": bool(result.get("model_generated")),
            "호출 수": result.get("actual_model_calls") or len(stages),
            "고쳐 쓰기": (result.get("actual_model_calls") or len(stages)) > 1,
            "입력 토큰": tokens,
            "잘림 위험": bool(window) and tokens + limit >= window,
            "경고": ",".join(code for code in codes if code),
            "말투 경고": "speech_register" in codes,
            "입력에 없는 인물": ",".join(others),
            "영문 ID": ",".join(codes2),
            "글자 수": len(text),
            "초": result.get("seconds") or 0}


class Sent(BaseException):          # 모델에 보내려던 메시지를 들고 빠져나오는 신호 (출력 코드의 except Exception에 안 잡히게)
    pass


def prompt(api, number, path=None):    # 녹화 한 건으로 모델에 실제 보낼 메시지를 뽑아 출력 (모델 호출 없음, 원인 확인용)
    from outputs._context import get_context
    space = get_context().namespace
    original = space["run_generation"]

    def catch(messages, *args, **options):
        raise Sent(messages)

    row = next(row for row in load(path) if row["id"] == number)
    function = api[KINDS[row["kind"]]]
    function = getattr(function, "original", function)
    space["run_generation"] = catch
    try:
        function(row["payload"], *row["args"], **row["options"])
        print("모델을 부르지 않고 끝났어요 (준비된 문장으로 답한 경우)")
        return None
    except Sent as sent:
        messages = sent.args[0]
    finally:
        space["run_generation"] = original
    for message in messages:
        print(f"===== {message['role']}")
        print(message["content"])
    return messages


def run(api, row):                  # 녹화한 입력 그대로 다시 생성 (실패하면 오류 글)
    function = api[KINDS[row["kind"]]]
    function = getattr(function, "original", function)   # 녹화 중이어도 다시 생성한 것은 녹화하지 않음
    try:
        return function(row["payload"], *row["args"], **row["options"]), ""
    except Exception as error:
        return {}, f"{type(error).__name__}: {str(error)[:200]}"


def replay(api, name, note="", path=None, only=None):    # 녹화 세트 전체 다시 생성 → 문항별 표 + 기록 한 줄
    rows = load(path)
    if only:                        # 번호 몇 개만 다시 생성 (예: only=[18, 19])
        rows = [row for row in rows if row["id"] in set(only)]
    if not rows:
        if only:
            print(f"고른 번호 {list(only)}가 지금 녹화에 없어요 (녹화는 {len(load(path))}개). 녹화 확인 셀에서 번호를 보고 고르세요")
        return None, None
    names = people(rows)
    table = []
    start = time.time()
    for row in rows:
        began = time.perf_counter()
        result, error = run(api, row)
        wall = round(time.perf_counter() - began, 2)
        item = {"번호": row["id"], "종류": row["kind"], "플레이어 입력": row["payload"].get("player_input", ""),
                "오류": error}
        if not error:
            item.update(check(row, result, names))
            item["걸린 초"] = wall
        item["출력"] = result.get("text", "")
        item["녹화 때 출력"] = (row.get("live") or {}).get("text", "")
        item["녹화와 같음"] = item["출력"] == item["녹화 때 출력"]     # 같은 입력인데 다르면 결과가 흔들림 (비교 실험 잡음)
        item["사람: 사실 틀림"] = ""        # 아래 세 칸은 사람이 0/1로 채움 (자동 검사가 못 보는 것)
        item["사람: 맞장구"] = ""
        item["사람: 어색함"] = ""
        table.append(item)
    sec = (time.time() - start) / len(rows)

    frame = pd.DataFrame(table)
    done = frame[frame["오류"] == ""]
    origins = Counter(done["출처"]) if len(done) else Counter()
    line = {"날짜": time.strftime("%Y-%m-%d %H:%M"), "이름": name, "메모": note, "케이스": len(rows),
            "오류": int((frame["오류"] != "").sum()),
            "모델 생성": int(done["모델 생성"].sum()) if len(done) else 0,
            "고쳐 쓰기": int(done["고쳐 쓰기"].sum()) if len(done) else 0,
            "잘림 위험": int(done["잘림 위험"].sum()) if len(done) else 0,
            "말투 경고": int(done["말투 경고"].sum()) if len(done) else 0,
            "입력에 없는 인물": int((done["입력에 없는 인물"] != "").sum()) if len(done) else 0,
            "영문 ID": int((done["영문 ID"] != "").sum()) if len(done) else 0,
            "녹화와 같음": int(done["녹화와 같음"].sum()) if len(done) else 0,
            "입력 토큰 최대": int(done["입력 토큰"].max()) if len(done) else 0,
            "입력 토큰 평균": round(float(done["입력 토큰"].mean()), 1) if len(done) else 0,
            "케이스당 초": round(sec, 2),
            "최대 초": round(float(done["걸린 초"].max()), 2) if len(done) else 0,
            "출처": json.dumps(dict(origins), ensure_ascii=False)}

    print(f"[서술 평가] {name}: 케이스 {line['케이스']} · 오류 {line['오류']} · 모델 생성 {line['모델 생성']}")
    print(f"  고쳐 쓰기 {line['고쳐 쓰기']} · 잘림 위험 {line['잘림 위험']} · 말투 경고 {line['말투 경고']} · "
          f"입력에 없는 인물 {line['입력에 없는 인물']} · 영문 ID {line['영문 ID']} · 녹화와 같음 {line['녹화와 같음']}")
    print(f"  입력 토큰 평균 {line['입력 토큰 평균']} / 최대 {line['입력 토큰 최대']} · 케이스당 {sec:.2f}초")
    print("  출처:", dict(origins))

    frame.to_csv(place(f"narration_{name}.csv"), index=False, encoding="utf-8-sig")
    log = place(LOG)
    old = pd.read_csv(log) if os.path.exists(log) else pd.DataFrame()
    pd.concat([old, pd.DataFrame([line])], ignore_index=True).to_csv(log, index=False, encoding="utf-8-sig")
    print("저장:", place(f"narration_{name}.csv"), "·", log)
    return line, frame
