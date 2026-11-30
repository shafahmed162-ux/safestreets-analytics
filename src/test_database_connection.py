
import os

import psycopg
from dotenv import load_dotenv

load_dotenv()

database_url = os.getenv("DATABASE_URL")

if not database_url:
    raise RuntimeError(
        "DATABASE_URL is missing from your .env file."
    )

try:
    with psycopg.connect(
        database_url,
        connect_timeout=15,
        sslmode="require",
        prepare_threshold=None,
    ) as connection:

        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    current_database(),
                    COUNT(*)
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_name IN (
                      'crime_incidents',
                      'pipeline_runs'
                  )
                """
            )

            database_name, table_count = cursor.fetchone()

            print("Database connection successful!")
            print(f"Database: {database_name}")
            print(f"SafeStreets tables found: {table_count}/2")

except psycopg.Error as error:
    print(
        "Database connection failed:",
        type(error).__name__,
    )
    raise SystemExit(1)
