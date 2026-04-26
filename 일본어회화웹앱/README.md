# 일본어 회화 학습 웹앱 (Gemini + Vercel)

한국어 사용자를 위한 일본어 회화 학습 도구. 일본어 영상/오디오를 업로드하면 자동으로:

1. 음성 전사 (Gemini)
2. 문장별 한국어 번역
3. 일상 회화 어휘 추출
4. 어휘 기반 일상 예문 생성
5. 스크립트 기반 퀴즈

배포 방식: **Vercel 서버리스 + Google Gemini 무료 API**.

## 파일 구조

```
일본어회화웹앱/
├── api/
│   └── index.py     # Vercel 서버리스 함수 (Flask, 모든 /api/* 처리)
├── index.html       # 정적 프론트엔드 (Vercel이 직접 서빙)
├── app.py           # 로컬 개발 실행기 (python app.py)
├── vercel.json      # Vercel 라우팅 + 함수 타임아웃 설정
├── requirements.txt # Python 의존성
├── .env             # 로컬용 (커밋 금지)
├── .env.example     # 키 템플릿
├── .gitignore
└── README.md
```

## A. Vercel에 배포 (웹에서 사용)

### 1) Vercel CLI 설치 + 로그인

```bash
npm install -g vercel
vercel login
```

### 2) 프로젝트 폴더에서 한 번에 배포

```bash
cd "C:\Users\82103\Documents\Claude\Projects\일본어회화웹앱"
vercel
```

처음 실행하면 프로젝트 이름/설정을 묻습니다. 기본값으로 진행하면 됩니다.

### 3) Gemini API 키를 Vercel 환경변수로 등록

```bash
vercel env add GEMINI_API_KEY
```

값을 붙여넣고 (Production / Preview / Development 모두 선택) Enter.

### 4) 프로덕션 배포

```bash
vercel --prod
```

배포가 끝나면 `https://<프로젝트명>.vercel.app` 형태의 URL이 출력됩니다. 그 주소가 완성된 웹앱입니다.

### Vercel 무료 플랜 주의사항

- **요청 본문 4.5MB 제한**: 비디오 파일은 거의 다 초과합니다. ffmpeg로 오디오를 압축해 올리세요.

  ```bash
  # 거의 모든 일본어 회화 영상 → 4MB 미만 mp3 (10분 분량도 OK)
  ffmpeg -i 영상.mp4 -vn -acodec libmp3lame -b:a 48k -ac 1 음성.mp3
  ```

- **함수 실행 시간**: vercel.json에 60초로 설정. 매우 긴 오디오는 타임아웃 가능.
- **Gemini 무료 티어**: 분당/일일 요청 한도 있음. 한도 초과 시 잠시 대기.

## B. 로컬에서 개발/실행

Vercel 없이 자기 컴퓨터에서만 돌리고 싶을 때.

```bash
# 1) 의존성 설치
pip install -r requirements.txt

# 2) .env 에 GEMINI_API_KEY 입력 (.env.example 참고)

# 3) 실행
python app.py
```

→ http://localhost:5000

로컬에서는 `MAX_UPLOAD_MB=100` 으로 큰 파일도 가능합니다.

## API 엔드포인트

| Method | Path                | 설명                          |
|--------|---------------------|-------------------------------|
| GET    | /                   | 프론트엔드                    |
| GET    | /api/healthz        | 키 / 모델 확인                |
| POST   | /api/transcribe     | 파일 업로드 -> 일본어 전사    |
| POST   | /api/translate      | sentences -> JA/KO 페어       |
| POST   | /api/vocab          | text -> 어휘 배열             |
| POST   | /api/examples       | vocab -> 예문 배열            |
| POST   | /api/quiz           | text + vocab -> 퀴즈 배열     |

## 환경 변수

| 키                | 기본값             | 설명                            |
|-------------------|--------------------|---------------------------------|
| GEMINI_API_KEY    | (필수)             | https://aistudio.google.com/apikey |
| GEMINI_MODEL      | gemini-2.5-flash   | gemini-2.0-flash / gemini-2.5-pro 도 가능 |
| MAX_UPLOAD_MB     | 4 (Vercel) / 100 (로컬) | 업로드 최대 크기 |

## 확장 아이디어

- 어휘 즐겨찾기 / Anki 카드 내보내기
- 음성 재생 동기화 (start/end 활용)
- 진도 저장 (localStorage)
- YouTube URL 직접 지원 (yt-dlp + Vercel Blob)
