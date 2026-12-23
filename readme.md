# Race-Condition Wallet

A tiny wallet API that loses track of money on purpose, then fixes it two ways.

Accounts transfer money to each other. A load script fires 100 concurrent transfers at the same two accounts. The naive version loses updates every time, and both fixes keep every dollar.

**Stack:** Python 3.12, Django 6.1, Django REST Framework, PostgreSQL 19 (local), Gunicorn, httpx

> **Status:** the three strategies and the load test are done. Still to do: pytest tests.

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
| POST   | `/api/reset/`             | none; sets every balance to 100  |
| POST   | `/api/naive-transfer/`    | `from_user`, `to_user`, `amount` |
| POST   | `/api/row-lock-transfer/` | `from_user`, `to_user`, `amount` |
| POST   | `/api/atomic-transfer/`   | `from_user`, `to_user`, `amount` |

Accounts are identified by first name, case-insensitively. The API rejects duplicate names, but the database has no unique constraint yet. Transfers are rejected with a 400 if the amount is below 0.01, an account doesn't exist, both names match, or the sender's balance is too low.

`/api/reset/` exists only for load testing and has no authentication, so never deploy it.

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
gunicorn race_condition.wsgi --workers 4 --threads 8
```

Create the two accounts the load script uses, once:

```bash
curl -X POST localhost:8000/api/account/ -d first_name=Yassine -d balance=100.00
curl -X POST localhost:8000/api/account/ -d first_name=Mike -d balance=100.00
```

Then run the load script from another terminal. It resets the balances, then sends 100 transfers of $1:

```bash
python -m wallet.utils.load_test
```

To test another strategy, change the URL at the bottom of `wallet/utils/load_test.py`.

Use Gunicorn rather than `runserver` here. `runserver` starts a thread and a database connection per request, so 100 at once can go over Postgres's default limit of 100 connections.

## Results

### Load test

Each run resets both accounts to $100, then sends 100 concurrent $1 transfers from Yassine to Mike over HTTP. The correct result is $0 and $200.

**Environment:** 2.3 GHz 8-core Intel Core i9, 16 GB RAM, macOS 26.6.2, PostgreSQL 19.0, Gunicorn with 4 workers and 8 threads each.

| Strategy      | Run | Succeeded | Yassine | Mike | Lost debits | Lost credits | Total drift | Correct? |
| ------------- | --- | --------- | ------- | ---- | ----------- | ------------ | ----------- | -------- |
| Naive         | 1   | 100       | $59     | $144 | 59          | 56           | +$3         | No       |
| Naive         | 2   | 100       | $65     | $137 | 65          | 63           | +$2         | No       |
| Naive         | 3   | 100       | $65     | $134 | 65          | 66           | -$1         | No       |
| Row lock      | 1-3 | 100       | $0      | $200 | 0           | 0            | $0          | Yes      |
| Atomic update | 1-3 | 100       | $0      | $200 | 0           | 0            | $0          | Yes      |

The total drift is tiny even though about 60 of the 100 transfers were lost on each side. Checking only the total would have nearly hidden the bug.

**Speed:** every run took 0.7 to 0.9 seconds, whichever strategy it used. At this size, the fixes add no cost I could measure. Telling them apart would need more load and per-request timings.

### Running out of money

An earlier check that also covers rejected transfers. One run per row: 100 transfers of $1 from Alice to Bob, up to 20 at a time. This used Django's test client in threads, not a real server, so it shows correctness, not speed.

| Strategy      | Alice starts with | Succeeded | Rejected | Alice after | Bob after | Correct? |
| ------------- | ----------------- | --------- | -------- | ----------- | --------- | -------- |
| Naive         | $100              | 100       | 0        | $77         | $17       | No       |
| Row lock      | $100              | 100       | 0        | $0          | $100      | Yes      |
| Atomic update | $100              | 100       | 0        | $0          | $100      | Yes      |
| Naive         | $50               | 100       | 0        | $26         | $20       | No       |
| Row lock      | $50               | 50        | 50       | $0          | $50       | Yes      |
| Atomic update | $50               | 50        | 50       | $0          | $50       | Yes      |

The naive numbers change on every run, because they depend on timing.

## What broke

In the first load test run, the naive view reported 100 successful $1 transfers, but only $41 left Yassine and only $44 reached Mike. The other updates were overwritten by requests working from an old balance.

- **No errors:** every request returned a 200, so nothing in the responses showed a problem.
- **The total changed:** money was created in two runs and destroyed in the third, because debits and credits are lost independently.
- **Overspending:** in the smaller check, Alice started with $50 and made 100 successful $1 transfers. The balance check passed each time because it was reading an old balance.
- **No negative balances:** the naive view saves a number it already checked, so the balance looks valid even when it's wrong.
- **Too many connections:** on `runserver`, 6 of 900 requests failed with `too many clients already`. No money was lost, and it stopped after switching to Gunicorn, which handles at most 32 requests at a time here.

## What I learned

- **`F()` lets Postgres do the math.** `F("balance") - 80` means "take 80 off whatever the balance is right now", so Python never works from an old number. It only makes the subtraction safe, though. The "is there enough money?" check has to be in the same query, using `balance__gte`.
- **A race condition is the gap between reading and writing.** Each request can be correct on its own and still produce a wrong result when two overlap. When one save overwrites another, it's called a **lost update**.
- **`transaction.atomic()` doesn't stop races by itself.** It makes several queries succeed or fail together. Stopping other requests from working with the same old balance takes a row lock or a conditional update.
- **`select_for_update()` makes other transfers wait.** The balance check has to come after the lock.
- **Lock rows in the same order to avoid deadlocks.** If Alice → Bob locks Alice first while Bob → Alice locks Bob first, each waits for the other until Postgres cancels one. When both lock the lower ID first, one simply waits its turn.
- **`update()` returns how many rows changed.** Here, 1 means the debit worked and 0 means the balance was too low, so no separate read is needed.
- **A 200 response doesn't prove the data is right.** The naive view returned 100 successes while losing money, which is a silent failure. I only saw it by comparing the final balances with the number of successful transfers.
- **In DRF, use `validated_data` for logic, not `data`.** `validated_data` gives a `Decimal`, while `data` turns it into a string for the response.
- **Correct locking isn't enough under load.** Every request needs a database connection, and Postgres has a limit. Capping the number of workers and threads makes extra requests wait instead of fail.
- **`asyncio.gather` sends requests concurrently.** Awaiting each request inside a `for` loop would send them one at a time, and the race would never show up.
- **Reuse the HTTP client.** My load script first created a new `httpx` client for every request, and a run took 3 to 4 seconds. Sharing one client cut that to under a second. Most of the time I was measuring was my own script, not the API.
