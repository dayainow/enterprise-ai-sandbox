# 재개 기록

## 1 · 한 건 대조

`python3 -m sandbox --db .sandbox/check.db --note '창고에 G2 발행 여부 문의'` 후 메모 없이 재실행했다. 예상대로 PO-17과 INV-17의 발주·청구 100개에 G1 80개, HOLD, 부족 20개였다. SQLite에서 한 행, 최초와 최신 근거 동일, 메모 한 건을 확인했다. 원자료는 examples/s1에 있다. 다음은 불완전 조회와 한국어 문장 추출 반례다.
