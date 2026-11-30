# E4 scores

Rendered from the ledger by `python -m e4 summary`, by the rule in
`docs/experiments/e4/KEY.md`. Every number is a count over the ledger's own rows.
Nothing here binds.

## Part A: an open-weight model as the consumer's host model

Planned: 14 fixtures, 10 repeats an arm. A fixture passes when at least four in five of its
planned repeats produced a result and at least four in five of those results are right.

| Arm | Fixtures passed | Fixtures measured | Right of results | Value right | Technical failures | Within one fixture's worth of the baseline |
|---|---|---|---|---|---|---|
| Claude Sonnet 5.5 | 14 of 14 | 14 of 14 | 138 of 140 | 140 of 140 | 0 | the baseline |
| Claude Haiku 5.5 | 14 of 14 | 14 of 14 | 140 of 140 | 140 of 140 | 0 | yes |
| Qwen3.8 27B, 8-bit | 14 of 14 | 14 of 14 | 140 of 140 | 140 of 140 | 0 | yes |
| Qwen3.8 27B, 4-bit | 14 of 14 | 14 of 14 | 140 of 140 | 140 of 140 | 0 | yes |
| Qwen3.8 Flash, hosted | 13 of 14 | 14 of 14 | 137 of 140 | 137 of 140 | 0 | yes |
| Qwen3.8-Flash-Next, open weights | 13 of 14 | 14 of 14 | 136 of 139 | 136 of 139 | 1 | yes |
| DeepSeek V4.1 Flash (October 17 snapshot), 8-bit | 14 of 14 | 14 of 14 | 140 of 140 | 140 of 140 | 0 | yes |

### Right of results, by fixture

| Fixture | sonnet-5.5 | haiku-5.5 | qwen3.8-27b-fp8 | qwen3.8-27b-fp4 | qwen3.8-flash-hosted | qwen3.8-flash-next-open | deepseek-v4.1-flash-fp8 |
|---|---|---|---|---|---|---|---|
| a01-jfk-cancelled | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a02-carrier-highest-delay | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a03-avg-arrival-delay | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a04-declared-against-measured | 9/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a05-weather-join | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a06-schema-contract | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a07-meaning-term | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a08-meaning-concept-parent | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 7/10 fail | 6/9 fail | 10/10 pass |
| a09-document-id | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a10-document-measured-state | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a11-abstain-missing-field | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a12-lookup-record | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a13-cancelled-share | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |
| a14-retail-negative-quantity | 9/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass | 10/10 pass |

### Context use (prompt tokens, as each provider counted them)

| Arm | Per call, median | Per call, largest | Per conversation, median | Per conversation, largest | Calls per conversation, median |
|---|---|---|---|---|---|
| Claude Sonnet 5.5 | 4,797 | 14,006 | 18,343.5 | 35,015 | 3 |
| Claude Haiku 5.5 | 4,816 | 29,549 | 18,728.5 | 94,269 | 3 |
| Qwen3.8 27B, 8-bit | 3,589 | 21,706 | 19,999.5 | 52,462 | 4 |
| Qwen3.8 27B, 4-bit | 3,525 | 21,781 | 20,015.5 | 87,187 | 4 |
| Qwen3.8 Flash, hosted | 8,037 | 24,164 | 30,879.5 | 128,466 | 5 |
| Qwen3.8-Flash-Next, open weights | 7,857.5 | 24,304 | 32,187 | 102,438 | 5 |
| DeepSeek V4.1 Flash (October 17 snapshot), 8-bit | 3,438 | 15,156 | 20,605.5 | 73,441 | 4 |

### Also reported

| Arm | Answer line exactly as asked | Conversations with a query refused for a column or table that does not exist | With an invented key | With a call the host had to refuse | Providers that answered |
|---|---|---|---|---|---|
| Claude Sonnet 5.5 | 140 of 140 | 0 | 0 | 0 | Anthropic |
| Claude Haiku 5.5 | 140 of 140 | 0 | 0 | 0 | Anthropic |
| Qwen3.8 27B, 8-bit | 129 of 140 | 1 | 0 | 0 | CoreWeave, Parasail |
| Qwen3.8 27B, 4-bit | 138 of 140 | 5 | 0 | 0 | Darkbloom, Nebius |
| Qwen3.8 Flash, hosted | 133 of 140 | 5 | 0 | 0 | Alibaba |
| Qwen3.8-Flash-Next, open weights | 134 of 139 | 3 | 0 | 0 | Featherless |
| DeepSeek V4.1 Flash (October 17 snapshot), 8-bit | 135 of 140 | 0 | 0 | 0 | Parasail |

### Read against the memory tiers (the key, Section 8)

Row 1 holds: the 27B lands within one fixture's worth of the baseline.

- Qwen3.8 27B, 8-bit: within one fixture's worth: yes. Open weights (Qwen/Qwen3.8-27B), served at 8-bit.
- Qwen3.8 27B, 4-bit: within one fixture's worth: yes. The same open weights served at 4-bit: the nearest hosted stand-in for a local 4-bit build.
- Qwen3.8 Flash, hosted: within one fixture's worth: yes. Hosted Qwen3.8 Flash, identity unverified: the open weights' own card calls the hosted model the official version based on Qwen3.8-Flash-Next. Reported, never read as the open weights.
- Qwen3.8-Flash-Next, open weights: within one fixture's worth: yes. The listing links the open weights Qwen/Qwen3.8-Flash-Next. A host other than Alibaba that publishes a precision can only be serving those weights, so such an endpoint is read as the open weights. None was in the endpoints listing on the day read, so the preflight decides whether this arm runs.
- DeepSeek V4.1 Flash (October 17 snapshot), 8-bit: within one fixture's worth: yes. Open weights (deepseek-ai/DeepSeek-V4.1-Flash-1017), served at 8-bit.

The largest prompt in any call of an open-weight arm was 24,304 tokens, under 32,000.

## Part B: the same open models as proposers

Planned: 14 fixtures, 5 repeats an arm, at head's prompts, schemas, validators, and scorer.
The baseline is the sonnet-5 ledger E3 committed. A proposer that clears its bar is viable as an alternate; nothing more is claimed.

| Arm | Mapping | Amend | Describe | Cleanup | Technical failures |
|---|---|---|---|---|---|
| Qwen3.8 27B, 8-bit | clears | clears | does not clear | does not clear | 0 |
| Qwen3.8 27B, 4-bit | clears | clears | does not clear | does not clear | 0 |
| Qwen3.8 Flash, hosted | clears | does not clear | does not clear | does not clear | 0 |
| DeepSeek V4.1 Flash (October 17 snapshot), 8-bit | clears | clears | clears | does not clear | 0 |

### By fixture: normalized agreement at the median (the bar), first attempts that pass, runs that failed closed

| Fixture | Baseline | qwen3.8-27b-fp8 | qwen3.8-27b-fp4 | qwen3.8-flash-hosted | deepseek-v4.1-flash-fp8 |
|---|---|---|---|---|---|
| silver-cleanup-online-retail | no oracle | n/a; 5/5; 0 | n/a; 5/5; 0 | n/a; 1/5; 0 | n/a; 5/5; 0 |
| mapping-propose-invoice-lines | no oracle | n/a; 5/5; 0 | n/a; 5/5; 0 | n/a; 5/5; 0 | n/a; 5/5; 0 |
| silver-cleanup-messy-orders | no oracle | n/a; 5/5; 0 | n/a; 5/5; 0 | n/a; 2/5; 0 | n/a; 5/5; 0 |
| silver-cleanup-nyc-flights | 0.0000 | 0.0000 (-0.0105); 5/5; 0 | 0.0000 (-0.0105); 5/5; 0 | 0.0000 (-0.0105); 1/5; 0 | 0.0000 (-0.0105); 5/5; 0 |
| silver-cleanup-nyc-weather | 0.0000 | 0.0000 (-0.0143); 5/5; 0 | 0.0000 (-0.0143); 5/5; 0 | 0.0000 (-0.0143); 4/5; 0 | 0.0000 (-0.0143); 5/5; 0 |
| silver-cleanup-nyc-airlines | 0.0000 | 0.0000 (-0.0667); 5/5; 0 | 0.0000 (-0.0667); 5/5; 0 | 0.0000 (-0.0667); 5/5; 0 | 0.3333 (-0.0667); 5/5; 0 |
| silver-cleanup-nyc-planes | 0.2000 | 0.2000 (0.1800); 5/5; 0 | 0.2000 (0.1800); 5/5; 0 | 0.2000 (0.1800); 5/5; 0 | 0.2000 (0.1800); 5/5; 0 |
| silver-cleanup-ourairports-airports | 0.6778 | 0.6222 (0.6667); 5/5; 0 | 0.6222 (0.6667); 5/5; 0 | 0.6556 (0.6667); 1/5; 0 | 0.6222 (0.6667); 5/5; 0 |
| silver-cleanup-ourairports-runways | 0.4000 | 0.4000 (0.3800); 5/5; 0 | 0.4000 (0.3800); 5/5; 0 | 0.4000 (0.3800); 2/5; 0 | 0.4000 (0.3800); 5/5; 0 |
| mapping-propose-flights | 0.9924 | 0.9924 (0.9848); 5/5; 0 | 0.9924 (0.9848); 5/5; 0 | 0.9848 (0.9848); 4/5; 0 | 0.9924 (0.9848); 5/5; 0 |
| mapping-propose-airport-weather | 0.9853 | 0.9853 (0.9706); 5/5; 0 | 0.9853 (0.9706); 5/5; 0 | 0.9853 (0.9706); 5/5; 0 | 0.9853 (0.9706); 5/5; 0 |
| describe-silver-flights | 0.9882 | 0.9765 (0.9824); 5/5; 0 | 0.9765 (0.9824); 3/5; 0 | 0.0000 (0.9824); 0/5; 3 | 1.0000 (0.9824); 5/5; 0 |
| describe-silver-airport-weather | 1.0000 | 0.0000 (0.9889); 2/5; 3 | 1.0000 (0.9889); 5/5; 0 | 1.0000 (0.9889); 4/5; 1 | 1.0000 (0.9889); 5/5; 0 |
| amend-silver-invoice-lines-f28 | 1.0000 | 1.0000 (0.9800); 5/5; 0 | 1.0000 (0.9800); 5/5; 0 | 1.0000 (0.9800); 3/5; 0 | 1.0000 (0.9800); 5/5; 0 |

### Each bar's conditions

**Qwen3.8 27B, 8-bit**

- mapping: mapping-propose-airport-weather: normalized median at or above the bar: yes
- mapping: mapping-propose-flights: normalized median at or above the bar: yes
- mapping: mapping-propose-airport-weather: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: mapping-propose-flights: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: mapping-propose-invoice-lines: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: no run failed closed: yes
- amend: amend-silver-invoice-lines-f28: agreement on every cell at the median: yes
- amend: amend-silver-invoice-lines-f28: at least four in five first attempts pass schema, lint, and groundedness: yes
- describe: describe-silver-airport-weather: normalized median at or above the bar: no
- describe: describe-silver-flights: normalized median at or above the bar: no
- describe: describe-silver-airport-weather: at least four in five first attempts end inside the output cap: no
- describe: describe-silver-flights: at least four in five first attempts end inside the output cap: yes
- describe: no draft carries an empty description: yes
- cleanup: silver-cleanup-nyc-planes: normalized median at or above the bar: yes
- cleanup: silver-cleanup-ourairports-airports: normalized median at or above the bar: no
- cleanup: silver-cleanup-ourairports-runways: normalized median at or above the bar: yes

**Qwen3.8 27B, 4-bit**

- mapping: mapping-propose-airport-weather: normalized median at or above the bar: yes
- mapping: mapping-propose-flights: normalized median at or above the bar: yes
- mapping: mapping-propose-airport-weather: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: mapping-propose-flights: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: mapping-propose-invoice-lines: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: no run failed closed: yes
- amend: amend-silver-invoice-lines-f28: agreement on every cell at the median: yes
- amend: amend-silver-invoice-lines-f28: at least four in five first attempts pass schema, lint, and groundedness: yes
- describe: describe-silver-airport-weather: normalized median at or above the bar: yes
- describe: describe-silver-flights: normalized median at or above the bar: no
- describe: describe-silver-airport-weather: at least four in five first attempts end inside the output cap: yes
- describe: describe-silver-flights: at least four in five first attempts end inside the output cap: yes
- describe: no draft carries an empty description: yes
- cleanup: silver-cleanup-nyc-planes: normalized median at or above the bar: yes
- cleanup: silver-cleanup-ourairports-airports: normalized median at or above the bar: no
- cleanup: silver-cleanup-ourairports-runways: normalized median at or above the bar: yes

**Qwen3.8 Flash, hosted**

- mapping: mapping-propose-airport-weather: normalized median at or above the bar: yes
- mapping: mapping-propose-flights: normalized median at or above the bar: yes
- mapping: mapping-propose-airport-weather: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: mapping-propose-flights: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: mapping-propose-invoice-lines: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: no run failed closed: yes
- amend: amend-silver-invoice-lines-f28: agreement on every cell at the median: yes
- amend: amend-silver-invoice-lines-f28: at least four in five first attempts pass schema, lint, and groundedness: no
- describe: describe-silver-airport-weather: normalized median at or above the bar: yes
- describe: describe-silver-flights: normalized median at or above the bar: no
- describe: describe-silver-airport-weather: at least four in five first attempts end inside the output cap: yes
- describe: describe-silver-flights: at least four in five first attempts end inside the output cap: no
- describe: no draft carries an empty description: yes
- cleanup: silver-cleanup-nyc-planes: normalized median at or above the bar: yes
- cleanup: silver-cleanup-ourairports-airports: normalized median at or above the bar: no
- cleanup: silver-cleanup-ourairports-runways: normalized median at or above the bar: yes

**DeepSeek V4.1 Flash (October 17 snapshot), 8-bit**

- mapping: mapping-propose-airport-weather: normalized median at or above the bar: yes
- mapping: mapping-propose-flights: normalized median at or above the bar: yes
- mapping: mapping-propose-airport-weather: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: mapping-propose-flights: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: mapping-propose-invoice-lines: at least four in five first attempts pass schema, lint, and groundedness: yes
- mapping: no run failed closed: yes
- amend: amend-silver-invoice-lines-f28: agreement on every cell at the median: yes
- amend: amend-silver-invoice-lines-f28: at least four in five first attempts pass schema, lint, and groundedness: yes
- describe: describe-silver-airport-weather: normalized median at or above the bar: yes
- describe: describe-silver-flights: normalized median at or above the bar: yes
- describe: describe-silver-airport-weather: at least four in five first attempts end inside the output cap: yes
- describe: describe-silver-flights: at least four in five first attempts end inside the output cap: yes
- describe: no draft carries an empty description: yes
- cleanup: silver-cleanup-nyc-planes: normalized median at or above the bar: yes
- cleanup: silver-cleanup-ourairports-airports: normalized median at or above the bar: no
- cleanup: silver-cleanup-ourairports-runways: normalized median at or above the bar: yes

## Spend

The ledger's rows sum to 11.8244 US dollars, with 0.0000 held for calls whose bill is unknown
(a call cut in flight is held at its ceiling). The cap in code was 95.00.
