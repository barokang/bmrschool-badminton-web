# 배포 현황 (2026-12-15)

| 항목 | 값 |
|---|---|
| 웹앱(정적) | https://bmrschool-badminton-web.onrender.com · Render Static Site `srv-dcg9pajncjis7383qocg` |
| API | https://bmrschool-badminton-api.onrender.com · Render Web Service `srv-dcg9t3bl550s73ec8400` (Singapore, Free) |
| 저장소 | https://github.com/barokang/bmrschool-badminton-web (public, `main`) |
| DB | Supabase Postgres(Session pooler)의 `badminton_players` · `badminton_matches` · `badminton_plans` |
| keep-alive | cron-job.org `별무리 배드민턴 API keep-alive (월 16:20~19:50)` · `20,30,40,50 16-19 * * 1` (Asia/Seoul) |

## Render 설정

- Web Service: Root Directory `backend/`, Build `pip install -r requirements.txt`,
  Start `gunicorn app:app --bind 0.0.0.0:$PORT`, 환경변수 `DATABASE_URL`(Supabase Session pooler URL).
- Static Site: Root Directory `frontend/`, Build `echo "no build step"`, Publish Directory `.`.
- 백엔드는 `main` 푸시로 자동 배포된다(변경이 `backend/`·`frontend/` 바깥뿐이면 다시 배포하지 않는다).
- **정적 사이트는 커밋으로는 배포되지 않는다.** 2026-12-15 확인 결과 지금까지의 배포가
  전부 `Trigger: Manual`이었고, `main` 푸시 후에도 새 배포가 생기지 않았다.
  프런트를 바꿨으면 Render 대시보드 → `bmrschool-badminton-web` → **Manual Deploy → Deploy latest commit**을 눌러야 라이브에 반영된다.
- Python은 `.python-version`(3.12.7)으로 고정했다. Render 기본값(3.14)에서는
  `psycopg2-binary` 휠이 없어 빌드가 깨진다.
- Health Check Path는 **비워 둔다**. Render 헬스체크가 무료 인스턴스를 계속 깨워
  한 달 무료 사용 시간(750시간)을 소진할 수 있기 때문이다.
- 무료 플랜은 15분 정도 요청이 없으면 잠들고 첫 접속에 50초 안팎이 걸린다.
  그래서 앱은 첫 화면에 대기 안내를 띄우고 자동으로 재시도하며,
  월요일 수업 시간에는 cron-job.org가 10분마다 `/api/health`를 호출해 잠들지 않게 한다.

## API 주소 바꾸기

`frontend/config.js`의 `window.BMRSCHOOL_API_BASE`만 고치고 푸시하면 된다.

## 배포 후 확인

```bash
curl -s https://bmrschool-badminton-api.onrender.com/api/health   # {"ok":true,"db":"ok"}
cd backend && python3 tests_smoke.py https://bmrschool-badminton-api.onrender.com
```
