# -*- coding: utf-8 -*-
"""存款 / 取款：正常流程 + 边界值 + 异常场景 + SQL 数据校验"""
import pytest
import requests

from conftest import API, sql_query


def post(path, payload):
    return requests.post(API + path, json=payload, timeout=5).json()


class TestDeposit:
    @pytest.mark.parametrize("amount,expected", [
        (0.01, 0.01),          # 最小金额
        (100, 100.0),          # 常规金额
        (999999.99, 999999.99),# 限额内最大金额
        (1000000, 1000000.0),  # 恰好等于单笔限额
    ], ids=["最小0.01", "常规100", "限额内最大", "恰好限额"])
    def test_deposit_boundary(self, new_account, amount, expected):
        acc = new_account()
        body = post("/deposit", {"account_no": acc["account_no"], "amount": amount})
        assert body["code"] == 0
        assert body["data"]["balance"] == expected

    @pytest.mark.parametrize("amount", [0, -1, -0.01, 1000000.01, 0.001, "abc"],
                             ids=["零金额", "负数", "负小数", "超限额", "三位小数", "非数字"])
    def test_deposit_invalid_amount(self, new_account, amount):
        acc = new_account()
        assert post("/deposit", {"account_no": acc["account_no"], "amount": amount})["code"] == 1001

    def test_deposit_account_not_exist(self):
        assert post("/deposit", {"account_no": "6200000000000000", "amount": 100})["code"] == 2001

    def test_deposit_accumulates(self, new_account):
        acc = new_account()
        no = acc["account_no"]
        for _ in range(3):
            assert post("/deposit", {"account_no": no, "amount": 33.33})["code"] == 0
        body = requests.get(API + "/accounts/" + no, timeout=5).json()
        assert body["data"]["balance"] == 99.99  # 分级存储无浮点误差


class TestWithdraw:
    def test_withdraw_success(self, funded_account):
        body = post("/withdraw", {"account_no": funded_account["account_no"], "amount": 300.5})
        assert body["code"] == 0 and body["data"]["balance"] == 699.5

    def test_withdraw_all_balance(self, funded_account):
        body = post("/withdraw", {"account_no": funded_account["account_no"], "amount": 1000})
        assert body["code"] == 0 and body["data"]["balance"] == 0.0

    def test_withdraw_insufficient(self, funded_account):
        body = post("/withdraw", {"account_no": funded_account["account_no"], "amount": 1000.01})
        assert body["code"] == 2002
        # 失败交易不得改变余额、不得产生流水
        no = funded_account["account_no"]
        assert requests.get(API + "/accounts/" + no, timeout=5).json()["data"]["balance"] == 1000.0

    def test_withdraw_empty_account(self, new_account):
        assert post("/withdraw", {"account_no": new_account()["account_no"], "amount": 0.01})["code"] == 2002

    def test_withdraw_frozen(self, funded_account):
        no = funded_account["account_no"]
        requests.post(API + f"/accounts/{no}/freeze", timeout=5)
        assert post("/withdraw", {"account_no": no, "amount": 1})["code"] == 2003


class TestDataValidation:
    """接口返回与数据库落库双重校验（银行数据准确性）"""

    def test_balance_matches_db(self, funded_account, db_path):
        no = funded_account["account_no"]
        post("/withdraw", {"account_no": no, "amount": 123.45})
        api_balance = requests.get(API + "/accounts/" + no, timeout=5).json()["data"]["balance"]
        db = sql_query(db_path, "SELECT balance_cents FROM accounts WHERE account_no=?", (no,))[0]
        assert api_balance == db["balance_cents"] / 100 == 876.55

    def test_transaction_flow_recorded(self, funded_account, db_path):
        no = funded_account["account_no"]
        post("/withdraw", {"account_no": no, "amount": 200})
        rows = sql_query(db_path, "SELECT txn_type, amount_cents, balance_after_cents FROM transactions "
                                  "WHERE account_no=? ORDER BY id", (no,))
        assert [(r["txn_type"], r["amount_cents"], r["balance_after_cents"]) for r in rows] == [
            ("DEPOSIT", 100000, 100000), ("WITHDRAW", -20000, 80000)]

    def test_failed_txn_leaves_no_record(self, funded_account, db_path):
        no = funded_account["account_no"]
        before = sql_query(db_path, "SELECT COUNT(*) n FROM transactions WHERE account_no=?", (no,))[0]["n"]
        post("/withdraw", {"account_no": no, "amount": 99999})
        after = sql_query(db_path, "SELECT COUNT(*) n FROM transactions WHERE account_no=?", (no,))[0]["n"]
        assert before == after