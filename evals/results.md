# Eval Results
Generated: 2026-12-03 18:28
Development regression cases, not held-out agent performance. MAE is N/A where a fixture has no expected shares: that means not measured, not zero error.

## 12.1 Contribution Accuracy
| Fixture | Status | MAE % | What is checked | Errors |
|---------|--------|-------|-----------------|--------|
| even_4 | ✅ PASS | 0.0 | shares of 4 members within 10 pts | — |
| freerider | ✅ PASS | N/A | m4 flagged_low=True | — |
| late_surge | ✅ PASS | N/A | m2 late_surge=True | — |
| reformat_bomb | ✅ PASS | N/A | reformat-only author scores ~0 | — |
| lockfile_dump | ✅ PASS | N/A | commit flag lockfile | — |
| comment_padding | ✅ PASS | N/A | commit flag comment_heavy | — |
| duplicate_padding | ✅ PASS | N/A | commit flag duplicate_lines | — |
| email_split | ✅ PASS | N/A | unassigned identities = 0 | — |
| bot_and_merge | ✅ PASS | 0.0 | shares of 2 members within 10 pts; commit flag bot; commit flag merge | — |
| two_person | ✅ PASS | N/A | m1 share > m2 | — |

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
