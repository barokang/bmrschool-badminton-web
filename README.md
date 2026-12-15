# 별무리 배드민턴 (웹앱)

별무리학교 선생님 배드민턴 모임의 경기 기록·누적 전적·자동 대진표 웹앱입니다.
피클(Pickle) 앱이 없는 분도 브라우저에서 바로 열어 함께 입력할 수 있도록 일반 웹사이트로 배포합니다.

- 프런트: `frontend/` (정적 HTML 한 장 + 이미지, Render Static Site)
- 백엔드: `backend/` (Flask + psycopg2, Render Web Service)
- DB: Supabase Postgres — `badminton_players` · `badminton_matches` · `badminton_plans` 세 테이블만 사용

| 구분 | 주소 |
|---|---|
| 웹앱 | https://bmrschool-badminton-web.onrender.com |
| API | https://bmrschool-badminton-api.onrender.com |

## API

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET/HEAD | `/api/health` | `{"ok":true,"db":"ok"}` (1KB 미만, 크론 keep-alive용) |
| GET | `/api/bootstrap` | `{players, matches, plans}` 전체 |
| POST | `/api/players` | 선생님 추가 |
| PATCH | `/api/players/<id>` | 이름·순서 변경 |
| DELETE | `/api/players/<id>` | 삭제 (경기 기록이 있으면 409) |
| POST | `/api/matches` | 경기 저장 |
| PUT | `/api/matches/<id>` | 경기 수정 |
| DELETE | `/api/matches/<id>` | 경기 삭제 |
| PUT | `/api/plans/<date>` | 날짜별 대진표 저장(덮어쓰기) |
| DELETE | `/api/plans/<date>` | 대진표 삭제 |

## 프런트 설정

API 주소는 `frontend/config.js`의 `window.BMRSCHOOL_API_BASE` 한 곳에 있습니다.
백엔드 주소가 바뀌면 이 파일만 고쳐 다시 배포하면 됩니다.

## 배포 메모

- 무료 플랜은 15분 정도 요청이 없으면 잠들고, 첫 접속에 50초 안팎이 걸립니다.
  그래서 첫 화면에 대기 안내를 띄우고 자동으로 재시도합니다.
- 매주 월요일 16:20~19:50(KST)에는 `cron-job.org`가 `/api/health`를 10분마다 호출해
  수업 시간(16:30~20:00)에 서버가 잠들지 않게 합니다.

## 로컬 실행

```bash
cd backend
pip install -r requirements.txt
export DATABASE_URL='postgresql://...'     # Supabase Session pooler URL
gunicorn app:app --bind 0.0.0.0:5000
# 또는
python3 app.py
```

`backend/tests_smoke.py`는 전 엔드포인트 스모크 테스트입니다.

```bash
python3 tests_smoke.py                                   # 로컬(Flask test client)
python3 tests_smoke.py https://bmrschool-badminton-api.onrender.com   # 라이브
```
