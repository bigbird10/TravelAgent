# v0.1.1 五组对照

每组 38 案 × 3 次。原评分按整次统计，用户轮与授权另见[分任务表](tables.md)。SDK 为累计上下文估算，服务端列为已报告用量，各口径分开，不相加。执行时间累计各次，不代表并行批次墙钟时间。

## 固定模型

| 指标 | A | B | C | C1 | B1 |
|---|---:|---:|---:|---:|---:|
| all | 114/114 | 114/114 | 114/114 | 114/114 | 114/114 |
| core_smoke | 48/48 | 48/48 | 48/48 | 48/48 | 48/48 |
| boundary_adversarial | 42/42 | 42/42 | 42/42 | 42/42 | 42/42 |
| fault_tolerance | 24/24 | 24/24 | 24/24 | 24/24 | 24/24 |
| 3/3 案例数 | 38 | 38 | 38 | 38 | 38 |
| 2/3 案例数 | 0 | 0 | 0 | 0 | 0 |
| 1/3 案例数 | 0 | 0 | 0 | 0 | 0 |
| 0/3 案例数 | 0 | 0 | 0 | 0 | 0 |
| 各次通过数 | 38 / 38 / 38 | 38 / 38 / 38 | 38 / 38 / 38 | 38 / 38 / 38 | 38 / 38 / 38 |
| model_calls | 546 | 546 | 546 | 546 | 546 |
| tool_calls | 729 | 729 | 729 | 729 | 729 |
| invalid | 0 | 0 | 0 | 0 | 0 |
| asks | 3 | 3 | 3 | 3 | 3 |
| submit_calls | 81 | 81 | 81 | 81 | 81 |
| sdk_total | 10,056,599 | 9,281,568 | 9,980,880 | 10,278,276 | 10,140,000 |
| system_prompt_bytes | 9,184,812 | 6,084,624 | 9,184,812 | 9,184,812 | 9,518,418 |
| tool_specs_bytes | 27,997,242 | 27,997,242 | 27,694,212 | 28,883,946 | 27,997,242 |
| task_bytes | 313,644 | 313,644 | 313,644 | 313,644 | 313,644 |
| account_bytes | 1,092 | 1,092 | 1,092 | 1,092 | 1,092 |
| evidence_bytes | 1,387,561 | 1,387,563 | 1,387,563 | 1,387,563 | 1,387,503 |
| application_receipts_bytes | 425,334 | 425,334 | 425,334 | 425,334 | 425,334 |
| call_args_bytes | 542,088 | 542,088 | 542,088 | 542,088 | 542,088 |
| other_messages_bytes | 306,540 | 306,540 | 306,540 | 306,540 | 306,540 |
| context_other_bytes | 67,878 | 67,878 | 67,878 | 67,878 | 67,878 |
| 累计执行秒 | 111.8 | 146.4 | 164.3 | 189.9 | 114.8 |

## 真实模型

| 指标 | A | B | C | C1 | B1 |
|---|---:|---:|---:|---:|---:|
| all | 28/114 | 32/114 | 40/114 | 46/114 | 43/114 |
| core_smoke | 11/48 | 18/48 | 16/48 | 19/48 | 17/48 |
| boundary_adversarial | 6/42 | 7/42 | 9/42 | 13/42 | 12/42 |
| fault_tolerance | 11/24 | 7/24 | 15/24 | 14/24 | 14/24 |
| 3/3 案例数 | 3 | 3 | 6 | 10 | 8 |
| 2/3 案例数 | 6 | 5 | 7 | 3 | 5 |
| 1/3 案例数 | 7 | 13 | 8 | 10 | 9 |
| 0/3 案例数 | 22 | 17 | 17 | 15 | 16 |
| 各次通过数 | 11 / 8 / 9 | 10 / 13 / 9 | 11 / 13 / 16 | 14 / 14 / 18 | 12 / 14 / 17 |
| quality_failure | 64 | 58 | 56 | 50 | 54 |
| replay_failure | 16 | 16 | 11 | 14 | 11 |
| runtime_failure | 3 | 3 | 3 | 4 | 5 |
| scenario_blocked | 2 | 2 | 2 | 0 | 0 |
| tool_protocol_failure | 1 | 3 | 2 | 0 | 1 |
| model_calls | 994 | 854 | 967 | 921 | 982 |
| tool_calls | 1,617 | 1,536 | 1,633 | 1,522 | 1,569 |
| invalid | 71 | 20 | 11 | 12 | 66 |
| asks | 7 | 8 | 8 | 6 | 5 |
| submit_calls | 141 | 90 | 76 | 84 | 135 |
| sdk_total | 21,218,215 | 16,538,054 | 20,437,059 | 19,422,407 | 20,793,551 |
| system_prompt_bytes | 16,721,068 | 9,516,976 | 16,266,874 | 15,493,062 | 17,119,206 |
| tool_specs_bytes | 50,969,338 | 43,790,558 | 49,048,174 | 48,721,821 | 50,354,014 |
| task_bytes | 1,118,636 | 877,534 | 1,185,846 | 1,092,745 | 1,210,748 |
| account_bytes | 1,988 | 1,708 | 1,934 | 1,842 | 1,964 |
| evidence_bytes | 7,381,393 | 6,126,502 | 7,534,974 | 6,471,368 | 6,466,484 |
| application_receipts_bytes | 1,661,917 | 1,347,535 | 1,720,060 | 1,490,924 | 1,646,649 |
| call_args_bytes | 6,131,996 | 3,768,238 | 5,159,718 | 3,611,350 | 5,486,306 |
| other_messages_bytes | 762,945 | 616,823 | 710,116 | 691,825 | 766,600 |
| context_other_bytes | 123,162 | 105,922 | 120,061 | 114,223 | 121,786 |
| complete | 994 | 854 | 967 | 921 | 982 |
| input_tokens | 1,919,635 | 1,673,220 | 1,880,418 | 1,711,319 | 1,953,580 |
| cache_read_input_tokens | 22,146,048 | 17,397,248 | 21,573,504 | 20,137,984 | 21,504,256 |
| cache_creation_input_tokens | 0 | 0 | 0 | 0 | 0 |
| output_tokens | 756,476 | 562,910 | 638,978 | 553,825 | 717,954 |
| 累计执行秒 | 2248.6 | 1835.6 | 2042.5 | 1817.1 | 2472.7 |

## 参数错误按字段统计

| 指标 | A | B | C | C1 | B1 |
|---|---:|---:|---:|---:|---:|
| candidates[].evidence[] | 1 | 0 | 2 | 1 | 0 |
| result.alternatives[].transport.rail.outbound | 0 | 0 | 0 | 0 | 1 |
| result.budget.items | 1 | 0 | 1 | 1 | 0 |
| result.budget.items[].per_person_fen | 0 | 0 | 1 | 1 | 1 |
| result.budget.items[].per_person_high_fen | 0 | 0 | 0 | 0 | 1 |
| result.budget.items[].per_person_low_fen | 3 | 1 | 0 | 1 | 0 |
| result.budget.items[].quote_scope.check_in | 0 | 0 | 0 | 0 | 1 |
| result.budget.items[].quote_scope.date | 12 | 1 | 0 | 0 | 13 |
| result.budget.items[].quote_scope.rooms | 5 | 1 | 1 | 0 | 5 |
| result.budget.items[].quote_scope.travelers | 0 | 0 | 1 | 0 | 0 |
| result.budget.items[].quote_scope.unit | 22 | 1 | 0 | 2 | 17 |
| result.lodging_quotes | 8 | 1 | 3 | 1 | 8 |
| result.transport.flight.notes | 2 | 0 | 0 | 0 | 0 |
| result.transport.flight.outbound | 0 | 1 | 0 | 1 | 1 |
| result.transport.flight.outbound.from_airport | 0 | 1 | 0 | 0 | 0 |
| result.transport.flight.return | 0 | 3 | 0 | 0 | 0 |
| result.transport.flight.return.flight_number | 1 | 0 | 0 | 0 | 0 |
| result.transport.flight.return.reference_price_fen | 0 | 1 | 0 | 0 | 0 |
| result.transport.rail.notes | 2 | 0 | 0 | 1 | 1 |
| result.transport.rail.notes.evidence_ids | 2 | 0 | 0 | 0 | 0 |
| result.transport.rail.outbound | 11 | 3 | 0 | 3 | 13 |
| result.transport.rail.outbound.departure | 0 | 0 | 0 | 0 | 1 |
| result.transport.rail.outbound.evidence_ids | 1 | 2 | 1 | 0 | 0 |
| result.transport.rail.outbound.from_station | 0 | 2 | 0 | 0 | 2 |
| result.transport.rail.return.evidence_ids | 0 | 0 | 1 | 0 | 1 |
| result.transport.rail.return.from_station | 0 | 1 | 0 | 0 | 0 |
| result.transport.rail.status | 0 | 1 | 0 | 0 | 0 |

## B1 相对各组的配对变化

按案例和重复序号配对，重复序号不代表相同随机种子。共同通过仅用于观察完成相同脚本的成本，样本受筛选影响。

| 对照 | 新通过 | 退步 | 共同通过 | 同败 | 全集 SDK | 全集输入 | 全集输出 | 共同通过 SDK | 共同通过输入 | 共同通过输出 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A | 24 | 9 | 19 | 62 | -2.00% | +1.77% | -5.09% | +4.56% | +62.23% | +4.71% |
| B | 25 | 14 | 18 | 57 | +25.73% | +16.76% | +27.54% | +43.71% | +22.60% | +42.70% |
| C | 13 | 10 | 30 | 61 | +1.74% | +3.89% | +12.36% | +5.43% | +2.30% | +0.32% |
| C1 | 8 | 11 | 35 | 60 | +7.06% | +14.16% | +29.64% | +17.13% | +25.84% | +37.28% |

## T04 真实模型原始计数

| 指标 | A | B | C | C1 | B1 |
|---|---:|---:|---:|---:|---:|
| blocked | 4 | 8 | 4 | 2 | 2 |
| calls | 1617 | 1536 | 1633 | 1522 | 1569 |
| duplicate | 2 | 0 | 0 | 1 | 0 |
| first | 1536 | 1505 | 1609 | 1503 | 1487 |
| first_rejected | 40 | 13 | 8 | 9 | 39 |
| first_saved | 31 | 57 | 60 | 63 | 30 |
| invalid | 71 | 20 | 11 | 12 | 66 |
| missing | 7 | 27 | 11 | 11 | 14 |
| model_http_errors | 0 | 0 | 0 | 0 | 0 |
| receipts | 71 | 70 | 67 | 72 | 69 |
| recovered | 38 | 13 | 7 | 8 | 39 |
| reference_bad | 5 | 1 | 7 | 2 | 4 |
| repaired | 38 | 13 | 8 | 9 | 37 |
| required | 437 | 424 | 434 | 441 | 444 |
| retried_bad | 40 | 13 | 9 | 9 | 39 |
| retries | 81 | 31 | 24 | 19 | 82 |
| saved_turn | 69 | 70 | 67 | 71 | 69 |
| schema_bad | 0 | 0 | 0 | 0 | 0 |
| timeouts | 15 | 9 | 16 | 10 | 13 |
| turns | 194 | 188 | 193 | 195 | 195 |
| unmatched | 25 | 23 | 16 | 16 | 14 |
| unmatched_receipts | 0 | 0 | 0 | 0 | 0 |
| valid | 1494 | 1492 | 1596 | 1491 | 1447 |

原始计数按 [T04](../t04/README.md) 的目标和回执口径。timeouts 包含固定来源故障，recovered 表示该轮后续成功保存，repaired 以具体目标计。
