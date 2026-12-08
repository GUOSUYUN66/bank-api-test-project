# -*- coding: utf-8 -*-
"""转账：正常 / 边界 / 异常 / 借贷守恒 / 并发原子性"""
from concurrent.futures import ThreadPoolExecutor

import pytest
import requests

from conftest import API, sql_query


def post(path, payload):
    return requests.post(API + path, json=payload, timeout=10).json()


@pytest.fixture()
def pair(new_account, funded_account):
    """转出方余额 1000 元，转入方余额 0 元"""
    return funded_account, new_account()


class TestTransfer:
    def test_transfer_success(self, pair):
        src, dst = pair
        body = post("/transfer", {"from_account": src["account_no"], "to_account": dst["account_no"], "amount": 200.25})
        assert body["code"] == 0
        assert body["data"]["from_balance"] == 799.75
        assert body["data"]["to_balance"] == 200.25

    def test_transfer_all_balance(self, pair):
        src, dst = pair
        body = post("/transfer", {"from_account": src["account_no"], "to_account": dst["account_no"], "amount": 1000})
        assert body["code"] == 0 and body["data"]["from_balance"] == 0.0

    def test_transfer_min_amount(self, pair):
        src, dst = pair
        body = post("/transfer", {"from_account": src["account_no"], "to_account": dst["account_no"], "amount": 0.01})
        assert body["code"] == 0 and body["data"]["to_balance"] == 0.01

    def test_transfer_insufficient(self, pair):
        src, dst = pair
        body = post("/transfer", {"from_account": src["account_no"], "to_account": dst["account_no"], "amount": 1000.01})
        assert body["code"] == 2002
        assert requests.get(API + "/accounts/" + src["account_no"], timeout=5).json()["data"]["balance"] == 1000.0
        assert requests.get(API + "/accounts/" + dst["account_no"], timeout=5).json()["data"]["balance"] == 0.0

    def test_transfer_to_self(self, funded_account):
        no = funded_account["account_no"]
        assert post("/transfer", {"from_account": no, "to_account": no, "amount": 1})["code"] == 2004

    @pytest.mark.parametrize("which", ["src", "dst"], ids=["转出方不存在", "转入方不存在"])
    def test_transfer_account_not_exist(self, pair, which):
        src, dst = pair
        payload = {"from_account": src["account_no"], "to_account": dst["account_no"], "amount": 1}
        payload["from_account" if which == "src" else "to_account"] = "6200000000000000"
        assert post("/transfer", payload)["code"] == 2001

    def test_transfer_from_frozen(self, pair):
        src, dst = pair
        requests.post(API + f"/accounts/{src['account_no']}/freeze", timeout=5)
        assert post("/transfer", {"from_account": src["account_no"], "to_account": dst["account_no"], "amount": 1})["code"] == 2003

    def test_transfer_to_frozen(self, pair):
        src, dst = pair
        requests.post(API + f"/accounts/{dst['account_no']}/freeze", timeout=5)
        assert post("/transfer", {"from_account": src["account_no"], "to_account": dst["account_no"], "amount": 1})["code"] == 2003

    @pytest.mark.parametrize("amount", [0, -5, 0.005, 1000000.01], ids=["零", "负数", "超精度", "超限额"])
    def test_transfer_invalid_amount(self, pair, amount):
        src, dst = pair
        assert post("/transfer", {"from_account": src["account_no"], "to_account": dst["account_no"], "amount": amount})["code"] == 1001


class TestTransferIntegrity:
    def test_double_entry_bookkeeping(self, pair, db_path):
        """借贷双记：一出一进两条流水，金额相反、对手方互指"""
        src, dst = pair
        post("/transfer", {"from_account": src["account_no"], "to_account": dst["account_no"], "amount": 88.88})
        out = sql_query(db_path, "SELECT * FROM transactions WHERE account_no=? AND txn_type='TRANSFER_OUT'",
                        (src["account_no"],))[0]
        inn = sql_query(db_path, "SELECT * FROM transactions WHERE account_no=? AND txn_type='TRANSFER_IN'",
                        (dst["account_no"],))[0]
        assert out["amount_cents"] == -8888 and inn["amount_cents"] == 8888
        assert out["counterpart"] == dst["account_no"] and inn["counterpart"] == src["account_no"]

    def test_total_funds_conserved(self, pair, db_path):
        """资金守恒：任意次转账后，两账户余额之和不变"""
        src, dst = pair
        for amt in (100, 55.5, 0.01, 300):
            post("/transfer", {"from_account": src["account_no"], "to_account": dst["account_no"], "amount": amt})
        total = sql_query(db_path, "SELECT SUM(balance_cents) s FROM accounts WHERE account_no IN (?,?)",
                          (src["account_no"], dst["account_no"]))[0]["s"]
        assert total == 100000  # 1000 元

    def test_concurrent_transfer_atomicity(self, pair, db_path):
        """并发原子性：余额 1000 元，20 线程各转 100 元，应恰好 10 笔成功、余额归零、不透支"""
        src, dst = pair
        payload = {"from_account": src["account_no"], "to_account": dst["account_no"], "amount": 100}
        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(lambda _: post("/transfer", payload), range(20)))
        codes = [r["code"] for r in results]
        assert codes.count(0) == 10 and codes.count(2002) == 10
        balances = sql_query(db_path, "SELECT account_no, balance_cents FROM accounts WHERE account_no IN (?,?)",
                             (src["account_no"], dst["account_no"]))
        m = {r["account_no"]: r["balance_cents"] for r in balances}
        assert m[src["account_no"]] == 0 and m[dst["account_no"]] == 100000