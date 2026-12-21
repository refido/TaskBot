"""Two confirmed synthetic entries queued in reverse customer and time order."""

ORDER_CUSTOMERS = ("3573050101000100", "1000000000")
ORDER_TIMES = ("2026-11-23T12:00:01+07:00", "2026-11-23T12:00:00+07:00")


def seed() -> None:
    from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
    from src.database.quota_delivery.report_syncer import DatabaseReportSyncer

    manager = OperatorDatabaseManager.from_env()
    syncer = DatabaseReportSyncer()
    try:
        journal = syncer.open_journal("operator_01", manager)
        for nik, timestamp in zip(ORDER_CUSTOMERS, ORDER_TIMES, strict=True):
            journal.begin(nik, timestamp, "fixture-confirmed-sales")
            journal.confirm(nik, timestamp, "Dummy Shopper", "Fixture")
    finally:
        syncer.close()
