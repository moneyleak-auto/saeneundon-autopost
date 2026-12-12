# 새는돈 자동 게시

인스타그램과 스레드에 예약한 시간에 맞춰 자동으로 올리는 저장소예요.

- `queue/posts.json`: 올릴 게시물 목록 (Claude가 만들어 줌)
- `media/`: 게시물 사진·영상
- `queue/posted.json`: 올린 기록 (자동으로 갱신됨)
- 30분마다 자동 실행돼요. GitHub 사정으로 10~30분 늦어질 수 있어요.
- 실패하면 GitHub가 가입 이메일로 알려 줘요.

## 토큰 관리 (중요)
- 토큰은 **Settings → Secrets and variables → Actions** 에만 넣어요. 파일이나 채팅에 쓰지 마세요.
  - `IG_TOKEN`: 인스타그램 토큰
  - `TH_TOKEN`: 스레드 토큰
- 토큰은 약 60일마다 만료돼요. 50일쯤 되면 Meta 개발자 화면에서 새로 발급해 같은 이름으로 덮어써요.

## 게시물 형식 (참고)
```json
{
  "id": "2026-12-14-ig-card3",
  "platform": "instagram",
  "time": "2026-12-14T20:00+09:00",
  "caption": "캡션",
  "images": ["media/card3_01.jpg", "media/card3_02.jpg"]
}
```
스레드는 `"platform": "threads"`, 본문은 `"text"`, 첫 댓글은 `"reply"`.
인스타 릴스는 `"video": "media/reel.mp4"`.

## 멈추고 싶을 때
**Actions → autopost → ··· → Disable workflow**
