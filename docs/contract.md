# Canonical API & Engine Contract — Night Watch

> **Contract Revision:** `v1.1`  
> **Status:** `APPROVED` (updated per A2 Issue #2 spec audit)  
> **Authoritative Sources:**
> - `docs/problem/Night_Watch_Problem_Statement.pdf` (SHA256: `DDDC3...`)
> - `docs/problem/Night_Watch_Rule_Language.pdf` (SHA256: `430BD...`)
> - `docs/problem/Night_Watch_Night_0.json` (SHA256: `D6519...`)

---

## 1. HTTP Endpoints & Timing

| Method | Path | Success Response | Notes |
|---|---|---|---|
| `GET` | `/health` | HTTP `200`, `{"status":"ok"}` | Must respond within 90s cold start; do not expose secrets/internals. |
| `POST` | `/decide` | HTTP `200`, `400`, `409`, or `422` JSON | Must respond within **8 seconds** (including any out-of-order wait). |

---

## 2. Request Envelope & Validation Precedence

Every `POST /decide` request body must be a JSON object (`dict`). Unknown extra fields on an event are **ignored** (not rejected, and not echoed).

### 2.1 Envelope Fields (required on every event)
- `session_id`: `str` (non-empty)
- `seq`: `int` (strictly `int`, NOT `bool`; `>= 1`)
- `type`: `str` (one of the 15 valid event types)
- `ts`: `str` matching `YYYY-MM-DDTHH:MM:SS+06:00` (valid calendar date/time, whole seconds, Bangladesh time)
- `received_at`: `str` matching `YYYY-MM-DDTHH:MM:SS+06:00` (valid calendar date/time, `received_at >= ts`; **never used by rules or pipeline**)

### 2.2 Event Types & Required Type-Specific Fields

| `type` | Category | Required Additional Fields |
|---|---|---|
| `SESSION_START` | Control | `config` (`night_start`, `night_end`, `hold_capacity_per_hour`, `gap_timeout_ms`, `accounts`, `rules`) |
| `SESSION_END` | Control | *(none)* |
| `RULES_UPDATE` | Control | `rules` (`version`, `default`, `rules`) |
| `LOGIN` | Non-money | `customer`, `device_id`, `geo`, `success` (`bool`) |
| `DEVICE_CHANGE` | Non-money | `customer`, `old_device_id`, `new_device_id` |
| `SIM_SWAP` | Non-money | `customer` |
| `PASSWORD_RESET` | Non-money | `customer`, `device_id`, `method` |
| `BENEFICIARY_ADD` | Non-money | `customer`, `beneficiary` (`account_id`, `bank`, `name`) |
| `ANALYST_VERDICT` | Non-money | `ref_seq` (`int`), `verdict` (`"FRAUD"` \| `"LEGIT"`) |
| `SALARY_CREDIT` | Money-in | `customer`, `account_id`, `amount` (`int > 0`), `source` |
| `REMITTANCE_IN` | Money-in | `customer`, `account_id`, `amount` (`int > 0`), `source_country` |
| `TRANSFER` | Money-out | `customer`, `account_id`, `amount` (`int > 0`), `rail` (`NPSB`\|`BEFTN`\|`RTGS`\|`INTERNAL`), `device_id`, `geo`, `counterparty` (`account_id`, `bank`, `name`, `first_seen` `YYYY-MM-DD` or `null`), `memo` (**optional**, may be absent or `null`) |
| `MFS_CASHOUT` | Money-out | `customer`, `account_id`, `amount` (`int > 0`), `agent_id`, `geo`, `memo` (**optional**, may be absent or `null`) |
| `CARD_TXN` | Money-out | `customer`, `account_id`, `amount` (`int > 0`), `card_id`, `merchant` (`id`, `category`, `country`), `entry_mode` (`ONLINE`\|`POS`) |
| `BILL_PAY` | Money-out | `customer`, `account_id`, `amount` (`int > 0`), `biller_category` |

**Customer block** (when required): `id` (`str`), `segment` (`STUDENT`\|`SALARIED`\|`BUSINESS`\|`ELDERLY`\|`EXPAT_FAMILY`\|`GENERAL`), `age_band` (`18-25`\|`26-35`\|`36-45`\|`46-59`\|`60+`), `account_age_days` (`int`), `last_active_days` (`int`), `avg_monthly_out` (`int >= 0`), `home_geo` (`str`).

### 2.3 Error Responses & Precedence

Validation precedence: `400` checks run **before** per-session `seq` coordination (`409 PAYLOAD_MISMATCH`, `409 STALE_SEQ`, duplicate replay), in the order: `MALFORMED_JSON` -> `MISSING_FIELD` -> `UNKNOWN_TYPE` -> `INVALID_FIELD` -> `UNKNOWN_SESSION` -> `UNKNOWN_ACCOUNT`. No `400` error ever mutates session state or consumes `seq`.

Error response body: `{"error": "<CODE>"}`.

| Status | `error` | Trigger & State Impact |
|---|---|---|
| `400` | `MALFORMED_JSON` | Body is not valid JSON or top-level value is not a JSON object. **No state change, not stored, does not consume `seq`.** |
| `400` | `MISSING_FIELD` | A required field (envelope or type-specific or nested required key) is absent OR its value is `null` (except `memo` and `counterparty.first_seen` where key must be present and value is `YYYY-MM-DD` or `null`). **No state change.** |
| `400` | `UNKNOWN_TYPE` | `type` is present/string but not one of the 15 valid event types. **No state change.** |
| `400` | `INVALID_FIELD` | Wrong JSON type (remember Python `isinstance(True, int)` is `True` — reject `bool` for `int`!), non-positive `amount`, negative balance/capacity/days where invalid, unknown enum (`rail`, `segment`, `age_band`, `entry_mode`, `verdict`), malformed timestamp/date, `seq < 1`. **No state change.** |
| `400` | `UNKNOWN_SESSION` | `type != "SESSION_START"` and `session_id` has had no `SESSION_START` (note: check `400` syntax/types before `UNKNOWN_SESSION`, or `UNKNOWN_SESSION` when `session_id` not started). **No state change.** |
| `400` | `UNKNOWN_ACCOUNT` | Money event's `account_id`, or `counterparty.account_id` on `INTERNAL` `TRANSFER`, is not in `config.accounts`. **No state change.** |
| `409` | `PAYLOAD_MISMATCH` | `seq` already seen (processed OR currently buffered/waiting) with a structurally different JSON payload. |
| `409` | `STALE_SEQ` | Valid event arrives for `seq < next_expected_seq` whose slot was already skipped (`gap_timeout_ms` expired) and never processed. |
| `422` | `COMPILATION_FAILED` | `SESSION_START` or `RULES_UPDATE` ruleset could not be compiled. **Consumes `seq`'s turn** and is stored for duplicate replay. On failed `SESSION_START`, session exists with `config` and `accounts` and **empty rules** (falls back to `default`). On failed `RULES_UPDATE`, **previous ruleset remains active**. |

---

## 3. Ordering, Gap Timeout, Deduplication & Concurrency

1. **Isolation:** Every `session_id` has completely separate state, accounts, history, holds, freezes, and `seq` counter.
2. **Start:** `seq = 1` is always `SESSION_START`, sent alone by the grader before anything else in that night.
3. **In-order execution:** Events execute strictly in order `seq = 1, 2, ..., N`.
4. **Out-of-order & Gap Timeout:** When an event with `seq > next_expected_seq` arrives, it waits in the per-session buffer and records `gap_first_seen[m] = loop.time()` for each unarrived missing slot `m < seq`. The gap timer uses the **server monotonic clock** (`loop.time()`). When `head_missing = next_expected_seq` reaches `gap_first_seen[head_missing] + config.gap_timeout_ms` (`1500` ms), `head_missing` (and any immediately following missing slots whose own `1500` ms deadline from `gap_first_seen` has also elapsed) are skipped as `409 STALE_SEQ`, and contiguous buffered events execute immediately. Any later arrival before a slot's deadline executes in order; any arrival after skipping gets `409 STALE_SEQ`. This ensures even 6+ stacked gaps in a single concurrent wave complete within ~1.5s (`<< 8s` HTTP timeout).
5. **Duplicates:** If the same `seq` arrives again with structurally identical parsed JSON payload (including any extra ignored fields, distinguishing `bool` from `int`, even after `RULES_UPDATE` or `422`), immediately return the exact stored response `(status, body)`. If it arrives concurrently while `seq` is still waiting/executing, await the first execution and return the identical response.

---

## 4. Bank Mechanics & 7-Step Decision Pipeline

For every valid, non-duplicate **non-money** event (except `SESSION_START`/`RULES_UPDATE` compile failure):
- Record the event in session history (for `ANALYST_VERDICT`, also resolve hold/confirmed fraud per §4.2).
- Return HTTP `200`:
  ```json
  {"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}
  ```

For every valid, non-duplicate **money** event, run steps 1–7 in order:
1. **Money coming in** (`SALARY_CREDIT`, `REMITTANCE_IN`): Credit `amount` to `account_id` (even if frozen). Respond `decision="APPROVE"`, `reason_codes=["NONE"]`, `matched_rules=[]`, `actions=[]`, `balance_after=<new_balance>`, `explanation="..."` (no `facts`, no rules run).
2. **Frozen account:** If `account_id` is frozen: `decision="DECLINE"`, `reason_codes=["ACCOUNT_FROZEN"]`, `matched_rules=[]`, `actions=[]`, `balance_after=<current_available_balance>`, `explanation="..."`. (No rules run.)
3. **Funds check:** If `available_balance < amount`: `decision="DECLINE"`, `reason_codes=["INSUFFICIENT_FUNDS"]`, `matched_rules=[]`, `actions=[]`, `balance_after=<current_available_balance>`, `explanation="..."`. (No rules run.)
4. **Rule engine:**
   - Collect all built-in facts and `f.*` features referenced by **all enabled rules** in the live ruleset (`facts` dict). Do NOT include `event.*` fields, disabled rules' facts, or facts no enabled rule reads. Missing facts map to `null` (`None`).
   - Sort enabled rules by `(priority ASC, id ASC)` (ascending Unicode code-point order for `id`).
   - Evaluate each rule:
     - If `when` is true: append `rule.id` to `matched_rules`.
     - If `stop == true`: stop checking further rules.
   - Final rule outcome before step 5:
     - When one or more rules match (**provisional team policy `[AMBIG-01]`**):
       - `matched_rules`: matched rule IDs in evaluation order (`priority` ASC, `id` ASC).
       - `decision`: highest risk severity among matched rules (`DECLINE > HOLD > APPROVE`).
       - `reason_codes`: unique non-`NONE` reason codes from matched rules in first-seen evaluation order; `["NONE"]` if all matched rules had reason `NONE`.
       - `freeze`: `true` iff final `decision == "DECLINE"` and any matched `DECLINE` rule had `freeze: true`.
     - If no rule matches: use `ruleset.default.decision` and `[ruleset.default.reason]`; `matched_rules = []`.
5. **Hold capacity:** If step 4 produced `HOLD`: check count of final `HOLD`s already recorded in the same **Dhaka clock hour** (based on event `ts`, e.g., `2026-12-10T23` -> hour `23` of that date). If `used_holds_in_hour >= config.hold_capacity_per_hour`:
   - `decision` becomes `"APPROVE"`
   - `reason_codes` becomes `["HOLD_CAPACITY_EXCEEDED"]`
   - `matched_rules` stays unchanged!
   - Does NOT consume hold capacity.
   - Otherwise (capacity available): increment that hour's used capacity (capacity is NEVER refunded even if analyst later says `FRAUD` or `LEGIT`).
6. **Freeze:** If final `decision == "DECLINE"` AND any matched `DECLINE` rule had `freeze: true`:
   - `actions = [{"type": "FREEZE", "account_id": account_id}]`
   - Mark `account_id` frozen for the rest of the night.
   - Otherwise `actions = []`.
7. **Apply and store:**
   - `APPROVE`: debit `amount` from `account_id`. If `TRANSFER` with `rail == "INTERNAL"`, immediately credit `amount` to `counterparty.account_id` (even if frozen!).
   - `HOLD`: reserve `amount` from `account_id` (available balance decreases by `amount`; open hold recorded under `seq`). Receiving `INTERNAL` account is NOT credited until `LEGIT`.
   - `DECLINE`: no balance change.
   - Set `balance_after` = available balance of `account_id` after this event.
   - Record event in history (all valid non-duplicate processed events enter history in `seq` order regardless of decision!).
   - Store response under `seq`.

### 4.1 Analyst Verdicts (`ANALYST_VERDICT`)
- Look up `ref_seq`:
  - If stored decision for `ref_seq` was `HOLD` and the hold is still open:
    - `FRAUD`: release reservation (sender available balance increases by `amount`).
    - `LEGIT`: capture reservation (sender available balance stays debited; if `ref_seq` was an `INTERNAL` `TRANSFER`, credit `counterparty.account_id` immediately).
    - Mark hold resolved (subsequent verdicts for same `ref_seq` have no money effect).
  - Additionally: if `verdict == "FRAUD"` and `ref_seq` was a `TRANSFER` (whether `APPROVE`, `HOLD`, or `DECLINE`, open or resolved): mark `counterparty.account_id` as `confirmed_fraud = true` for all future transfers to that payee.

---

## 5. Rule Language AST & Strict Evaluation Semantics

- **Compiled Rule:**
  ```json
  {
    "id": "R-ATO-02",
    "when": { ... },
    "then": { "decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": true },
    "stop": true
  }
  ```
- **Condition forms:**
  - `{"fact": "<keyword>", "op": "<op>", "value": <val>}`
  - `{"all": [c1, c2, ...]}` (empty `all` -> `true`)
  - `{"any": [c1, c2, ...]}` (empty `any` -> `false`)
  - `{"not": c}`
- **Operators & Strict Type Rules:**
  - Every operator except `is_missing` returns **`false`** if the fact is missing (`None`), or has an incompatible type for the operator/value! (Including `neq` and `not_in`!)
  - `bool` is NOT an `int` (`isinstance(v, bool)` must be checked BEFORE `isinstance(v, int)` in Python!).
  - `eq` / `neq`: exact same JSON type (`str`, `int` excluding `bool`, `bool`), exact equality (`str` case-sensitive, no trimming).
  - `gt` / `gte` / `lt` / `lte`: both fact and value must be `int` (not `bool`), arbitrary-precision integer comparison.
  - `in` / `not_in`: `value` is `list`; element matches only if same JSON type and equal (`bool` != `int`). Empty list: `in` -> `false`, `not_in` -> `true` (provided fact itself is present!).
  - `contains_any`: fact must be `str`; `value` is `list[str]`. Unicode **NFC normalize + `.lower()`** both fact and each element; true if any element is a substring of fact (`""` matches any present string). Empty list -> `false`.
  - `is_missing`: true iff fact is missing or `None`.

---

## 6. Complete Keyword Table & `features.py` Interface (A3 Contract)

### 6.1 Python Interface (`src/night_watch/models.py` -> `src/night_watch/features.py`)

`features.py` (owned by A3) MUST expose:
```python
def compute_facts(
    *,
    current_event: dict[str, Any],
    history: Sequence[StoredEvent],
    required_facts: set[str],
    account_balance: int | None,
    confirmed_fraud_payees: set[str],
    last_beneficiary_add_ts: dict[tuple[str, str], datetime],
) -> dict[str, Any]:
    """
    Compute every built-in fact and f.* feature in `required_facts` for `current_event`.
    Returns a dict mapping each keyword in `required_facts` (if it is a known built-in fact
    or f.* feature) to its computed value or None if missing.
    Unknown keywords or event.* paths are NOT computed here (evaluator treats unknown as missing).
    """
```

### 6.2 Built-in Facts (8 keywords)
1. `account.balance` (`int`): Available balance of `account_id` just before this event. Money-out events only (missing/`None` on others).
2. `txn.hour` (`int`): Dhaka hour (`0..23`) of `current_event["ts"]`. Money-out events only.
3. `txn.geo_is_home` (`bool`): `event.geo == event.customer.home_geo`. Money-out events that carry `geo` (`TRANSFER`, `MFS_CASHOUT`); missing on `CARD_TXN`, `BILL_PAY`, and non-money events.
4. `txn.amount_pct_of_monthly_avg` (`int`): `(amount * 100) // max(1, avg_monthly_out)` (exact integer floor division!). Money-out events only.
5. `counterparty.is_new` (`bool`): `counterparty.first_seen is None`. `TRANSFER` only; missing otherwise.
6. `counterparty.first_seen_days` (`int`): Calendar days in Dhaka (`Asia/Dhaka` / `+06:00`) from `date.fromisoformat(first_seen)` to `ts_dhaka.date()`: `(ts_dhaka.date() - first_seen_date).days`. Missing if `first_seen is None` or not `TRANSFER`.
7. `counterparty.confirmed_fraud` (`bool`): `counterparty.account_id in confirmed_fraud_payees`. `TRANSFER` only.
8. `counterparty.mins_since_beneficiary_add` (`int`): Whole minutes `int((current_ts - add_ts).total_seconds()) // 60` since `(customer.id, counterparty.account_id)` last had a `BENEFICIARY_ADD`. Missing if never added or not `TRANSFER`.

### 6.3 History Features (`f.*` — 49 exact keywords)
All windows `"in the W minutes before this event (both ends included)"` mean earlier event's `ts` satisfies `current_ts - timedelta(minutes=W) <= past_ts <= current_ts`.
Key rule: if `current_event` lacks the feature's join key (`account_id`, `customer.id`, `card_id`, `device_id`, `counterparty.account_id`), the feature is **missing (`None`)**! Note: `"values of different types differ"` means distinct counts distinguish `(type(val), val)`.
**"Minutes since"** = whole minutes rounded down: `int((current_ts - past_ts).total_seconds()) // 60`.

| Keyword | Types Included | Key | Filter / Aggregation | Window | Cur Event? | If None |
|---|---|---|---|---|---|---|
| `f.agents_90m` | `MFS_CASHOUT` | `account_id` | count distinct `event.agent_id` | 90m | **Yes** | `0` |
| `f.bills_20m` | `BILL_PAY` | `account_id` | count | 20m | No | `0` |
| `f.card_30m` | `CARD_TXN` | `card_id` | count | 30m | No | `0` |
| `f.card_cnt_5m` | `CARD_TXN` | `card_id` | count | 5m | No | `0` |
| `f.card_count_10m` | `CARD_TXN` | `card_id` | count | 10m | No | `0` |
| `f.card_max_120m` | `CARD_TXN` | `card_id` | max `event.amount` | 120m | **Yes** | `None` |
| `f.card_max_30m` | `CARD_TXN` | `card_id` | max `event.amount` | 30m | No | `None` |
| `f.card_txn_15m` | `CARD_TXN` | `card_id` | count | 15m | No | `0` |
| `f.cash_count_60m` | `MFS_CASHOUT` | `customer.id` | count | 60m | No | `0` |
| `f.cash_max_45m` | `MFS_CASHOUT` | `account_id` | max `event.amount` | 45m | No | `None` |
| `f.cashouts_10m` | `MFS_CASHOUT` | `account_id` | count | 10m | No | `0` |
| `f.cp_senders_30m` | `TRANSFER` | `counterparty.account_id` | count distinct `event.account_id` | 30m | **Yes** | `0` |
| `f.cust_amt_60m` | `TRANSFER`, `LOGIN` | `customer.id` | sum `event.amount` (skip if none) | 60m | No | `0` |
| `f.dev_big_60m` | `TRANSFER`, `MFS_CASHOUT` | `device_id` | count where `amount >= 10000` | 60m | No | `0` |
| `f.dev_fail_30m` | `LOGIN` | `device_id` | count where `success == false` | 30m | No | `0` |
| `f.dev_people_60m` | `LOGIN`, `TRANSFER` | `device_id` | count distinct `event.customer.id` | 60m | No | `0` |
| `f.devices_60m` | `LOGIN` | `customer.id` | count distinct `event.device_id` | 60m | No | `0` |
| `f.failed_25m` | `LOGIN` | `customer.id` | count where `success == false` | 25m | No | `0` |
| `f.failed_logins_{N}m` (`N`∈`20,30,45,60`) | `LOGIN` | `customer.id` | count where `success == false` | `N`m | No | `0` |
| `f.last_memo` | `TRANSFER` | `account_id` | `event.memo` of latest earlier | all | No | `None` |
| `f.last_out_memo` | `TRANSFER`, `MFS_CASHOUT` | `account_id` | `event.memo` of latest earlier | all | No | `None` |
| `f.last_reset_method` | `PASSWORD_RESET` | `customer.id` | `event.method` of latest earlier | all | No | `None` |
| `f.mins_since_device_change` | `DEVICE_CHANGE` | `customer.id` | mins since latest earlier | all | No | `None` |
| `f.mins_since_fail` | `LOGIN` (`success==false`) | `customer.id` | mins since latest earlier | all | No | `None` |
| `f.mins_since_login` | `LOGIN` (`success==true`) | `customer.id` | mins since latest earlier | all | No | `None` |
| `f.mins_since_out` | `TRANSFER`,`MFS_CASHOUT`,`CARD_TXN`,`BILL_PAY` | `account_id` | mins since latest earlier | all | No | `None` |
| `f.mins_since_reset` | `PASSWORD_RESET` | `customer.id` | mins since latest earlier | all | No | `None` |
| `f.mins_since_sim_swap` | `SIM_SWAP` | `customer.id` | mins since latest earlier | all | No | `None` |
| `f.new_device` | `DEVICE_CHANGE` | `customer.id` | `event.new_device_id` of latest earlier | all | No | `None` |
| `f.out_cnt_60m` | `TRANSFER`,`MFS_CASHOUT`,`CARD_TXN`,`BILL_PAY` | `account_id` | count | 60m | No | `0` |
| `f.out_count_{N}m` (`N`∈`10,15,20,25,30`) | `TRANSFER`,`MFS_CASHOUT`,`CARD_TXN`,`BILL_PAY` | `account_id` | count | `N`m | No | `0` |
| `f.out_new_sum_90m` | `TRANSFER` | `account_id` | sum `amount` where `counterparty.first_seen` missing/null | 90m | No | `0` |
| `f.out_sum_30m_inc` | `TRANSFER`,`MFS_CASHOUT`,`CARD_TXN`,`BILL_PAY` | `account_id` | sum `event.amount` | 30m | **Yes** | `0` |
| `f.out_sum_{N}m` (`N`∈`15,30,60,90`) | `TRANSFER`,`MFS_CASHOUT`,`CARD_TXN`,`BILL_PAY` | `account_id` | sum `event.amount` | `N`m | No | `0` |
| `f.payers_60m` | `TRANSFER` | `counterparty.account_id` | count distinct `event.account_id` | 60m | No | `0` |
| `f.senders_15m` | `TRANSFER` | `counterparty.account_id` | count distinct `event.account_id` | 15m | **Yes** | `0` |
| `f.senders_to_cp_60m` | `TRANSFER` | `counterparty.account_id` | count distinct `event.account_id` | 60m | **Yes** | `0` |
| `f.small_card_10m` | `CARD_TXN` | `card_id` | count where `amount <= 100` | 10m | No | `0` |
| `f.tr_max_60m` | `TRANSFER` | `account_id` | max `event.amount` | 60m | No | `None` |

---

## 7. Requirement Coverage Matrix

| Req ID | Official Source | Normalized Behavior | Priority | Owner | Test IDs | State |
|---|---|---|---|---|---|---|
| `R-001` | PS §5 | `GET /health` returns HTTP 200 `{"status":"ok"}` within 90s | P0 | A1 | `T-HEALTH` | pending |
| `R-002` | PS §7, §8.4 | Strict 400 error codes (`MALFORMED_JSON`, `MISSING_FIELD`, `INVALID_FIELD`, `UNKNOWN_TYPE`, `UNKNOWN_SESSION`, `UNKNOWN_ACCOUNT`) without state mutation | P0 | A1 | `T-VAL` | pending |
| `R-003` | PS §6, §8.4 | Per-session `seq` ordering, `gap_timeout_ms` (1500ms) skip, `409 STALE_SEQ`, `409 PAYLOAD_MISMATCH`, duplicate replay | P0 | A1 | `T-OOO`, `T-IDEM` | pending |
| `R-004` | PS §6, §12 | Session isolation (`session_id`) & concurrency safety under 30-request bursts (<8s) | P0 | A1 | `T-CONC`, `T-ISO` | pending |
| `R-005` | RL §1.7, §1.8 | Deterministic compilation of English ruleset + `422 COMPILATION_FAILED` semantics | P0 | A1 | `T-COMP` | pending |
| `R-006` | RL §1.2–1.5 | AST evaluation: strict types, NFC+lower `contains_any`, priority/id ordering, `stop`, `facts` emission | P0 | A1 | `T-EVAL` | pending |
| `R-007` | RL §1.6, §2 | All 8 built-in facts + 49 `f.*` rolling-window features exact computation | P0 | A3 | `T-FEAT` | pending |
| `R-008` | PS §10 | 7-step bank pipeline, balances, `INTERNAL` credit, holds, Dhaka hourly capacity, freezes, `ANALYST_VERDICT` | P0 | A1 | `T-BANK`, `T-N0` | pending |
| `R-009` | PS §4, §12, §13 | Public HTTPS deployment (single-worker `--workers 1`), 48h+ uptime through 12–14 Dec 22:00 BDT | P0 | A3 | `T-DEPLOY` | pending |
