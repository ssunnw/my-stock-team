---
description: reports/{종목}.md 리서치를 품질 검증 후 디자인된 PPTX 리포트(reports/{종목}.pptx)로 내보낸다.
argument-hint: <종목명> (reports/{종목}.md 가 있어야 함)
---

# /stock-report — 품질검증 + PPTX 내보내기

대상: **reports/$ARGUMENTS.md**

## 흐름

1. **존재 확인** — `reports/$ARGUMENTS.md`가 없으면, 먼저 `/stock-research $ARGUMENTS`로 리서치를 만들도록 안내하고 중단한다.
2. **품질 검증** — `report-quality-validator` 에이전트를 Agent 도구로 실행해 정확성·일관성·완결성·근거/형식을 점검하고 **통과/보류** 판정을 받는다. (이 에이전트는 원본을 수정하지 않고 문제만 지적한다.)
   - **보류**면 지적사항을 반영해 `reports/$ARGUMENTS.md`를 보완한 뒤 재검증한다.
3. **PPTX 내보내기** — `report-pptx` 스킬을 사용해 `reports/$ARGUMENTS.pptx`를 생성한다.
   (스킬이 마크다운을 콘텐츠 JSON으로 정규화 → 번들 스크립트로 렌더링한다.)
4. **결과 보고** — 저장 경로와 검증 판정을 사용자에게 알린다.

## 가드레일 (반드시 준수)

- PPTX에는 **투자 행동 단정(매수/매도/목표가/비중조절)을 싣지 않는다** — 근거 정리까지만.
- 모든 수치에 출처, 못 구한 값은 "확인 불가", 루머는 "[미확인]".
- 표지 상단 "무료 공개 데이터 기반 학습용", 마지막 슬라이드 하단 데이터 출처·기준일 목록.

> 빌드에 `python-pptx`가 필요하다. 없으면 `python3 -m pip install python-pptx`.
