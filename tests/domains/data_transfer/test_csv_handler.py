from app.domains.data_transfer.csv_handler import CSVHandler

# An export made while tags existed still carries the tag_names column.
EXPORT_WITH_TAG_NAMES = (
    "transaction_date,transaction_amount,transaction_description,"
    "transaction_movement_type,tag_names\n"
    '2026-10-08,42.00,Appointment,expense,"[""Health"", ""Mother""]"\n'
)


def test_exports_with_the_removed_tag_names_column_still_parse():
    rows, errors = CSVHandler().parse_csv(EXPORT_WITH_TAG_NAMES)

    assert errors == []
    assert rows[0]["transaction_description"] == "Appointment"
    assert "tag_names" not in rows[0]
