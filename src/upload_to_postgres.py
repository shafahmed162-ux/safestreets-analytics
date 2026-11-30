
import math
import os
from datetime import date
from pathlib import Path

import pandas as pd
import psycopg
from dotenv import load_dotenv

from src.data_quality import validate_crime_data


CSV_PATH = Path(
    "data/raw/toronto_crime_2026_09.csv"
)

BATCH_SIZE = 500


UPSERT_SQL = """
INSERT INTO public.crime_incidents (
    object_id,
    event_unique_id,
    report_date,
    occurrence_date,
    offence,
    crime_category,
    neighbourhood,
    neighbourhood_code,
    police_division,
    latitude,
    longitude
)
VALUES (
    %s, %s, %s, %s, %s, %s,
    %s, %s, %s, %s, %s
)
ON CONFLICT (object_id)
DO UPDATE SET
    event_unique_id = EXCLUDED.event_unique_id,
    report_date = EXCLUDED.report_date,
    occurrence_date = EXCLUDED.occurrence_date,
    offence = EXCLUDED.offence,
    crime_category = EXCLUDED.crime_category,
    neighbourhood = EXCLUDED.neighbourhood,
    neighbourhood_code = EXCLUDED.neighbourhood_code,
    police_division = EXCLUDED.police_division,
    latitude = EXCLUDED.latitude,
    longitude = EXCLUDED.longitude,
    last_synced_at = NOW()
"""


def clean_text(value):
    if pd.isna(value):
        return None
    return str(value)


def clean_float(value):
    if pd.isna(value):
        return None

    number = float(value)
    return number if math.isfinite(number) else None


def clean_date(value):
    if pd.isna(value):
        return None
    return value.to_pydatetime()


def prepare_record(row):
    return (
        int(row["OBJECTID"]),
        clean_text(row["EVENT_UNIQUE_ID"]),
        clean_date(row["REPORT_DATE"]),
        clean_date(row["OCC_DATE"]),
        clean_text(row["OFFENCE"]),
        clean_text(row["CSI_CATEGORY"]),
        clean_text(row["NEIGHBOURHOOD_158"]),
        clean_text(row["HOOD_158"]),
        clean_text(row["DIVISION"]),
        clean_float(row["LAT_WGS84"]),
        clean_float(row["LONG_WGS84"]),
    )


def upload_september():
    print("SAFESTREETS — POSTGRESQL UPLOAD")
    print("--------------------------------")

    load_dotenv(
        dotenv_path=Path.cwd() / ".env"
    )

    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is missing from .env"
        )

    if not CSV_PATH.exists():
        raise FileNotFoundError(
            f"Dataset not found: {CSV_PATH}"
        )

    # Load published data.
    df = pd.read_csv(
        CSV_PATH,
        dtype={
            "EVENT_UNIQUE_ID": "string",
            "HOOD_158": "string",
        },
    )

    # Convert report and occurrence dates to UTC.
    for column in ("REPORT_DATE", "OCC_DATE"):
        if column in df.columns:
            df[column] = pd.to_datetime(
                df[column],
                utc=True,
                errors="coerce",
            )

    # Validate before opening a database transaction.
    validate_crime_data(
        df,
        year=2026,
        month=9,
    )

    print("Data-quality validation passed.")
    print(f"Records to upload: {len(df):,}")

    # Map source columns to our SQL schema.
    records = [
        prepare_record(row)
        for row in df.to_dict("records")
    ]

    object_ids = [
        record[0]
        for record in records
    ]

    # All uploads and verification run inside
    # a single database transaction.
    # Failure automatically rolls back changes.
    with psycopg.connect(
        database_url,
        connect_timeout=20,
        sslmode="require",
        prepare_threshold=None,
    ) as connection:

        with connection.cursor() as cursor:

            for start in range(
                0,
                len(records),
                BATCH_SIZE,
            ):
                batch = records[
                    start:start + BATCH_SIZE
                ]

                cursor.executemany(
                    UPSERT_SQL,
                    batch,
                )

                print(
                    f"Processed "
                    f"{start + len(batch):,}"
                    f"/{len(records):,} records"
                )

            # Verify all supplied OBJECTIDs exist.
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM public.crime_incidents
                WHERE object_id = ANY(%s)
                """,
                (object_ids,),
            )

            stored_count = cursor.fetchone()[0]

            if stored_count != len(records):
                raise RuntimeError(
                    "Upload verification failed: "
                    f"expected {len(records)}, "
                    f"found {stored_count}"
                )

            # Record the successful pipeline run.
            cursor.execute(
                """
                INSERT INTO public.pipeline_runs (
                    completed_at,
                    status,
                    reporting_month,
                    records_processed
                )
                VALUES (
                    NOW(),
                    'success',
                    %s,
                    %s
                )
                """,
                (
                    date(2026, 9, 1),
                    len(records),
                ),
            )

    print("\nUPLOAD SUCCESSFUL!")
    print(f"Verified records: {stored_count:,}")
    print("Pipeline run logged.")
    print("Database transaction committed.")


if __name__ == "__main__":
    upload_september()
