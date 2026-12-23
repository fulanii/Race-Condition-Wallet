# Race-Condition Wallet

A tiny wallet API that loses track of money on purpose, then fixes it two ways.

Accounts transfer money to each other. The plan is to fire 100 concurrent transfers at the same two accounts, show the naive version losing updates, then run each fix under the same load and compare.

**Stack:** Python 3.12, Django 6.1, Django REST Framework, PostgreSQL 19 (local)

**Planned:** httpx (load script), Gunicorn (benchmark server), pytest

> **Status:** in progress. All three transfer views are built; the load script and tests are not. `TODO` marks anything missing.

## The bug

The naive transfer reads a balance, checks it, subtracts in Python, and saves. Two requests can read the same balance before either one writes:

```mermaid
sequenceDiagram
    participant A as Request A
    participant DB as Postgres (balance = 100)
    participant B as Request B
    A->>DB: SELECT balance
    DB-->>A: 100
    B->>DB: SELECT balance
    DB-->>B: 100
    A->>DB: UPDATE balance = 90
    B->>DB: UPDATE balance = 90
    Note over DB: Two transfers of 10 succeeded,<br/>but only one debit survived
```

This is a **lost update**. Wrapping the code in `transaction.atomic()` alone doesn't prevent it: under Postgres's default `READ COMMITTED` isolation, both transactions can still read the old value.

## Strategies

| #   | Strategy      | How it works                                   | Main trade-off                                          | Status |
| --- | ------------- | ---------------------------------------------- | ------------------------------------------------------- | ------ |
| 1   | Naive         | Read, check, subtract, save                    | Incorrect under concurrency                             | Built  |
| 2   | Row lock      | `transaction.atomic()` + `select_for_update()` | Transfers on the same account queue up                  | Built  |
| 3   | Atomic update | One conditional `UPDATE` using `F()`           | Harder to use when the rules don't fit in one statement | Built  |

Strategies 2 and 3 run the debit and credit in one transaction, so they commit together. The naive version has no transaction at all.

**Deadlocks:** simultaneous A → B and B → A transfers can deadlock if each locks its own sender first. The row lock view avoids this by locking both rows in ID order. The atomic view always debits first, so it can still deadlock. Postgres would then cancel one transfer, which fails with a 500 but loses no money.

Each strategy has its own view in `wallet/views/`, with a docstring explaining it.

## API

| Method | Path                      | Body                             |
| ------ | ------------------------- | -------------------------------- |
| POST   | `/api/account/`           | `first_name`, `balance`          |
| POST   | `/api/naive-transfer/`    | `from_user`, `to_user`, `amount` |
| POST   | `/api/row-lock-transfer/` | `from_user`, `to_user`, `amount` |
| POST   | `/api/atomic-transfer/`   | `from_user`, `to_user`, `amount` |

Accounts are identified by first name, case-insensitively. The API rejects duplicate names, but the database has no unique constraint yet. Transfers are rejected with a 400 if the amount is below 0.01, an account doesn't exist, both names match, or the sender's balance is too low.

Example requests are in `request.http`, for the VS Code REST Client extension.

## Invariants

After every run:

1. The total money across all accounts is unchanged.
2. No balance is negative.
3. Each final balance equals its starting balance plus successful credits minus successful debits.

The third check matters because the first two can pass even when updates were lost.

## Running it

You need Python 3.12+ and PostgreSQL 15+ running locally.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
createdb race_condition_wallet
```

Create a `.env` file in the repo root:

```
SECRET_KEY=any-long-random-string
DB_NAME=race_condition_wallet
DB_USER=your-postgres-user
DB_PASSWORD=your-postgres-password
```

`DB_HOST` and `DB_PORT` are optional and default to `127.0.0.1` and `5432`. Then:

```bash
python manage.py migrate
python manage.py runserver
```

## Results

### First check

One run per row: 100 transfers of $1 from Alice to Bob, up to 20 at a time. This used Django's test client in threads, not a real server, so it shows correctness, not speed.

| Strategy      | Alice starts with | Succeeded | Rejected | Alice after | Bob after | Correct? |
| ------------- | ----------------- | --------- | -------- | ----------- | --------- | -------- |
| Naive         | $100              | 100       | 0        | $77         | $17       | No       |
| Row lock      | $100              | 100       | 0        | $0          | $100      | Yes      |
| Atomic update | $100              | 100       | 0        | $0          | $100      | Yes      |
| Naive         | $50               | 100       | 0        | $26         | $20       | No       |
| Row lock      | $50               | 50        | 50       | $0          | $50       | Yes      |
| Atomic update | $50               | 50        | 50       | $0          | $50       | Yes      |

The naive numbers change on every run, because they depend on timing.

### Load test

Not measured yet. Each run will be 100 concurrent transfers between the same two accounts, over HTTP.

**Environment:** 2.3 GHz 8-core Intel Core i9, 16 GB RAM, macOS 26.6.2, PostgreSQL 19.0. Gunicorn workers and threads:

| Strategy      | Succeeded | Rejected | Errors | Lost updates | Total drift | Negative balances | p50  | p95  | Transfers/s |
| ------------- | --------- | -------- | ------ | ------------ | ----------- | ----------------- | ---- | ---- | ----------- |
| Naive         | TODO      | TODO     | TODO   | TODO         | TODO        | TODO              | TODO | TODO | TODO        |
| Row lock      | TODO      | TODO     | TODO   | TODO         | TODO        | TODO              | TODO | TODO | TODO        |
| Atomic update | TODO      | TODO     | TODO   | TODO         | TODO        | TODO              | TODO | TODO | TODO        |


## What broke

In the first check, the naive view reported 100 successful $1 transfers, but only $23 left Alice and only $17 reached Bob. The other updates were overwritten by requests working from an old balance.

- **No errors:** every request returned a 200, so nothing in the responses showed a problem.
- **Money disappeared:** the two balances added up to $94 instead of $100, because debits and credits are lost independently.
- **Overspending:** starting with $50, Alice made 100 successful $1 transfers. The balance check passed each time because it was reading an old balance.
- **No negative balances:** the naive view saves a number it already checked, so the balance looks valid even when it's wrong.

## What I learned

- **`F()` lets Postgres do the math.** `F("balance") - 80` means "take 80 off whatever the balance is right now", so Python never works from an old number. It only makes the subtraction safe, though. The "is there enough money?" check has to be in the same query, using `balance__gte`.
- **A race condition is the gap between reading and writing.** Each request can be correct on its own and still produce a wrong result when two overlap.
- **`transaction.atomic()` doesn't stop races by itself.** It makes several queries succeed or fail together. Stopping other requests from working with the same old balance takes a row lock or a conditional update.
- **`select_for_update()` makes other transfers wait.** The balance check has to come after the lock, and locking rows in ID order avoids deadlocks.
- **`update()` returns how many rows changed.** Here, 1 means the debit worked and 0 means the balance was too low, so no separate read is needed.
- **A 200 response doesn't prove the data is right.** The naive view returned 100 successes while losing money. I only saw it by comparing the final balances with the number of successful transfers.
- **In DRF, use `validated_data` for logic, not `data`.** `validated_data` gives a `Decimal`, while `data` turns it into a string for the response.
