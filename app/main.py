# -*- coding: utf-8 -*-
"""模拟银行核心业务 API（被测系统）

业务规则：
- 金额以「分」为最小单位存储（INTEGER），杜绝浮点误差；对外以元展示，最多 2 位小数
- 单笔交易限额 1,000,000 元；金额必须 > 0
- 转账在同一数据库事务内完成借贷双方记账，保证原子性
- 统一响应结构：{"code": 0, "message": "success", "data": {...}}
业务码：0 成功 | 1001 参数错误 | 2001 账户不存在 | 2002 余额不足 | 2003 账户已冻结 | 2004 不能向本人账户转账
"""
import os
import sqlite3
import threading
import uuid
from decimal import Decimal, InvalidOperation

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

DB_PATH = os.environ.get("BANK_DB_PATH", os.path.join(os.path.dirname(__file__), "..", "data", "bank.db"))
MAX_AMOUNT_CENTS = 100_000_000  # 1,000,000 元 = 1 亿分
_write_lock = threading.Lock()

app = FastAPI(title="Mock Bank Core API", version="1.0.0")


def _conn():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    with _conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS accounts(
                account_no TEXT PRIMARY KEY,
                customer_name TEXT NOT NULL,
                id_no TEXT NOT NULL,
                balance_cents INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'NORMAL',
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE TABLE IF NOT EXISTS transactions(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_no TEXT NOT NULL,
                txn_type TEXT NOT NULL,
                amount_cents INTEGER NOT NULL,
                balance_after_cents INTEGER NOT NULL,
                counterpart TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            );
            CREATE INDEX IF NOT EXISTS idx_txn_account ON transactions(account_no);
            """
        )


init_db()


def ok(data=None):
    return {"code": 0, "message": "success", "data": data}


def err(code, message):
    return {"code": code, "message": message, "data": None}


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=200, content=err(1001, "参数错误: " + str(exc.errors()[0].get("loc"))))


def to_cents(amount) -> int:
    """元 -> 分；非法金额抛 ValueError"""
    try:
        d = Decimal(str(amount))
    except InvalidOperation:
        raise ValueError("金额格式非法")
    if d != d.quantize(Decimal("0.01")):
        raise ValueError("金额最多 2 位小数")
    cents = int(d * 100)
    if cents <= 0:
        raise ValueError("金额必须大于 0")
    if cents > MAX_AMOUNT_CENTS:
        raise ValueError("超过单笔限额 1000000 元")
    return cents


def yuan(cents: int) -> float:
    return float(Decimal(cents) / 100)


def account_view(row):
    return {
        "account_no": row["account_no"],
        "customer_name": row["customer_name"],
        "balance": yuan(row["balance_cents"]),
        "status": row["status"],
    }


class OpenAccountReq(BaseModel):
    customer_name: str
    id_no: str


class AmountReq(BaseModel):
    account_no: str
    amount: float


class TransferReq(BaseModel):
    from_account: str
    to_account: str
    amount: float


@app.post("/api/v1/accounts")
def open_account(req: OpenAccountReq):
    if not req.customer_name.strip() or not req.id_no.strip():
        return err(1001, "客户姓名与证件号不能为空")
    account_no = "62" + uuid.uuid4().int.__str__()[:14].ljust(14, "0")
    with _write_lock, _conn() as c:
        c.execute(
            "INSERT INTO accounts(account_no, customer_name, id_no) VALUES(?,?,?)",
            (account_no, req.customer_name.strip(), req.id_no.strip()),
        )
        row = c.execute("SELECT * FROM accounts WHERE account_no=?", (account_no,)).fetchone()
    return ok(account_view(row))


@app.get("/api/v1/accounts/{account_no}")
def get_account(account_no: str):
    with _conn() as c:
        row = c.execute("SELECT * FROM accounts WHERE account_no=?", (account_no,)).fetchone()
    if row is None:
        return err(2001, "账户不存在")
    return ok(account_view(row))


@app.post("/api/v1/accounts/{account_no}/freeze")
def freeze(account_no: str):
    return _set_status(account_no, "FROZEN")


@app.post("/api/v1/accounts/{account_no}/unfreeze")
def unfreeze(account_no: str):
    return _set_status(account_no, "NORMAL")


def _set_status(account_no, status):
    with _write_lock, _conn() as c:
        row = c.execute("SELECT * FROM accounts WHERE account_no=?", (account_no,)).fetchone()
        if row is None:
            return err(2001, "账户不存在")
        c.execute("UPDATE accounts SET status=? WHERE account_no=?", (status, account_no))
    return ok({"account_no": account_no, "status": status})


def _record(c, account_no, txn_type, amount_cents, balance_after, counterpart=None):
    c.execute(
        "INSERT INTO transactions(account_no, txn_type, amount_cents, balance_after_cents, counterpart) VALUES(?,?,?,?,?)",
        (account_no, txn_type, amount_cents, balance_after, counterpart),
    )


@app.post("/api/v1/deposit")
def deposit(req: AmountReq):
    try:
        cents = to_cents(req.amount)
    except ValueError as e:
        return err(1001, str(e))
    with _write_lock, _conn() as c:
        row = c.execute("SELECT * FROM accounts WHERE account_no=?", (req.account_no,)).fetchone()
        if row is None:
            return err(2001, "账户不存在")
        if row["status"] != "NORMAL":
            return err(2003, "账户已冻结")
        new_balance = row["balance_cents"] + cents
        c.execute("UPDATE accounts SET balance_cents=? WHERE account_no=?", (new_balance, req.account_no))
        _record(c, req.account_no, "DEPOSIT", cents, new_balance)
    return ok({"account_no": req.account_no, "balance": yuan(new_balance)})


@app.post("/api/v1/withdraw")
def withdraw(req: AmountReq):
    try:
        cents = to_cents(req.amount)
    except ValueError as e:
        return err(1001, str(e))
    with _write_lock, _conn() as c:
        row = c.execute("SELECT * FROM accounts WHERE account_no=?", (req.account_no,)).fetchone()
        if row is None:
            return err(2001, "账户不存在")
        if row["status"] != "NORMAL":
            return err(2003, "账户已冻结")
        if row["balance_cents"] < cents:
            return err(2002, "余额不足")
        new_balance = row["balance_cents"] - cents
        c.execute("UPDATE accounts SET balance_cents=? WHERE account_no=?", (new_balance, req.account_no))
        _record(c, req.account_no, "WITHDRAW", -cents, new_balance)
    return ok({"account_no": req.account_no, "balance": yuan(new_balance)})


@app.post("/api/v1/transfer")
def transfer(req: TransferReq):
    try:
        cents = to_cents(req.amount)
    except ValueError as e:
        return err(1001, str(e))
    if req.from_account == req.to_account:
        return err(2004, "不能向本人账户转账")
    with _write_lock, _conn() as c:
        src = c.execute("SELECT * FROM accounts WHERE account_no=?", (req.from_account,)).fetchone()
        dst = c.execute("SELECT * FROM accounts WHERE account_no=?", (req.to_account,)).fetchone()
        if src is None or dst is None:
            return err(2001, "账户不存在")
        if src["status"] != "NORMAL" or dst["status"] != "NORMAL":
            return err(2003, "账户已冻结")
        if src["balance_cents"] < cents:
            return err(2002, "余额不足")
        src_balance = src["balance_cents"] - cents
        dst_balance = dst["balance_cents"] + cents
        c.execute("UPDATE accounts SET balance_cents=? WHERE account_no=?", (src_balance, req.from_account))
        c.execute("UPDATE accounts SET balance_cents=? WHERE account_no=?", (dst_balance, req.to_account))
        _record(c, req.from_account, "TRANSFER_OUT", -cents, src_balance, req.to_account)
        _record(c, req.to_account, "TRANSFER_IN", cents, dst_balance, req.from_account)
    return ok({"from_account": req.from_account, "to_account": req.to_account,
               "from_balance": yuan(src_balance), "to_balance": yuan(dst_balance)})


@app.get("/api/v1/accounts/{account_no}/transactions")
def transactions(account_no: str, limit: int = 50):
    with _conn() as c:
        row = c.execute("SELECT * FROM accounts WHERE account_no=?", (account_no,)).fetchone()
        if row is None:
            return err(2001, "账户不存在")
        rows = c.execute(
            "SELECT * FROM transactions WHERE account_no=? ORDER BY id DESC LIMIT ?",
            (account_no, max(1, min(limit, 500))),
        ).fetchall()
    return ok({
        "account_no": account_no,
        "transactions": [
            {"id": r["id"], "type": r["txn_type"], "amount": yuan(r["amount_cents"]),
             "balance_after": yuan(r["balance_after_cents"]), "counterpart": r["counterpart"],
             "created_at": r["created_at"]}
            for r in rows
        ],
    })


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)