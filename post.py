"""새는돈 자동 게시 (인스타그램 + 스레드 공식 API)

queue/posts.json 에 적힌 게시물 중 예약 시간이 지난 것을 올리고,
결과를 queue/posted.json 에 기록한다.

사용:
  python post.py            # 예약 시간이 된 게시물 올리기
  python post.py --check    # 목록 점검만 (아무것도 올리지 않음)
환경 변수:
  IG_TOKEN  인스타그램 액세스 토큰 (GitHub Secrets)
  TH_TOKEN  스레드 액세스 토큰 (GitHub Secrets)
  DRY_RUN=1 이면 실제로 올리지 않고 무엇을 올릴지만 출력
"""
import datetime as dt
import json
import os
import sys
import time

import requests

KST = dt.timezone(dt.timedelta(hours=9))
ROOT = os.path.dirname(os.path.abspath(__file__))
QUEUE = os.path.join(ROOT, "queue", "posts.json")
STATE = os.path.join(ROOT, "queue", "posted.json")
REPO = os.environ.get("GITHUB_REPOSITORY", "moneyleak-auto/saeneundon-autopost")
BRANCH = os.environ.get("GITHUB_REF_NAME", "main")
RAW = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/"
IG_HOSTS = ["https://graph.instagram.com/v23.0", "https://graph.facebook.com/v23.0"]
IG_USER_ID = os.environ.get("IG_USER_ID") or "17841451789297157"  # money.leak (개발자 화면에 표시된 ID)
TH = "https://graph.threads.net/v1.0"
DRY = os.environ.get("DRY_RUN") == "1"
MAX_LATE_HOURS = 6  # 이보다 늦어진 게시물은 올리지 않고 건너뜀 (한밤중 폭탄 게시 방지)


class ApiError(Exception):
    pass


def api(method, url, **params):
    try:
        r = requests.request(method, url, params=params if method == "GET" else None,
                             data=params if method != "GET" else None, timeout=60)
    except requests.RequestException as e:  # 오류 문구에 토큰이 찍히지 않게 정리
        msg = str(e)
        tok = params.get("access_token")
        if tok:
            msg = msg.replace(tok, "***")
        raise ApiError(f"{method} {url} 연결 실패: {msg[:200]}") from None
    try:
        body = r.json()
    except ValueError:
        body = {"raw": r.text[:300]}
    if r.status_code >= 400 or "error" in body:
        safe = {k: v for k, v in params.items() if k != "access_token"}
        raise ApiError(f"{method} {url.split('?')[0]} {safe} -> {r.status_code} {body}")
    return body


def wait_ready(base, cid, tok, field):  # noqa
    for _ in range(60):
        s = api("GET", f"{base}/{cid}", fields=field, access_token=tok).get(field)
        if s == "FINISHED":
            return
        if s in ("ERROR", "EXPIRED"):
            raise ApiError(f"container {cid} status {s}")
        time.sleep(10)
    raise ApiError(f"container {cid} not ready after 10 min")


# ---------- Instagram ----------
def ig_resolve(tok):
    """토큰 종류에 맞는 주소와 계정 ID를 찾는다 (인스타 로그인 토큰 / 페이스북 계열 토큰 모두 지원)"""
    errs = []
    try:
        r = api("GET", f"{IG_HOSTS[0]}/me", fields="user_id,username", access_token=tok)
        return IG_HOSTS[0], r["user_id"], r.get("username")
    except Exception as e:
        errs.append(str(e)[:200])
    try:
        r = api("GET", f"{IG_HOSTS[1]}/{IG_USER_ID}", fields="id,username", access_token=tok)
        return IG_HOSTS[1], r["id"], r.get("username")
    except Exception as e:
        errs.append(str(e)[:200])
    raise ApiError("인스타 토큰 확인 실패: " + " | ".join(errs))


def post_instagram(p, tok):
    IG, uid, _ = ig_resolve(tok)
    imgs = [RAW + x for x in p.get("images", [])]
    cap = p.get("caption", "")
    if p.get("video"):
        c = api("POST", f"{IG}/{uid}/media", media_type="REELS", video_url=RAW + p["video"],
                caption=cap, share_to_feed="true", access_token=tok)["id"]
    elif len(imgs) == 1:
        c = api("POST", f"{IG}/{uid}/media", image_url=imgs[0], caption=cap, access_token=tok)["id"]
    else:
        kids = []
        for u in imgs:
            kids.append(api("POST", f"{IG}/{uid}/media", image_url=u, is_carousel_item="true",
                            access_token=tok)["id"])
        for k in kids:
            wait_ready(IG, k, tok, "status_code")
        c = api("POST", f"{IG}/{uid}/media", media_type="CAROUSEL", children=",".join(kids),
                caption=cap, access_token=tok)["id"]
    wait_ready(IG, c, tok, "status_code")
    return api("POST", f"{IG}/{uid}/media_publish", creation_id=c, access_token=tok)["id"]


# ---------- Threads ----------
def th_publish(c, tok):
    wait_ready(TH, c, tok, "status")
    return api("POST", f"{TH}/me/threads_publish", creation_id=c, access_token=tok)["id"]


def post_threads(p, tok):
    imgs = [RAW + x for x in p.get("images", [])]
    text = p.get("text", "")
    if not imgs:
        c = api("POST", f"{TH}/me/threads", media_type="TEXT", text=text, access_token=tok)["id"]
    elif len(imgs) == 1:
        c = api("POST", f"{TH}/me/threads", media_type="IMAGE", image_url=imgs[0], text=text,
                access_token=tok)["id"]
    else:
        kids = [api("POST", f"{TH}/me/threads", media_type="IMAGE", image_url=u,
                    is_carousel_item="true", access_token=tok)["id"] for u in imgs]
        for k in kids:
            wait_ready(TH, k, tok, "status")
        c = api("POST", f"{TH}/me/threads", media_type="CAROUSEL", children=",".join(kids),
                text=text, access_token=tok)["id"]
    pid = th_publish(c, tok)
    if p.get("reply"):  # 첫 댓글 (출처·광고 표기 등)
        time.sleep(5)
        rc = api("POST", f"{TH}/me/threads", media_type="TEXT", text=p["reply"],
                 reply_to_id=pid, access_token=tok)["id"]
        th_publish(rc, tok)
    return pid


# ---------- 점검 ----------
def check(posts):
    problems = []
    ids = set()
    for p in posts:
        pid = p.get("id", "?")
        if pid in ids:
            problems.append(f"{pid}: id 중복")
        ids.add(pid)
        if p.get("platform") not in ("instagram", "threads"):
            problems.append(f"{pid}: platform은 instagram 또는 threads")
        try:
            dt.datetime.fromisoformat(p["time"])
        except Exception:
            problems.append(f"{pid}: time 형식 오류 (예: 2026-12-14T20:00+09:00)")
        for f in p.get("images", []) + ([p["video"]] if p.get("video") else []):
            if not os.path.exists(os.path.join(ROOT, f)):
                problems.append(f"{pid}: 파일 없음 {f}")
        if p.get("platform") == "instagram":
            if any(not f.lower().endswith((".jpg", ".jpeg")) for f in p.get("images", [])):
                problems.append(f"{pid}: 인스타 사진은 JPG만 가능")
            if len(p.get("images", [])) > 10:
                problems.append(f"{pid}: 인스타 캐러셀은 최대 10장")
            if len(p.get("caption", "")) > 2200:
                problems.append(f"{pid}: 캡션 2,200자 초과")
            if not p.get("images") and not p.get("video"):
                problems.append(f"{pid}: 인스타는 사진이나 영상이 필요")
        if p.get("platform") == "threads":
            for k in ("text", "reply"):
                if len(p.get(k, "")) > 500:
                    problems.append(f"{pid}: 스레드 {k} 500자 초과")
            if len(p.get("images", [])) > 20:
                problems.append(f"{pid}: 스레드 캐러셀은 최대 20장")
    return problems


def main():
    posts = json.load(open(QUEUE, encoding="utf-8"))
    state = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {}
    probs = check(posts)
    now = dt.datetime.now(KST)

    if "--check" in sys.argv:
        for p in sorted(posts, key=lambda x: x["time"]):
            mark = state.get(p["id"], {}).get("status", "대기")
            print(f"{p['time']}  {p['platform']:<9}  {p['id']:<28}  {mark}")
        print("\n문제 없음" if not probs else "\n".join(["문제:"] + probs))
        sys.exit(1 if probs else 0)

    if probs:
        print("목록에 문제가 있어 중단합니다:\n" + "\n".join(probs))
        sys.exit(1)

    tokens = {"instagram": os.environ.get("IG_TOKEN"), "threads": os.environ.get("TH_TOKEN")}
    # 추가 스레드 계정: 환경변수 TH_TOKEN_<계정이름> (예: TH_TOKEN_GASUNGBI) → 게시물에 "account": "gasungbi"
    th_extra = {k[len("TH_TOKEN_"):].lower(): v for k, v in os.environ.items()
                if k.startswith("TH_TOKEN_") and v}
    if DRY:  # 점검 실행: 토큰이 제대로 동작하는지만 확인 (아무것도 올리지 않음)
        if tokens["instagram"]:
            try:
                host, uid, name = ig_resolve(tokens["instagram"])
                print(f"[점검] 인스타 토큰 정상: @{name} ({'인스타 로그인' if 'instagram' in host else '페이스북 계열'} 방식)")
            except Exception as e:
                print(f"[점검] 인스타 토큰 문제: {e}")
        else:
            print("[점검] 인스타 토큰 없음 (IG_TOKEN)")
        for label, tk in [("기본(TH_TOKEN)", tokens["threads"])] + [(f"{n}(TH_TOKEN_{n.upper()})", v) for n, v in th_extra.items()]:
            if not tk:
                print(f"[점검] 스레드 토큰 없음: {label}")
                continue
            try:
                r = api("GET", f"{TH}/me", fields="id,username", access_token=tk)
                print(f"[점검] 스레드 토큰 정상: {label} → @{r.get('username')}")
            except Exception as e:
                print(f"[점검] 스레드 토큰 문제: {label}: {e}")
    failed = False
    for p in sorted(posts, key=lambda x: x["time"]):
        if state.get(p["id"], {}).get("status") in ("posted", "skipped_late"):
            continue
        when = dt.datetime.fromisoformat(p["time"])
        if when > now:
            continue
        late = (now - when).total_seconds() / 3600
        if late > MAX_LATE_HOURS:
            state[p["id"]] = {"status": "skipped_late", "at": now.isoformat()}
            print(f"건너뜀 (예약보다 {late:.1f}시간 늦음): {p['id']}")
            continue
        if DRY:
            print(f"[DRY RUN] 올릴 예정: {p['platform']} {p['id']}")
            continue
        acct = (p.get("account") or "").lower()
        tok = th_extra.get(acct) if (p["platform"] == "threads" and acct) else tokens[p["platform"]]
        if not tok:
            print(f"토큰 없음 ({p['platform']} {acct or '기본'}), 건너뜀: {p['id']}")
            failed = True
            continue
        try:
            fn = post_instagram if p["platform"] == "instagram" else post_threads
            rid = fn(p, tok)
            state[p["id"]] = {"status": "posted", "at": dt.datetime.now(KST).isoformat(), "media_id": rid}
            print(f"게시 완료: {p['platform']} {p['id']} -> {rid}")
        except Exception as e:  # 실패 이유를 기록해 두고 다음 실행 때 다시 시도
            msg = str(e)
            print(f"게시 실패: {p['id']}: {msg}")
            prev = state.get(p["id"], {})
            state[p["id"]] = {"status": "error", "at": dt.datetime.now(KST).isoformat(),
                              "tries": prev.get("tries", 0) + 1, "error": msg[-500:]}
            failed = True
        time.sleep(20)

    if not DRY:
        json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
