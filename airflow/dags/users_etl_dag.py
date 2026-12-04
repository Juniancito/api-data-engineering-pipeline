
import logging
import os
import uuid

import pandas as pd

from airflow.sdk import dag, task
from airflow.sdk import get_current_context
from airflow.utils.trigger_rule import TriggerRule

from datetime import datetime, timezone


logger = logging.getLogger(__name__)


@dag(
    dag_id="users_etl_pipeline",
    description="ETL de usuarios orquestado con Apache Airflow",
    start_date=datetime(2026, 12, 1, tzinfo=timezone.utc),
    schedule=None,
    catchup=False,
    tags=["data-engineering", "etl", "postgres"],
)
def users_etl_pipeline():

    @task(task_id="start_pipeline")
    def start_pipeline():
        from src.audit import start_pipeline_run

        pipeline_run_id = str(uuid.uuid4())
        database_url = os.environ["DATABASE_URL"]

        start_pipeline_run(pipeline_run_id, database_url)

        logger.info("Pipeline iniciado: %s", pipeline_run_id)

        return pipeline_run_id

    @task(task_id="extract_users")
    def extract_users_task():
        from src.extract import extract_users

        api_url = os.environ["API_URL"]

        users = extract_users(api_url)

        logger.info("Registros extraídos: %s", len(users))

        return users

    @task(task_id="validate_users")
    def validate_users_task(users):
        from src.validation import validate_users

        valid_users, rejected_users = validate_users(users)

        logger.info(
            "Registros válidos: %s | Rechazados: %s",
            len(valid_users),
            len(rejected_users),
        )

        return {
            "valid_users": valid_users,
            "rejected_users": rejected_users,
        }

    @task(task_id="persist_rejected")
    def persist_rejected_task(validation_result, pipeline_run_id):
        from src.rejected import persist_rejected_users

        rejected_users = validation_result["rejected_users"]
        database_url = os.environ["DATABASE_URL"]

        persisted_count = persist_rejected_users(
            rejected_users,
            pipeline_run_id,
            database_url,
        )

        logger.info("Registros rechazados persistidos: %s", persisted_count)

        return persisted_count

    @task(task_id="transform_users")
    def transform_users_task(validation_result):
        from src.transform import transform_users

        valid_users = validation_result["valid_users"]

        df = transform_users(valid_users)

        logger.info("Registros transformados: %s", len(df))

        # XCom necesita datos serializables.
        return df.to_dict(orient="records")

    @task(task_id="load_users")
    def load_users_task(transformed_records):
        from src.load import load_users
        from src.transform import OUTPUT_COLUMNS

        database_url = os.environ["DATABASE_URL"]

        df = pd.DataFrame(
            transformed_records,
            columns=OUTPUT_COLUMNS,
        )

        loaded_count = load_users(df, database_url)

        logger.info("Registros cargados: %s", loaded_count)

        return loaded_count

    @task(
        task_id="finish_pipeline",
        trigger_rule=TriggerRule.ALL_DONE,
    )
    def finish_pipeline_task():
        from src.audit import finish_pipeline_run

        context = get_current_context()
        ti = context["ti"]

        pipeline_run_id = ti.xcom_pull(
            task_ids="start_pipeline"
        )

        if pipeline_run_id is None:
            logger.error(
                "No existe pipeline_run_id. "
                "No es posible finalizar la auditoría."
            )
            return

        extracted_users = ti.xcom_pull(
            task_ids="extract_users"
        )

        validation_result = ti.xcom_pull(
            task_ids="validate_users"
        )

        rejected_persisted = ti.xcom_pull(
            task_ids="persist_rejected"
        )

        transformed_records = ti.xcom_pull(
            task_ids="transform_users"
        )

        loaded_count = ti.xcom_pull(
            task_ids="load_users"
        )

        outputs = {
            "extract_users": extracted_users,
            "validate_users": validation_result,
            "persist_rejected": rejected_persisted,
            "transform_users": transformed_records,
            "load_users": loaded_count,
        }

        failed_tasks = [
            task_id
            for task_id, output in outputs.items()
            if output is None
        ]

        extracted_count = (
            len(extracted_users)
            if extracted_users is not None
            else 0
        )

        valid_users = (
            validation_result.get("valid_users", [])
            if validation_result is not None
            else []
        )

        rejected_users = (
            validation_result.get("rejected_users", [])
            if validation_result is not None
            else []
        )

        transformed_count = (
            len(transformed_records)
            if transformed_records is not None
            else 0
        )

        loaded_count = (
            int(loaded_count)
            if loaded_count is not None
            else 0
        )

        if failed_tasks:
            status = "FAILED"
            error_message = (
                "Tareas fallidas o sin resultado: "
                + ", ".join(failed_tasks)
            )
        elif rejected_users:
            status = "PARTIAL"
            error_message = None
        else:
            status = "SUCCESS"
            error_message = None

        database_url = os.environ["DATABASE_URL"]

        finish_pipeline_run(
            pipeline_run_id=pipeline_run_id,
            database_url=database_url,
            status=status,
            records_extracted=extracted_count,
            records_valid=len(valid_users),
            records_rejected=len(rejected_users),
            records_transformed=transformed_count,
            records_loaded=loaded_count,
            error_message=error_message,
        )

        logger.info(
            "Pipeline finalizado: %s | Estado: %s",
            pipeline_run_id,
            status,
        )

    # Definición del flujo
    pipeline_run_id = start_pipeline()

    extracted_users = extract_users_task()
    pipeline_run_id >> extracted_users

    validation_result = validate_users_task(extracted_users)

    rejected_count = persist_rejected_task(
        validation_result,
        pipeline_run_id,
    )

    transformed_records = transform_users_task(validation_result)

    loaded_count = load_users_task(transformed_records)

    finish = finish_pipeline_task()

    # La auditoría final debe esperar a ambas ramas.
    [pipeline_run_id, rejected_count, loaded_count] >> finish


users_etl_pipeline()
