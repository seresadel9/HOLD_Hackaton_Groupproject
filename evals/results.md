# Eval Results
Generated: 2026-12-03 15:08
Development regression cases, not held-out agent performance. N/A means expected shares were not supplied; it does not mean zero error.

## 12.1 Contribution Accuracy
| Fixture | Status | MAE % | Notes |
|---------|--------|-------|-------|
| even_4 | ✅ PASS | 0.0 | — |
| freerider | ✅ PASS | N/A | — |
| late_surge | ✅ PASS | N/A | — |
| reformat_bomb | ✅ PASS | N/A | — |
| lockfile_dump | ✅ PASS | N/A | — |
| comment_padding | ✅ PASS | N/A | — |
| duplicate_padding | ✅ PASS | N/A | — |
| email_split | ✅ PASS | N/A | — |
| bot_and_merge | ✅ PASS | 0.0 | — |
| two_person | ✅ PASS | N/A | — |

**Pass rate: 10/10**

## 12.2 Negotiation Correctness
**Pass rate: 10/10**

| Case | Status | Got | Expected | Note |
|------|--------|-----|----------|------|
| N1 | ✅ | grant | grant | max_D=33, grant 12 |
| N2 | ✅ | counter | counter | max_D=2, counter |
| N3 | ✅ | refuse | refuse | max_D=-5, refuse not_enough_time |
| N4 | ✅ | refuse | refuse | deferral_limit |
| N5 | ✅ | grant | grant | just barely grant boundary |
| N6 | ✅ | grant | grant | remaining_hours=0 |
| N7 | ✅ | invalid | invalid | requested_hours=0 |
| N8 | ✅ | invalid | invalid | requested_hours>168 |
| N9 | ✅ | refuse | refuse | tiny hours_left, refuse |
| N10 | ✅ | counter | counter | max_D=floor(3.4)=3, counter with 3 |
