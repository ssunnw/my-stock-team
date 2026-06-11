# my-stock-team

성장주 관점의 **멀티 애널리스트 에이전트 팀**과 **디자인된 PPTX 리포트 스킬**을 묶은
Claude Code 플러그인. 종목명을 주면 5인 에이전트가 협업해 리서치를 만들고, 품질 검증 후
증권사 리서치 톤의 PPTX로 내보낸다.

## 구성

```
my-stock-team/
├── .claude-plugin/
│   ├── plugin.json          # 플러그인 매니페스트 (name: my-stock-team, v1.0.0)
│   └── marketplace.json     # 설치 카탈로그 (source: "./")
├── agents/                  # 서브에이전트 5종
│   ├── fundamental-analyst-dart.md   # DART 재무·실적·공시
│   ├── market-tech-analyst.md        # 주가·추세·거래동향
│   ├── news-sentiment-analyst.md     # 뉴스·이슈·심리
│   ├── risk-manager.md               # 리스크·유동성 종합
│   └── report-quality-validator.md   # 발간 전 품질 검증
├── skills/
│   └── report-pptx/         # 마크다운 리서치 → 디자인 PPTX
│       ├── SKILL.md
│       └── build_pptx.py
└── commands/
    ├── stock-research.md    # /stock-research <종목> — 멀티 에이전트 분석 → reports/{종목}.md
    └── stock-report.md      # /stock-report <종목> — 품질검증 + PPTX 내보내기
```

## 설치 (동료용)

```bash
# 1) 마켓플레이스 등록 (이 저장소를 가리킴)
/plugin marketplace add <github-org>/my-stock-team      # 또는 로컬: /plugin marketplace add ./my-stock-team
# 2) 설치
/plugin install my-stock-team@my-stock-team
# 3) 확인
/plugin list
```

## 사용

```bash
/stock-research 삼성전자      # 5인 팀 협업 분석 → reports/삼성전자.md
/stock-report 삼성전자        # 품질 검증 → reports/삼성전자.pptx
```

또는 자연어로 "삼성전자 분석해줘", "reports의 삼성전자 ppt로 만들어줘"처럼 호출해도
에이전트·스킬이 자동 선택된다.

## 사전 준비 (각자 환경)

- **DART API 키**: 공시·재무 조회용. **이 플러그인에는 키가 포함돼 있지 않다.**
  각자 프로젝트 루트의 `.env`에 직접 넣는다:
  ```
  DART_KEY=발급받은_키
  ```
  (DART OpenAPI 키는 https://opendart.fss.or.kr 에서 무료 발급)
- **PPTX 빌드**: `python3 -m pip install python-pptx` (최초 1회).
- 시세(Yahoo Finance)·시총(네이버)·웹서치는 키가 필요 없다.

## 가드레일 (모든 산출물 공통)

- 모든 수치에 `(출처: 데이터명, 연도/날짜)` — 출처 없는 수치는 쓰지 않는다.
- 못 구한 값은 "확인 불가", 출처 없는 뉴스·루머는 "[미확인]". 추정·창작 금지.
- 매수/매도·목표가·비중조절 등 **투자 행동 단정 금지** — 근거 정리(의사결정 지원)까지만,
  최종 판단은 사람.
- 리포트 첫머리 "무료 공개 데이터 기반 학습용", 끝에 데이터 출처·기준일 목록.

---
*본 도구는 투자 참고용이며, 투자 판단과 책임은 본인에게 있습니다.*
