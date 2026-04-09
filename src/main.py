"""
Paper Probe — 논문 빠른 판독 도우미
논문 PDF를 드래그앤드롭하면, 사용자 연구 키워드와 평가 프리셋을 반영해
읽기 우선순위(Read/Skim/Skip)와 구조화 요약을 제공하는 연구자용 데스크톱 triage 앱

기술 스택: Python + PyQt6 + PyMuPDF + Claude API
"""

import json
import os
import re
import sys
from dataclasses import dataclass, field

import fitz  # PyMuPDF
from dotenv import load_dotenv
import anthropic

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QPlainTextEdit, QComboBox, QSlider, QLineEdit,
    QFrame, QProgressBar, QGroupBox, QGridLayout, QFileDialog,
    QMessageBox, QScrollArea
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QFont, QDragEnterEvent, QDropEvent

load_dotenv()


# ============================================================
# 1. 프리셋 정의 (5항목 체계)
# ============================================================
PRESETS = {
    "General Research": {
        "relevance": 30, "novelty": 25, "clarity": 15,
        "result_strength": 20, "actionability": 10,
    },
    "Literature Survey": {
        "relevance": 35, "novelty": 15, "clarity": 25,
        "result_strength": 15, "actionability": 10,
    },
    "Implementation Reference": {
        "relevance": 25, "novelty": 10, "clarity": 20,
        "result_strength": 20, "actionability": 25,
    },
    "Custom": {
        "relevance": 20, "novelty": 20, "clarity": 20,
        "result_strength": 20, "actionability": 20,
    },
}

SCORE_KEYS = ["relevance", "novelty", "clarity", "result_strength", "actionability"]

SCORE_LABELS = {
    "relevance":        "Relevance",
    "novelty":          "Novelty",
    "clarity":          "Clarity",
    "result_strength":  "Result Strength",
    "actionability":    "Actionability",
}


# ============================================================
# 2. 분석 결과 데이터 클래스
# ============================================================
@dataclass
class AnalysisResult:
    relevance: int = 0
    novelty: int = 0
    clarity: int = 0
    result_strength: int = 0
    actionability: int = 0
    overall_score: int = 0
    verdict: str = "N/A"
    why_verdict: str = ""
    problem: str = ""
    method: str = ""
    result: str = ""
    limitation: str = ""
    next_action: str = ""
    paper_keywords: list[str] = field(default_factory=list)
    bibtex: str = ""


# ============================================================
# 3. PDF 텍스트 / Abstract 추출
# ============================================================
def extract_text_from_pdf(pdf_path: str, max_pages: int = 3) -> str:
    """PDF 앞 max_pages 페이지 텍스트 추출"""
    doc = fitz.open(pdf_path)
    texts = []
    for i, page in enumerate(doc):
        if i >= max_pages:
            break
        texts.append(page.get_text("text"))
    doc.close()
    return "\n".join(texts).strip()


def extract_abstract(full_text: str) -> str:
    """
    Abstract 섹션을 정규식으로 추출.
    실패 시 앞 2500자를 fallback으로 반환.
    """
    clean = re.sub(r"\r", "", full_text)

    # 패턴: "Abstract" 이후 ~ "Keywords/Introduction/1./I." 이전
    m = re.search(
        r"(?is)\babstract\b[\s:.\-]*(.+?)"
        r"(?=\n\s*(?:keywords|index\s*terms|introduction|1\s*\.|I\s*\.)\b)",
        clean,
    )
    if m:
        abstract = m.group(1).strip()
        if len(abstract) > 100:  # 너무 짧으면 오추출 가능
            return abstract[:3000]

    # fallback: 앞부분에서 적당히 자르기
    lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
    joined = " ".join(lines[:30])
    return joined[:2500]


# ============================================================
# 4. Claude API 호출 (QThread 비동기)
# ============================================================
class AnalysisWorker(QThread):
    """
    UI 프리징 방지를 위해 QThread에서 API 호출.
    완료 시 finished_signal로 AnalysisResult 전달.
    """
    finished_signal = pyqtSignal(object)   # AnalysisResult
    error_signal = pyqtSignal(str)

    def __init__(
        self,
        abstract_text: str,
        weights: dict,
        preset_name: str,
        keywords: str = "",
    ):
        super().__init__()
        self.abstract_text = abstract_text
        self.weights = weights
        self.preset_name = preset_name
        self.keywords = keywords

    def run(self):
        try:
            api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
            if not api_key:
                self.error_signal.emit("ANTHROPIC_API_KEY가 설정되지 않았습니다.")
                return

            client = anthropic.Anthropic(api_key=api_key)

            prompt = self._build_prompt()

            message = client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=1500,
                temperature=0.2,
                messages=[{"role": "user", "content": prompt}],
            )

            raw = message.content[0].text.strip()
            data = self._parse_json(raw)
            result = self._to_result(data)
            self.finished_signal.emit(result)

        except json.JSONDecodeError as e:
            self.error_signal.emit(f"JSON 파싱 오류: {e}")
        except Exception as e:
            self.error_signal.emit(f"API 오류: {e}")

    def _build_prompt(self) -> str:
        kw_line = self.keywords if self.keywords.strip() else "None provided"
        return f"""You are a research paper probe assistant.
Analyze the paper abstract for quick triage, NOT for absolute paper quality judgment.
Scores are heuristic reference indicators for rapid screening.

User research keywords: {kw_line}
Scoring preset: {self.preset_name}
Weights: {json.dumps(self.weights, ensure_ascii=False)}

Return ONLY valid JSON (no markdown fences) with these keys:
relevance, novelty, clarity, result_strength, actionability,
why_verdict,
problem, method, result, limitation,
paper_keywords, next_action, bibtex

Rules:
- All scores: integers 0-100
- Do NOT return overall_score or verdict (the app calculates these from weights)
- relevance: evaluate against user's research keywords
- problem, method, result, limitation: 1-3 sentences each, in Korean
- why_verdict: 1-2 sentences in Korean
- paper_keywords: list of 3-6 English keywords
- next_action: one short recommendation in Korean
- bibtex: draft BibTeX entry from extractable metadata

Abstract:
\"\"\"
{self.abstract_text}
\"\"\""""

    def _parse_json(self, text: str) -> dict:
        text = text.strip()

        # 1차: fence 제거
        text = re.sub(r"^```json\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"^```\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

        # 2차: 그대로 파싱 시도
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # 3차: 첫 { ~ 마지막 } 사이만 추출
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            candidate = text[start:end + 1]
            try:
                return json.loads(candidate)
            except json.JSONDecodeError:
                pass

        # 4차: 스마트 따옴표 치환 후 재시도
        cleaned = (
            text.replace("\u201c", '"').replace("\u201d", '"')
            .replace("\u2018", "'").replace("\u2019", "'")
        )
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            candidate = cleaned[start:end + 1]
            return json.loads(candidate)

        raise json.JSONDecodeError(
            "유효한 JSON 객체를 찾지 못했습니다.", text, 0
        )

    @staticmethod
    def _safe_score(value) -> int:
        """점수를 0~100 범위로 clamp"""
        try:
            return max(0, min(100, int(value)))
        except (ValueError, TypeError):
            return 0

    def _to_result(self, data: dict) -> AnalysisResult:
        # paper_keywords 타입 방어
        raw_kw = data.get("paper_keywords", [])
        if not isinstance(raw_kw, list):
            raw_kw = [str(raw_kw)] if raw_kw else []

        return AnalysisResult(
            relevance=self._safe_score(data.get("relevance", 0)),
            novelty=self._safe_score(data.get("novelty", 0)),
            clarity=self._safe_score(data.get("clarity", 0)),
            result_strength=self._safe_score(data.get("result_strength", 0)),
            actionability=self._safe_score(data.get("actionability", 0)),
            overall_score=0,       # 앱에서 재계산
            verdict="N/A",         # 앱에서 재결정
            why_verdict=str(data.get("why_verdict", "")),
            problem=str(data.get("problem", "")),
            method=str(data.get("method", "")),
            result=str(data.get("result", "")),
            limitation=str(data.get("limitation", "")),
            next_action=str(data.get("next_action", "")),
            paper_keywords=raw_kw,
            bibtex=str(data.get("bibtex", "")),
        )


# ============================================================
# 5. 드래그앤드롭 영역
# ============================================================
class DropZone(QFrame):
    file_dropped = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setMinimumHeight(110)
        self._set_idle_style()

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.icon_label = QLabel("📄")
        self.icon_label.setFont(QFont("Segoe UI Emoji", 28))
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.text_label = QLabel("논문 PDF를 여기에 드래그앤드롭\n또는 클릭하여 선택")
        self.text_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text_label.setStyleSheet("color: #666; font-size: 12px; border: none;")

        self.file_label = QLabel("")
        self.file_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.file_label.setStyleSheet(
            "color: #333; font-weight: bold; font-size: 11px; border: none;"
        )

        layout.addWidget(self.icon_label)
        layout.addWidget(self.text_label)
        layout.addWidget(self.file_label)

    def _set_idle_style(self):
        self.setStyleSheet("""
            QFrame {
                border: 2px dashed #999;
                border-radius: 12px;
                background-color: #f8f9fa;
            }
        """)

    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.setStyleSheet("""
                QFrame {
                    border: 2px dashed #4a90d9;
                    border-radius: 12px;
                    background-color: #dce8f7;
                }
            """)

    def dragLeaveEvent(self, event):
        self._set_idle_style()

    def dropEvent(self, event: QDropEvent):
        urls = event.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if path.lower().endswith(".pdf"):
                self.file_label.setText(f"📎 {os.path.basename(path)}")
                self.setStyleSheet("""
                    QFrame {
                        border: 2px solid #4a90d9;
                        border-radius: 12px;
                        background-color: #eef4fb;
                    }
                """)
                self.file_dropped.emit(path)
            else:
                QMessageBox.warning(self, "오류", "PDF 파일만 지원합니다.")
                self._set_idle_style()

    def mousePressEvent(self, event):
        path, _ = QFileDialog.getOpenFileName(
            self, "논문 PDF 선택", "", "PDF Files (*.pdf)"
        )
        if path:
            self.file_label.setText(f"📎 {os.path.basename(path)}")
            self.file_dropped.emit(path)


# ============================================================
# 6. 점수 카드 위젯 (프로그레스바 + 색상)
# ============================================================
class ScoreCard(QFrame):

    def __init__(self, title: str):
        super().__init__()
        self.setStyleSheet("""
            QFrame {
                background-color: #ffffff;
                border: 1px solid #e0e0e0;
                border-radius: 8px;
                padding: 6px;
            }
        """)
        self.setMinimumWidth(110)

        layout = QVBoxLayout(self)
        layout.setSpacing(3)
        layout.setContentsMargins(6, 6, 6, 6)

        self.title_label = QLabel(title)
        self.title_label.setFont(QFont("Segoe UI", 9))
        self.title_label.setStyleSheet("color: #777; border: none;")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.score_label = QLabel("--")
        self.score_label.setFont(QFont("Segoe UI", 22, QFont.Weight.Bold))
        self.score_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.score_label.setStyleSheet("color: #ccc; border: none;")

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(False)
        self.bar.setMaximumHeight(5)
        self.bar.setStyleSheet("""
            QProgressBar { background-color: #e9ecef; border: none; border-radius: 2px; }
            QProgressBar::chunk { background-color: #ccc; border-radius: 2px; }
        """)

        layout.addWidget(self.title_label)
        layout.addWidget(self.score_label)
        layout.addWidget(self.bar)

    def set_score(self, score: int):
        self.score_label.setText(str(score))
        self.bar.setValue(score)

        if score >= 75:
            color = "#28a745"
        elif score >= 50:
            color = "#f5a623"
        else:
            color = "#dc3545"

        self.score_label.setStyleSheet(f"color: {color}; border: none;")
        self.bar.setStyleSheet(f"""
            QProgressBar {{ background-color: #e9ecef; border: none; border-radius: 2px; }}
            QProgressBar::chunk {{ background-color: {color}; border-radius: 2px; }}
        """)

    def reset(self):
        self.score_label.setText("--")
        self.score_label.setStyleSheet("color: #ccc; border: none;")
        self.bar.setValue(0)


# ============================================================
# 7. 메인 윈도우
# ============================================================
class MainWindow(QMainWindow):

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Paper Probe — 논문 빠른 판독 도우미")
        self.setMinimumSize(1100, 780)

        self.current_pdf_path = ""
        self.current_abstract = ""
        self.worker = None
        self.last_result: AnalysisResult | None = None
        self.is_analyzing = False

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        root = QHBoxLayout()
        root.setSpacing(12)
        root.setContentsMargins(12, 12, 12, 4)

        # ---- 왼쪽 패널 ----
        left = QWidget()
        left.setFixedWidth(330)
        left_layout = QVBoxLayout(left)
        left_layout.setSpacing(6)

        # 앱 제목
        title = QLabel("Paper Probe")
        title.setFont(QFont("Segoe UI", 22, QFont.Weight.Bold))
        subtitle = QLabel("Read / Skim / Skip with your research focus")
        subtitle.setStyleSheet("color: #888; font-size: 11px;")

        left_layout.addWidget(title)
        left_layout.addWidget(subtitle)
        left_layout.addSpacing(4)

        # 드롭존
        self.drop_zone = DropZone()
        self.drop_zone.file_dropped.connect(self.on_file_dropped)
        left_layout.addWidget(self.drop_zone)

        # 연구 키워드
        kw_group = QGroupBox("🔬 Research Keywords")
        kw_lay = QVBoxLayout(kw_group)
        self.keyword_input = QLineEdit()
        self.keyword_input.setPlaceholderText("예: EEG, dry electrode, motion artifact")
        kw_lay.addWidget(self.keyword_input)
        left_layout.addWidget(kw_group)

        # 프리셋
        preset_group = QGroupBox("⚖️ Scoring Preset")
        preset_lay = QVBoxLayout(preset_group)

        self.preset_combo = QComboBox()
        self.preset_combo.addItems(PRESETS.keys())
        self.preset_combo.currentTextChanged.connect(self.on_preset_changed)
        preset_lay.addWidget(self.preset_combo)

        # 슬라이더
        self.sliders = {}
        self.slider_value_labels = {}
        for key in SCORE_KEYS:
            row = QHBoxLayout()
            label = QLabel(SCORE_LABELS[key])
            label.setFixedWidth(120)
            label.setStyleSheet("font-size: 11px;")

            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(PRESETS["General Research"][key])

            val_label = QLabel(f"{slider.value()}")
            val_label.setFixedWidth(28)
            val_label.setStyleSheet("font-size: 11px;")

            slider.valueChanged.connect(
                lambda v, lbl=val_label: lbl.setText(str(v))
            )
            slider.valueChanged.connect(self._on_slider_touched)

            row.addWidget(label)
            row.addWidget(slider)
            row.addWidget(val_label)
            preset_lay.addLayout(row)

            self.sliders[key] = slider
            self.slider_value_labels[key] = val_label

        left_layout.addWidget(preset_group)

        # 분석 버튼
        self.analyze_btn = QPushButton("🔍  Analyze")
        self.analyze_btn.setFixedHeight(40)
        self.analyze_btn.setStyleSheet("""
            QPushButton {
                background-color: #4a90d9; color: white;
                font-size: 14px; font-weight: bold;
                border: none; border-radius: 8px;
            }
            QPushButton:hover { background-color: #3a7bc8; }
            QPushButton:disabled { background-color: #bbb; }
        """)
        self.analyze_btn.clicked.connect(self.start_analysis)
        self.analyze_btn.setEnabled(False)
        left_layout.addWidget(self.analyze_btn)

        # 상태
        self.status_label = QLabel("PDF를 드래그앤드롭하세요")
        self.status_label.setStyleSheet("color: #888; font-size: 11px;")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left_layout.addWidget(self.status_label)

        # Abstract Preview
        preview_label = QLabel("📝 Abstract Preview")
        preview_label.setStyleSheet("font-size: 11px; font-weight: bold; color: #555;")
        self.preview_box = QPlainTextEdit()
        self.preview_box.setReadOnly(True)
        self.preview_box.setMaximumHeight(150)
        self.preview_box.setPlaceholderText("추출된 Abstract가 여기에 표시됩니다")
        self.preview_box.setStyleSheet("font-size: 11px;")
        left_layout.addWidget(preview_label)
        left_layout.addWidget(self.preview_box)

        # 하단 버튼
        btn_row = QHBoxLayout()
        self.copy_summary_btn = QPushButton("📋 Copy Summary")
        self.copy_summary_btn.clicked.connect(self.copy_summary)
        self.copy_summary_btn.setEnabled(False)

        self.copy_all_btn = QPushButton("📄 Copy All")
        self.copy_all_btn.clicked.connect(self.copy_all)
        self.copy_all_btn.setEnabled(False)

        self.save_md_btn = QPushButton("💾 Save MD")
        self.save_md_btn.clicked.connect(self.save_markdown)
        self.save_md_btn.setEnabled(False)

        self.reset_btn = QPushButton("🔄 Reset")
        self.reset_btn.clicked.connect(self.reset_ui)

        btn_row.addWidget(self.copy_summary_btn)
        btn_row.addWidget(self.copy_all_btn)
        btn_row.addWidget(self.save_md_btn)
        btn_row.addWidget(self.reset_btn)
        left_layout.addLayout(btn_row)

        root.addWidget(left)

        # ---- 오른쪽 패널 (스크롤) ----
        right_scroll = QScrollArea()
        right_scroll.setWidgetResizable(True)
        right_scroll.setStyleSheet("QScrollArea { border: none; }")

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setSpacing(8)

        # Verdict 카드
        self.verdict_frame = QFrame()
        self.verdict_frame.setStyleSheet("""
            QFrame {
                background-color: #f8f9fa;
                border: 2px solid #e0e0e0;
                border-radius: 12px;
                padding: 10px;
            }
        """)
        vf_layout = QVBoxLayout(self.verdict_frame)

        self.overall_score_label = QLabel("--")
        self.overall_score_label.setFont(QFont("Segoe UI", 40, QFont.Weight.Bold))
        self.overall_score_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.overall_score_label.setStyleSheet("color: #ccc; border: none;")

        self.verdict_label = QLabel("대기 중")
        self.verdict_label.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
        self.verdict_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.verdict_label.setStyleSheet("color: #aaa; border: none;")

        self.verdict_reason_label = QLabel("")
        self.verdict_reason_label.setWordWrap(True)
        self.verdict_reason_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.verdict_reason_label.setStyleSheet(
            "color: #666; font-size: 12px; border: none;"
        )

        vf_layout.addWidget(self.overall_score_label)
        vf_layout.addWidget(self.verdict_label)
        vf_layout.addWidget(self.verdict_reason_label)
        right_layout.addWidget(self.verdict_frame)

        # 점수 카드 5개
        scores_row = QHBoxLayout()
        scores_row.setSpacing(6)
        self.score_cards: dict[str, ScoreCard] = {}
        for key in SCORE_KEYS:
            card = ScoreCard(SCORE_LABELS[key])
            scores_row.addWidget(card)
            self.score_cards[key] = card
        right_layout.addLayout(scores_row)

        # 구조화 요약 4항목
        summary_group = QGroupBox("📋 구조화 요약")
        summary_lay = QVBoxLayout(summary_group)
        summary_lay.setSpacing(4)

        self.summary_sections: dict[str, QLabel] = {}
        for key, icon_title in [
            ("problem",    "🎯 문제정의"),
            ("method",     "⚙️ 핵심방법"),
            ("result",     "📊 주요결과"),
            ("limitation", "⚠️ 한계"),
        ]:
            header = QLabel(icon_title)
            header.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
            header.setStyleSheet("margin-top: 4px;")

            content = QLabel("--")
            content.setWordWrap(True)
            content.setStyleSheet(
                "color: #444; padding: 2px 8px; font-size: 12px;"
            )
            content.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )

            summary_lay.addWidget(header)
            summary_lay.addWidget(content)
            self.summary_sections[key] = content

        right_layout.addWidget(summary_group)

        # Why Verdict + Next Action + Keywords
        extra_group = QGroupBox("💡 판단 근거 / 후속 액션")
        extra_lay = QVBoxLayout(extra_group)

        self.why_label = QLabel("--")
        self.why_label.setWordWrap(True)
        self.why_label.setStyleSheet("font-size: 12px; color: #555;")
        self.why_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        self.next_action_label = QLabel("--")
        self.next_action_label.setWordWrap(True)
        self.next_action_label.setStyleSheet("font-size: 12px; color: #555;")

        self.keywords_label = QLabel("--")
        self.keywords_label.setWordWrap(True)
        self.keywords_label.setStyleSheet("font-size: 11px; color: #888;")

        extra_lay.addWidget(QLabel("Why this verdict?"))
        extra_lay.addWidget(self.why_label)
        extra_lay.addWidget(QLabel("Next Action"))
        extra_lay.addWidget(self.next_action_label)
        extra_lay.addWidget(QLabel("Paper Keywords"))
        extra_lay.addWidget(self.keywords_label)

        right_layout.addWidget(extra_group)

        right_layout.addStretch()
        right_scroll.setWidget(right)
        root.addWidget(right_scroll, stretch=1)

        outer.addLayout(root, stretch=1)

        # 하단 푸터
        footer = QLabel("Paper Probe v0.1  |  chans@kimm.re.kr")
        footer.setAlignment(Qt.AlignmentFlag.AlignRight)
        footer.setStyleSheet("color: #aaa; font-size: 10px; padding: 2px 12px 4px;")
        outer.addWidget(footer)

        # 초기 슬라이더 상태
        self.on_preset_changed(self.preset_combo.currentText())

    # =========== 이벤트 핸들러 ===========

    def on_file_dropped(self, path: str):
        if self.is_analyzing:
            QMessageBox.information(
                self, "안내", "분석 중에는 새 PDF를 불러올 수 없습니다."
            )
            return

        self.current_pdf_path = path
        self.status_label.setText("⏳ PDF 텍스트 추출 중...")

        try:
            full_text = extract_text_from_pdf(path, max_pages=3)
            self.current_abstract = extract_abstract(full_text)
            self.preview_box.setPlainText(self.current_abstract[:2000])
            self.analyze_btn.setEnabled(True)
            self.status_label.setText("✅ PDF 로드 완료 — Analyze를 누르세요")
        except Exception as e:
            self.status_label.setText(f"❌ PDF 추출 실패: {e}")
            QMessageBox.critical(self, "PDF 오류", str(e))

    def on_preset_changed(self, name: str):
        is_custom = (name == "Custom")
        weights = PRESETS.get(name, PRESETS["Custom"])

        for key in SCORE_KEYS:
            self.sliders[key].blockSignals(True)
            self.sliders[key].setValue(weights[key])
            self.slider_value_labels[key].setText(str(weights[key]))
            self.sliders[key].setEnabled(is_custom)
            self.sliders[key].blockSignals(False)

    def _on_slider_touched(self):
        if self.preset_combo.currentText() != "Custom":
            self.preset_combo.blockSignals(True)
            self.preset_combo.setCurrentText("Custom")
            self.preset_combo.blockSignals(False)
            for s in self.sliders.values():
                s.setEnabled(True)

    def _get_weights(self) -> dict:
        return {key: self.sliders[key].value() for key in SCORE_KEYS}

    def _calculate_overall_score(self, result: AnalysisResult) -> int:
        """프리셋/커스텀 가중치로 종합 점수 계산 (앱 내부)"""
        weights = self._get_weights()
        total = sum(weights.values()) or 1

        score_map = {
            "relevance": result.relevance,
            "novelty": result.novelty,
            "clarity": result.clarity,
            "result_strength": result.result_strength,
            "actionability": result.actionability,
        }

        weighted_sum = sum(score_map[k] * weights[k] for k in SCORE_KEYS)
        return max(0, min(100, round(weighted_sum / total)))

    def _decide_verdict(self, overall: int) -> str:
        """종합 점수 기반 verdict 결정 (앱 내부)"""
        if overall >= 75:
            return "Read"
        elif overall >= 55:
            return "Skim"
        return "Skip"

    def _set_analysis_ui_locked(self, locked: bool):
        """분석 중 입력 UI 잠금/해제"""
        self.is_analyzing = locked

        self.analyze_btn.setEnabled(not locked and bool(self.current_abstract))
        self.reset_btn.setEnabled(not locked)
        self.keyword_input.setEnabled(not locked)
        self.preset_combo.setEnabled(not locked)

        for slider in self.sliders.values():
            slider.setEnabled(
                not locked and self.preset_combo.currentText() == "Custom"
            )

        has_result = self.last_result is not None
        self.copy_summary_btn.setEnabled(not locked and has_result)
        self.copy_all_btn.setEnabled(not locked and has_result)
        self.save_md_btn.setEnabled(not locked and has_result)

    # =========== 분석 실행 ===========

    def start_analysis(self):
        if not self.current_abstract:
            QMessageBox.warning(self, "알림", "PDF를 먼저 드래그앤드롭하세요.")
            return

        if len(self.current_abstract.strip()) < 80:
            QMessageBox.warning(
                self, "알림", "추출된 텍스트가 너무 짧습니다. 스캔 PDF일 수 있습니다."
            )
            return

        self._set_analysis_ui_locked(True)
        self.status_label.setText("🤖 Claude API 분석 중... (10~20초)")

        self.worker = AnalysisWorker(
            abstract_text=self.current_abstract,
            weights=self._get_weights(),
            preset_name=self.preset_combo.currentText(),
            keywords=self.keyword_input.text(),
        )
        self.worker.finished_signal.connect(self.on_analysis_done)
        self.worker.error_signal.connect(self.on_analysis_error)
        self.worker.start()

    def on_analysis_done(self, result: AnalysisResult):
        self._set_analysis_ui_locked(False)

        # overall / verdict를 앱에서 계산 (LLM이 아닌 가중치 기반)
        overall = self._calculate_overall_score(result)
        verdict = self._decide_verdict(overall)
        result.overall_score = overall
        result.verdict = verdict

        self.last_result = result
        self.status_label.setText("✅ 분석 완료")

        # 점수 카드
        for key in SCORE_KEYS:
            score = getattr(result, key, 0)
            self.score_cards[key].set_score(score)

        # Overall + Verdict
        overall = result.overall_score
        verdict = result.verdict

        self.overall_score_label.setText(str(overall))

        verdict_styles = {
            "Read": ("#28a745", "#e6f4ea"),
            "Skim": ("#f5a623", "#fff8e1"),
            "Skip": ("#dc3545", "#fdecea"),
        }
        fg, bg = verdict_styles.get(verdict, ("#999", "#f5f5f5"))

        self.verdict_label.setText(verdict)
        self.verdict_label.setStyleSheet(
            f"color: {fg}; font-size: 20px; font-weight: bold; border: none;"
        )
        self.overall_score_label.setStyleSheet(f"color: {fg}; border: none;")
        self.verdict_frame.setStyleSheet(f"""
            QFrame {{
                background-color: {bg};
                border: 2px solid {fg};
                border-radius: 12px;
                padding: 10px;
            }}
        """)

        self.verdict_reason_label.setText(result.why_verdict)

        # 구조화 요약
        self.summary_sections["problem"].setText(result.problem or "--")
        self.summary_sections["method"].setText(result.method or "--")
        self.summary_sections["result"].setText(result.result or "--")
        self.summary_sections["limitation"].setText(result.limitation or "--")

        # 하단
        self.why_label.setText(result.why_verdict or "--")
        self.next_action_label.setText(
            f"💡 {result.next_action}" if result.next_action else "--"
        )
        kws = result.paper_keywords or []
        self.keywords_label.setText(
            f"🏷️ {', '.join(kws)}" if kws else "--"
        )

        # 내보내기 버튼 활성화
        self.copy_summary_btn.setEnabled(True)
        self.copy_all_btn.setEnabled(True)
        self.save_md_btn.setEnabled(True)

    def on_analysis_error(self, msg: str):
        self._set_analysis_ui_locked(False)
        self.status_label.setText(f"❌ {msg}")
        QMessageBox.critical(self, "분석 오류", msg)

    # =========== 내보내기 ===========

    def _build_summary_text(self) -> str:
        if not self.last_result:
            return ""
        r = self.last_result
        return f"""[Paper Probe Summary]

Overall Score: {r.overall_score}
Verdict: {r.verdict}

Relevance: {r.relevance} | Novelty: {r.novelty} | Clarity: {r.clarity}
Result Strength: {r.result_strength} | Actionability: {r.actionability}

문제정의:
{r.problem}

핵심방법:
{r.method}

주요결과:
{r.result}

한계:
{r.limitation}

Why this verdict:
{r.why_verdict}

Next Action:
{r.next_action}

Keywords: {', '.join(r.paper_keywords or [])}
"""

    def copy_summary(self):
        QApplication.clipboard().setText(self._build_summary_text())
        self.status_label.setText("📋 Summary 복사 완료")

    def copy_all(self):
        full = f"PDF: {self.current_pdf_path}\n\n"
        full += f"Abstract:\n{self.current_abstract}\n\n"
        full += self._build_summary_text()
        if self.last_result and self.last_result.bibtex:
            full += f"\nBibTeX:\n{self.last_result.bibtex}\n"
        QApplication.clipboard().setText(full)
        self.status_label.setText("📄 전체 복사 완료")

    def save_markdown(self):
        if not self.last_result:
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "마크다운 저장", "paper_probe_report.md", "Markdown (*.md)"
        )
        if not path:
            return

        r = self.last_result
        md = f"""# Paper Probe Report

## Overall Score: {r.overall_score}% — {r.verdict}
> {r.why_verdict}

## Scores
| 항목 | 점수 |
|------|------|
| Relevance | {r.relevance} |
| Novelty | {r.novelty} |
| Clarity | {r.clarity} |
| Result Strength | {r.result_strength} |
| Actionability | {r.actionability} |

## 문제정의
{r.problem}

## 핵심방법
{r.method}

## 주요결과
{r.result}

## 한계
{r.limitation}

## Next Action
{r.next_action}

## Keywords
{', '.join(r.paper_keywords or [])}

## BibTeX
```
{r.bibtex}
```

---
*Generated by Paper Probe Desktop v0.1 | chans@kimm.re.kr*
*Scores are heuristic reference indicators for rapid screening.*
"""
        with open(path, "w", encoding="utf-8") as f:
            f.write(md)
        self.status_label.setText(f"💾 저장 완료: {os.path.basename(path)}")

    # =========== 리셋 ===========

    def reset_ui(self):
        if self.is_analyzing:
            QMessageBox.information(
                self, "안내", "분석 중에는 Reset할 수 없습니다."
            )
            return

        self.current_pdf_path = ""
        self.current_abstract = ""
        self.last_result = None

        self.drop_zone.file_label.setText("")
        self.drop_zone._set_idle_style()
        self.preview_box.clear()
        self.keyword_input.clear()
        self.analyze_btn.setEnabled(False)
        self.status_label.setText("PDF를 드래그앤드롭하세요")

        self.overall_score_label.setText("--")
        self.overall_score_label.setStyleSheet("color: #ccc; border: none;")
        self.verdict_label.setText("대기 중")
        self.verdict_label.setStyleSheet("color: #aaa; border: none;")
        self.verdict_reason_label.setText("")
        self.verdict_frame.setStyleSheet("""
            QFrame {
                background-color: #f8f9fa;
                border: 2px solid #e0e0e0;
                border-radius: 12px;
                padding: 10px;
            }
        """)

        for card in self.score_cards.values():
            card.reset()

        for section in self.summary_sections.values():
            section.setText("--")

        self.why_label.setText("--")
        self.next_action_label.setText("--")
        self.keywords_label.setText("--")

        self.copy_summary_btn.setEnabled(False)
        self.copy_all_btn.setEnabled(False)
        self.save_md_btn.setEnabled(False)


# ============================================================
# 8. 앱 실행
# ============================================================
def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(QFont("Segoe UI", 10))

    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
