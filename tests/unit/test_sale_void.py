"""Reversal rules for one voided sale (no database needed)."""

from datetime import datetime

import pytest

from src.database.quota_delivery import recover_quota, sale_void
from src.database.quota_delivery.sale_void import (
    VoidRefusal,
    VoidRefused,
    reversed_row,
)

EARLIER = datetime(2026, 12, 2, 8, 0)
PREVIOUS = datetime(2026, 12, 5, 9, 0)
SALE = datetime(2026, 12, 9, 9, 19, 31, 250000)
LATER = datetime(2026, 12, 9, 10, 0)


def sold(**changes):
    return {
        "OPERATOR": "Fixture",
        "NAMA_KONSUMER": "Fixture Customer",
        "JENIS_PENGGUNA": "Fixture Type",
        "KUOTA": 3,
        "MAX_KUOTA": 3,
        "CONFLICT": False,
        "STATUS_CODE": 200,
        "STATUS_CODE_DESCRIPTION": "Transaction successful",
        "PROBLEM": "",
        "LAST_TRANSACTION_TIME": SALE,
        "PREVIOUS_TRANSACTION_TIME": PREVIOUS,
        "UPDATED_TIME": SALE,
        "CREATED_TIME": EARLIER,
        **changes,
    }


def test_latest_sale_reverses_every_quota_field():
    assert reversed_row(sold(), SALE, EARLIER) == sold(
        KUOTA=2,
        MAX_KUOTA=2,
        LAST_TRANSACTION_TIME=PREVIOUS,
        PREVIOUS_TRANSACTION_TIME=EARLIER,
        STATUS_CODE=0,
        STATUS_CODE_DESCRIPTION="Sale voided",
    )


def test_higher_max_was_not_set_by_the_sale():
    assert reversed_row(sold(MAX_KUOTA=5), SALE, None)["MAX_KUOTA"] == 5


def test_later_outcome_keeps_its_status_and_time():
    later = sold(
        STATUS_CODE=409,
        STATUS_CODE_DESCRIPTION="Sellable stock unavailable",
        UPDATED_TIME=LATER,
    )
    after = reversed_row(later, SALE, None)
    assert (after["STATUS_CODE"], after["STATUS_CODE_DESCRIPTION"]) == (
        409,
        "Sellable stock unavailable",
    )
    assert after["UPDATED_TIME"] == LATER
    assert after["PREVIOUS_TRANSACTION_TIME"] is None


def test_void_record_keeps_only_the_quota_columns():
    assert sale_void.void_record(sold()) == {
        "KUOTA": 3,
        "MAX_KUOTA": 3,
        "LAST_TRANSACTION_TIME": SALE.isoformat(),
        "PREVIOUS_TRANSACTION_TIME": PREVIOUS.isoformat(),
        "STATUS_CODE": 200,
        "STATUS_CODE_DESCRIPTION": "Transaction successful",
        "UPDATED_TIME": SALE.isoformat(),
    }


def test_reversal_leaves_the_input_row_unchanged():
    before = sold()
    reversed_row(before, SALE, EARLIER)
    assert before == sold()


def test_refusal_message_says_nothing_changed():
    error = VoidRefused("event", VoidRefusal.NO_QUOTA)
    assert (
        str(error)
        == "Sale event cannot be voided because KUOTA is 0. Nothing was changed."
    )


@pytest.mark.parametrize("value", ["", "12a4", "-1", "9" * 20, "١٢٣"])
def test_sales_rejects_a_customer_number_that_is_not_digits(value, capsys):
    with pytest.raises(SystemExit) as error:
        recover_quota.main(["operator_01", "sales", value])
    assert error.value.code == 2
    assert "Provide the customer number as digits" in capsys.readouterr().err
