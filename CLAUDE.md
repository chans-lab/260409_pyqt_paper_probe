# Paper Probe

논문 PDF를 드래그앤드롭하면, 사용자 연구 키워드와 평가 프리셋을 반영해 읽기 우선순위(Read/Skim/Skip)와 구조화 요약을 제공하는 연구자용 데스크톱 triage 앱.

## 기술 스택

- Python 3.11+ / PyQt6 / PyMuPDF(fitz) / Anthropic SDK
- 단일 파일 구조: `main.py` (약 1050줄)
- API: Claude claude-sonnet-4-20250514, 1회 호출로 JSON 응답

## 아키텍처

```
PDF Drop → extract_text_from_pdf() → extract_abstract() (regex + fallback)
    → AnalysisWorker(QThread) → Claude API (JSON 응답)
        → _parse_json() (4단계 fallback)
        → _to_result() (_safe_score clamp)
    → MainWindow.on_analysis_done()
        → _calculate_overall_score() (앱 내부 가중치 계산)
        → _decide_verdict() (75/55 기준)
        → UI 반영
```

## 핵심 설계 원칙

- **overall/verdict는 앱이 계산**: LLM은 5개 세부 점수만 반환, 앱이 프리셋 가중치로 overall 산출 후 verdict 결정
- **QThread 필수**: API 호출은 반드시 AnalysisWorker에서. 메인 스레드 동기 호출 금지 (UI 프리징)
- **분석 중 UI 잠금**: `_set_analysis_ui_locked()` — Analyze/Reset/키워드/프리셋/슬라이더/파일드롭 전부 잠금
- **JSON 파싱 4단계**: fence 제거 → 직접 파싱 → `{}`추출 → 스마트따옴표 치환
- **점수 0-100 clamp**: `_safe_score()` 사용

## 점수 프리셋 (5항목)

| 프리셋 | Rel | Nov | Cla | Res | Act |
|--------|-----|-----|-----|-----|-----|
| General Research | 30 | 25 | 15 | 20 | 10 |
| Literature Survey | 35 | 15 | 25 | 15 | 10 |
| Implementation Reference | 25 | 10 | 20 | 20 | 25 |
| Custom | 슬라이더 자유 설정 |

## 코드 수정 시 주의

- `_build_prompt()`: overall_score, verdict 반환 요구하지 않음 (앱이 계산)
- `_to_result()`: overall_score=0, verdict="N/A"로 초기화
- `on_analysis_done()`: `_calculate_overall_score()` → `_decide_verdict()` 순서 필수
- `_parse_json()`: 4단계 fallback 구조 유지
- 모델명: `claude-sonnet-4-20250514` (오타 주의)
- UI 위젯 추가 시 `_set_analysis_ui_locked()`에 enable/disable 반영

## 실행

```bash
pip install -r requirements.txt
# .env에 ANTHROPIC_API_KEY 설정
python main.py
```

## 파일 구조

```
paper_probe/
├── main.py            # 전체 앱 (단일 파일)
├── requirements.txt   # PyQt6, PyMuPDF, anthropic, python-dotenv
├── .env               # API 키
└── CLAUDE.md
```
