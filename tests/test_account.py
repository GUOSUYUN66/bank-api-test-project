# -*- coding: utf-8 -*-
"""开户 / 查询 / 冻结解冻：功能 + 参数校验"""
import pytest
import requests

from conftest import API


class TestOpenAccount:
    def test_open_success(self, new_account):
        acc = new_account(name="张三")
        assert acc["account_no"].startswith("62") and len(acc["account_no"]) == 16
        assert acc["balance"] == 0.0
        assert acc["status"] == "NORMAL"

    def test_open_accounts_unique(self, new_account):
        a, b = new_account(), new_account()
        assert a["account_no"] != b["account_no"]

    @pytest.mark.parametrize("payload", [
        {"customer_name": "", "id_no": "440101200001010011"},
        {"customer_name": "张三", "id_no": " "},
        {"customer_name": "张三"},                      # 缺少证件号
        {"id_no": "440101200001010011"},                # 缺少姓名
    ], ids=["空姓名", "空证件号", "缺证件号", "缺姓名"])
    def test_open_invalid(self, payload):
        body = requests.post(API + "/accounts", json=payload, timeout=5).json()
        assert body["code"] == 1001


class TestQueryAccount:
    def test_query_success(self, new_account):
        acc = new_account()
        body = requests.get(API + "/accounts/" + acc["account_no"], timeout=5).json()
        assert body["code"] == 0
        assert body["data"]["balance"] == 0.0

    def test_query_not_exist(self):
        body = requests.get(API + "/accounts/6200000000000000", timeout=5).json()
        assert body["code"] == 2001

    def test_transactions_empty(self, new_account):
        acc = new_account()
        body = requests.get(API + f"/accounts/{acc['account_no']}/transactions", timeout=5).json()
        assert body["code"] == 0 and body["data"]["transactions"] == []


class TestFreeze:
    def test_freeze_blocks_deposit(self, new_account):
        acc = new_account()
        no = acc["account_no"]
        assert requests.post(API + f"/accounts/{no}/freeze", timeout=5).json()["code"] == 0
        body = requests.post(API + "/deposit", json={"account_no": no, "amount": 100}, timeout=5).json()
        assert body["code"] == 2003

    def test_unfreeze_restores(self, new_account):
        acc = new_account()
        no = acc["account_no"]
        requests.post(API + f"/accounts/{no}/freeze", timeout=5)
        assert requests.post(API + f"/accounts/{no}/unfreeze", timeout=5).json()["code"] == 0
        body = requests.post(API + "/deposit", json={"account_no": no, "amount": 100}, timeout=5).json()
        assert body["code"] == 0 and body["data"]["balance"] == 100.0

    def test_freeze_not_exist(self):
        assert requests.post(API + "/accounts/6200000000000000/freeze", timeout=5).json()["code"] == 2001