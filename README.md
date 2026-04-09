# Paper Probe

논문 PDF를 드래그앤드롭하면, 사용자 연구 키워드와 평가 프리셋을 반영해 읽기 우선순위(Read / Skim / Skip)와 구조화 요약을 제공하는 연구자용 데스크톱 triage 앱입니다.

## 주요 기능

- PDF 드래그앤드롭 → Abstract 자동 추출
- 5개 항목 평가 (Relevance / Novelty / Clarity / Result Strength / Actionability)
- 3종 프리셋 (General Research / Literature Survey / Implementation Reference) + Custom 가중치
- 사용자 연구 키워드 반영 분석
- Read / Skim / Skip verdict 판정 (앱 내부 가중치 계산)
- 구조화 요약 (문제정의 / 핵심방법 / 주요결과 / 한계)
- Copy Summary / Copy All / Markdown 저장 / BibTeX 초안

## 실행 환경

- OS: Windows 10 / 11
- Python: 3.11 이상
- 관리자 권한: **불필요**
- 네트워크: **필요** (Anthropic Claude API 호출)

## 설치 절차

```bash
# 1. 가상환경 생성 및 활성화
python -m venv .venv
.venv\Scripts\activate

# 2. pip 업그레이드
python -m pip install --upgrade pip

# 3. 종속 패키지 설치
pip install -r requirements.txt
```

### 종속 패키지

| 패키지 | 용도 |
|--------|------|
| PyQt6 | GUI 프레임워크 |
| PyMuPDF | PDF 텍스트 추출 |
| anthropic | Claude API SDK |
| python-dotenv | 환경변수 로드 |

## API 키 설정

1. https://console.anthropic.com/settings/keys 에서 API 키 발급
2. 프로젝트 루트의 `.env` 파일에 입력:

```
ANTHROPIC_API_KEY=sk-ant-api03-발급받은키
```

## 실행 방법

### 소스 실행

```bash
# 가상환경 활성화 상태에서
python main.py
```

### exe 실행 (빌드한 경우)

```bash
# exe와 같은 폴더에 .env 파일 배치 후
PaperProbe.exe
```

## exe 빌드 방법

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name PaperProbe main.py
```

`dist/PaperProbe.exe` 생성. 실행 시 `.env` 파일을 exe와 같은 경로에 배치.

## 사용 방법

1. 앱 실행
2. 논문 PDF를 드래그앤드롭 (또는 클릭하여 선택)
3. Abstract Preview에서 추출 결과 확인
4. (선택) Research Keywords 입력 — 예: `EEG, dry electrode, motion artifact`
5. (선택) Scoring Preset 변경
6. **Analyze** 클릭 → 10~20초 후 결과 표시
7. Copy Summary / Save MD로 결과 내보내기

## 프로젝트 구조

```
paper_probe/
├── main.py            # 전체 앱 소스 (단일 파일)
├── requirements.txt   # 종속 패키지 목록
├── .env               # API 키 (제출 시 placeholder)
├── CLAUDE.md          # Claude Code 프로젝트 컨텍스트
└── README.md
```

## 기술 스택

- Python + PyQt6 + PyMuPDF + Anthropic Claude API
- Claude claude-sonnet-4-20250514 모델 사용
- QThread 비동기 처리 (UI 프리징 방지)

## 한계

- 초록 기반 분석이라 본문 세부 실험까지 반영하지 못함
- 점수는 참고용 triage 지표 (절대적 논문 품질 평가가 아님)
- 스캔 PDF 또는 비정형 레이아웃에서 텍스트 추출 품질 저하 가능
- API 네트워크 연결 필수

## 향후 확장 (Todo)

- 프리셋별 Quick Compare (동일 논문 다중 프리셋 비교)
- 멀티 논문 비교 및 랭킹
- BibTeX 정확도 고도화
- 로컬 LLM 지원 (오프라인 환경 대응)
- 연구 키워드 프로필 저장

---

Paper Probe v0.1 | chans@kimm.re.kr
